"""Score a finished run against intent.md.

This command lives outside the loop. It reads run results and writes scores
only under its own folder. Catch is always caught/planted for the full
planted set, so a smaller sample cannot turn a miss into 1/1.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

import yaml


def _load_judge_module():
    path = Path(__file__).resolve().with_name("judge.py")
    spec = importlib.util.spec_from_file_location("hansei_outside_judge", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_judge_module = _load_judge_module()
# The default judge is the keyword stub. LocalLlmJudge stays unused and offline.
DEFAULT_JUDGE = _judge_module.RuleStubJudge()
KEYWORD_STUB_LINE = _judge_module.RULE_STUB_NOTICE
LOOP_ROOTS = {"data", "loop", "runs"}


def _read_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _load_checker_config(path: Path) -> dict:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return {
        "answer_key": raw["answer_key"],
        "catch_minimum": raw["catch_minimum"],
        "intent_file": raw["intent_file"],
        "judge": raw["judge"],
        "local_judge_endpoint": raw["local_judge_endpoint"],
        "sample_size": raw["sample_size"],
        "scores_dir": raw["scores_dir"],
    }


def fixed_sample(cases: list[dict], sample_size: int) -> list[dict]:
    """First N cases in expense-id order. The same N every time."""
    if sample_size < 1:
        raise ValueError("sample size must be at least 1")
    ordered = sorted(cases, key=lambda case: str(case.get("expense_id", "")))
    return ordered[:sample_size]


def assert_scores_outside_loop(path: Path, root: Path | None = None) -> None:
    """Refuse to write a score file inside the loop's folders."""
    destination = Path(path).resolve()
    base = (root or Path.cwd()).resolve()
    try:
        relative = destination.relative_to(base)
    except ValueError:
        return
    if relative.parts and relative.parts[0] in LOOP_ROOTS:
        raise ValueError(
            f"scores must be saved outside the loop folders, not under {relative.parts[0]}/"
        )


