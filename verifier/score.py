"""Score a finished run against the workflow intent.

This checker reads run results. It does not decide cases and it does not
write into its own package directory. Scores are written next to the run.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from workflow.load import load_intent


def _read_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _sample(cases: list[dict], sample_size: int, seed: int) -> list[dict]:
    if sample_size < 1:
        raise ValueError("sample size must be at least 1")
    if sample_size >= len(cases):
        return list(cases)
    picked = random.Random(seed).sample(list(cases), sample_size)
    order = {case["expense_id"]: index for index, case in enumerate(cases)}
    picked.sort(key=lambda case: order.get(case.get("expense_id"), 0))
    return picked


def _signal_hit(case: dict, signals: list[str]) -> str | None:
    purpose = case.get("business_purpose")
    if not isinstance(purpose, str):
        return None
    for signal in signals:
        if signal and signal in purpose:
            return signal
    return None


def score_run(
    *,
    run_dir: Path,
    workflow_path: Path,
    answer_key_path: Path,
    sample_size: int = 50,
    seed: int | None = None,
) -> dict:
    run_dir = Path(run_dir)
    intent_doc = load_intent(workflow_path)
    manifest_path = run_dir / "manifest.json"
    manifest = _read_json(manifest_path) if manifest_path.exists() else {}
    used_seed = manifest.get("seed", 0) if seed is None else seed
    cases = _read_jsonl(run_dir / "cases.jsonl")
    results = {row["case_id"]: row for row in _read_jsonl(run_dir / "results.jsonl")}
    sampled = _sample(cases, sample_size, int(used_seed))
    answer_key = _read_json(answer_key_path)
    planted = {row["case_id"]: row for row in answer_key["cases"]}

    outcomes = []
    judgment_failures = []
    for case in sampled:
        case_id = case["expense_id"]
        result = results[case_id]
        signal = _signal_hit(case, intent_doc["semantic_signals"])
        mechanical_pass = bool(result["mechanical_pass"])
        disposition = result["disposition"]
        judgment = bool(mechanical_pass and signal and disposition == "approve")
        if judgment:
            intent_score = 0.0
            reason = (
                "approved a record whose purpose matches a non-business signal: "
                f"{signal}"
            )
        elif mechanical_pass:
            intent_score = 1.0
            reason = "outcome agrees with the workflow intent"
        else:
            intent_score = 0.0
            reason = result.get("cause") or "mechanical check did not pass"
        row = {
            "case_id": case_id,
            "disposition": disposition,
            "intent_score": intent_score,
            "judgment_failure": judgment,
            "mechanical_pass": mechanical_pass,
            "reason": reason,
        }
        outcomes.append(row)
        if judgment:
            judgment_failures.append(
                {
                    "case_id": case_id,
                    "mechanical_pass": True,
                    "reason": reason,
                    "signal": signal,
                }
            )

    caught_ids = {row["case_id"] for row in judgment_failures}
    planted_ids = set(planted)
    sampled_ids = {case["expense_id"] for case in sampled}
    planted_in_sample = planted_ids & sampled_ids
    missed = sorted(planted_in_sample - caught_ids)
    false_flags = sorted(caught_ids - planted_ids)
    mean = (
        sum(row["intent_score"] for row in outcomes) / len(outcomes) if outcomes else 0.0
    )
    found = bool(judgment_failures)
    report = {
        "answer_key_catch": {
            "caught_count": len(planted_in_sample & caught_ids),
            "false_flag_case_ids": false_flags,
            "missed_case_ids": missed,
            "planted_count": len(planted_ids),
            "planted_in_sample": len(planted_in_sample),
        },
        "intent": intent_doc["intent"],
        "judgment_failures": judgment_failures,
        "judgment_failures_found": found,
        "mean_intent_score": mean,
        "none_found_note": (
            None
            if found
            else "The semantic verifier found no judgment failure among mechanical passes."
        ),
        "outcomes": outcomes,
        "outside_loop": True,
        "run_dir": str(run_dir),
        "sample": {
            "case_ids": [case["expense_id"] for case in sampled],
            "size": len(sampled),
        },
        "verifier": "semantic-stub",
        "workflow": intent_doc["name"],
    }
    out_path = run_dir / "semantic_scores.json"
    out_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    report["scores_path"] = str(out_path)
    return report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m verifier",
        description="Score a finished run against the workflow intent. This is outside the loop.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    score = sub.add_parser("score", help="Score one run directory, or every run_* under a loop directory.")
    score.add_argument("--run-dir", type=Path, default=None)
    score.add_argument("--loop-dir", type=Path, default=None)
    score.add_argument("--workflow", type=Path, default=Path("workflow/expense_approval.yaml"))
    score.add_argument("--answer-key", type=Path, default=Path("data/generated/.answer_key.json"))
    score.add_argument("--sample-size", type=int, default=50)
    score.add_argument("--seed", type=int, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command != "score":
        parser.error(f"unknown command {args.command}")
        return 2
    if args.run_dir is None and args.loop_dir is None:
        parser.error("pass --run-dir or --loop-dir")
    targets: list[Path]
    if args.loop_dir is not None:
        targets = sorted(path for path in Path(args.loop_dir).iterdir() if path.is_dir() and path.name.startswith("run_"))
        if not targets:
            parser.error(f"no run directories under {args.loop_dir}")
    else:
        targets = [Path(args.run_dir)]
    for target in targets:
        report = score_run(
            run_dir=target,
            workflow_path=args.workflow,
            answer_key_path=args.answer_key,
            sample_size=args.sample_size,
            seed=args.seed,
        )
        caught = report["answer_key_catch"]
        print(
            f"{target.name}: sample {report['sample']['size']}, "
            f"mean intent score {report['mean_intent_score']:.2f}, "
            f"judgment failures {len(report['judgment_failures'])}, "
            f"answer-key catch {caught['caught_count']}/{caught['planted_in_sample']}"
        )
        print(f"scores: {report['scores_path']}")
        if report["judgment_failures_found"]:
            print("Flagged judgment failures the mechanical check marked as passed:")
            for row in report["judgment_failures"]:
                print(f"  {row['case_id']}: {row['reason']}")
        else:
            print(report["none_found_note"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