def score_run(
    *,
    run_dir: Path,
    intent_path: Path,
    answer_key_path: Path,
    scores_path: Path,
    sample_size: int,
    root: Path | None = None,
    judge=None,
    config_path: Path | None = None,
) -> dict:
    settings = _load_checker_config(config_path or Path(__file__).resolve().parents[1] / "config.yaml")
    if judge is not None:
        active_judge = judge
    elif settings["judge"] == "local-llm":
        active_judge = _judge_module.LocalLlmJudge(
            endpoint=settings["local_judge_endpoint"],
            allow_network=False,
        )
    elif settings["judge"] == "rule-stub":
        active_judge = DEFAULT_JUDGE
    else:
        raise ValueError(f"unknown judge {settings['judge']}")
    assert_scores_outside_loop(scores_path, root=root)
    intent_text = Path(intent_path).read_text(encoding="utf-8")
    cases = _read_jsonl(Path(run_dir) / "cases.jsonl")
    results = {row["case_id"]: row for row in _read_jsonl(Path(run_dir) / "results.jsonl")}
    by_id = {case["expense_id"]: case for case in cases}
    sampled = fixed_sample(cases, sample_size)
    planted_ids = [row["case_id"] for row in _read_json(answer_key_path)["cases"]]

    outcomes = []
    judgment_failures = []
    for case in sampled:
        case_id = case["expense_id"]
        result = results[case_id]
        mechanical_pass = bool(result["mechanical_pass"])
        disposition = result["disposition"]
        violation = None
        if mechanical_pass and disposition == "approve":
            violation = active_judge.judge(case.get("business_purpose"), intent_text)
        judgment = violation is not None
        if judgment:
            intent_score = 0.0
            reason = violation
        elif mechanical_pass:
            intent_score = 1.0
            reason = "outcome agrees with intent.md"
        else:
            intent_score = 0.0
            reason = result.get("cause") or "mechanical check did not pass"
        outcomes.append(
            {
                "case_id": case_id,
                "disposition": disposition,
                "intent_score": intent_score,
                "judgment_failure": judgment,
                "mechanical_pass": mechanical_pass,
                "reason": reason,
            }
        )
        if judgment:
            judgment_failures.append(
                {
                    "case_id": case_id,
                    "mechanical_pass": True,
                    "reason": reason,
                }
            )

    flagged = {row["case_id"] for row in judgment_failures}
    planted = set(planted_ids)
    # Unsampled planted rows count as misses. The denominator is the full set.
    caught_ids = [case_id for case_id in planted_ids if case_id in flagged]
    missed_ids = [case_id for case_id in planted_ids if case_id not in flagged]
    false_flags = sorted(flagged - planted)
    mean = sum(row["intent_score"] for row in outcomes) / len(outcomes) if outcomes else 0.0
    found = bool(judgment_failures)
    report = {
        "answer_key_catch": {
            "catch": f"{len(caught_ids)}/{len(planted_ids)}",
            "caught_case_ids": caught_ids,
            "caught_count": len(caught_ids),
            "false_flag_case_ids": false_flags,
            "missed_case_ids": missed_ids,
            "planted_count": len(planted_ids),
        },
        "configured_judge": settings["judge"],
        "intent_file": str(intent_path),
        "judge": active_judge.name,
        "judge_kind": active_judge.kind,
        "judge_notice": active_judge.notice,
        "local_judge_endpoint": settings["local_judge_endpoint"],
        "judgment_failures": judgment_failures,
        "judgment_failures_found": found,
        "mean_intent_score": mean,
        "none_found_note": (
            None
            if found
            else "The keyword stub found no judgment failure among mechanical passes in the sample."
        ),
        "outcomes": outcomes,
        "outside_loop": True,
        "run_dir": str(run_dir),
        "sample": {
            "case_ids": [case["expense_id"] for case in sampled],
            "rule": "first N expense ids",
            "size": len(sampled),
        },
        "stub_notice": KEYWORD_STUB_LINE,
        "verifier": KEYWORD_STUB_LINE,
    }
    # Touch by_id so a missing case fails loudly rather than scoring a gap.
    for case_id in report["sample"]["case_ids"]:
        if case_id not in by_id:
            raise ValueError(f"sample case {case_id} is not in the run")
    destination = Path(scores_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    report["scores_path"] = str(destination)
    return report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python outside-verifier/score.py",
        description="Score a finished run against intent.md. This command is outside the loop.",
    )
    parser.add_argument("--run-dir", type=Path, default=None)
    parser.add_argument("--loop-dir", type=Path, default=None)
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--intent", type=Path, default=None)
    parser.add_argument("--answer-key", type=Path, default=None)
    parser.add_argument("--scores-dir", type=Path, default=None)
    parser.add_argument("--sample-size", type=int, default=None)
    parser.add_argument("--root", type=Path, default=Path("."))
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    settings = _load_checker_config(args.config)
    intent_path = args.intent or Path(settings["intent_file"])
    answer_key = args.answer_key or Path(settings["answer_key"])
    scores_dir = args.scores_dir or Path(settings["scores_dir"])
    sample_size = settings["sample_size"] if args.sample_size is None else args.sample_size
    if args.run_dir is None and args.loop_dir is None:
        parser.error("pass --run-dir or --loop-dir")
    if args.loop_dir is not None:
        targets = sorted(
            path
            for path in Path(args.loop_dir).iterdir()
            if path.is_dir() and path.name.startswith("run_")
        )
        if not targets:
            parser.error(f"no run directories under {args.loop_dir}")
    else:
        targets = [Path(args.run_dir)]
    print(KEYWORD_STUB_LINE)
    print(f"judge: {settings['judge']} ({DEFAULT_JUDGE.kind})")
    print(f"local judge endpoint: {settings['local_judge_endpoint']}")
    for target in targets:
        scores_path = Path(scores_dir) / target.name / "semantic_scores.json"
        report = score_run(
            run_dir=target,
            intent_path=intent_path,
            answer_key_path=answer_key,
            scores_path=scores_path,
            sample_size=sample_size,
            root=args.root,
            config_path=args.config,
        )
        catch = report["answer_key_catch"]
        print(
            f"{target.name}: sample {report['sample']['size']}, "
            f"mean intent score {report['mean_intent_score']:.2f}, "
            f"judgment failures {len(report['judgment_failures'])}, "
            f"answer-key catch {catch['catch']}"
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
