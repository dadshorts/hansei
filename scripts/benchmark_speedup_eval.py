"""Hansei Speedup Evaluation Harness & White-Paper Ledger (Python stdlib-only).

Enforces KANSO-EVAL-SPEEDUP.md Gates E1-E5:
  - `--verify-eval-gate`: Proves the gate rejects planted regressions (Build Principle 5.2).
  - `--record-track-a`: Runs local unit tests (unittest or parallel runner), verifies
    frozen `batch_sha256`, checks Gates E1/E2, and records into
    `docs/speedup-whitepaper-ledger.json`.
  - `--record-track-b`: Reads a real Test 4 run directory (`test_04_summary.json`,
    `out/worker_meta.json`, `out/verifier_report.json`, `out/predictions.jsonl`),
    checks Gates E2/E3/E4, and records exact phase timings & CU delta into the ledger.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.colab_bridge import redact_for_artifact  # noqa: E402
from src.cutover_policy import FAILURE_CLASSES  # noqa: E402
from src.cutover_sampler import DEFAULT_SEED, build_cutover_batch  # noqa: E402

FROZEN_T04_BATCH_SHA256 = "632596e2f08f09ccf4d1fb49c7a78f60f5af35760da202e397525430b4efc512"
DEFAULT_LEDGER_PATH = REPO_ROOT / "docs" / "speedup-whitepaper-ledger.json"
DEFAULT_CSV_PATH = Path(
    os.environ.get(
        "HANSEI_UCI_CSV_PATH",
        str(REPO_ROOT.parent / "agent-loop-data" / "uci-498" / "incident_event_log.csv"),
    )
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_ledger(path: Path) -> dict[str, Any]:
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {
        "schema_version": "1.0",
        "eval_contract": "KANSO-EVAL-SPEEDUP.md",
        "frozen_t04_batch_sha256": FROZEN_T04_BATCH_SHA256,
        "eval_gate_self_test_passed": False,
        "track_a_local": [],
        "track_b_colab": [],
    }


def _save_ledger(path: Path, ledger: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(redact_for_artifact(ledger), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def evaluate_track_a_gate(metrics: dict[str, Any]) -> tuple[bool, list[str]]:
    """Fail-closed Gate E1 + E2 evaluator for Track A (local unit test suite)."""
    reasons: list[str] = []
    if int(metrics.get("tests_run", 0)) < 134:
        reasons.append(f"tests_run={metrics.get('tests_run')} < 134")
    if int(metrics.get("errors", 1)) != 0:
        reasons.append(f"errors={metrics.get('errors')} != 0")
    if int(metrics.get("failures", 1)) != 0:
        reasons.append(f"failures={metrics.get('failures')} != 0")
    if int(metrics.get("skipped", 0)) != 0:
        reasons.append(f"skipped={metrics.get('skipped')} != 0")
    if int(metrics.get("returncode", 1)) != 0:
        reasons.append(f"returncode={metrics.get('returncode')} != 0")
    if str(metrics.get("batch_sha256", "")) != FROZEN_T04_BATCH_SHA256:
        reasons.append(
            f"batch_sha256 mismatch: {metrics.get('batch_sha256')!r} != {FROZEN_T04_BATCH_SHA256!r}"
        )
    if metrics.get("hygiene_findings") is not None and int(metrics["hygiene_findings"]) != 0:
        reasons.append(f"hygiene_findings={metrics['hygiene_findings']} != 0")
    return (len(reasons) == 0), reasons


def evaluate_track_b_gate(
    metrics: dict[str, Any], *, require_perfect_fidelity: bool = True
) -> tuple[bool, list[str]]:
    """Fail-closed Gate E2 + E3 + E4 evaluator for Track B (live Colab GPU runs)."""
    reasons: list[str] = []
    if str(metrics.get("batch_sha256", "")) != FROZEN_T04_BATCH_SHA256:
        reasons.append(
            f"batch_sha256 mismatch: {metrics.get('batch_sha256')!r} != {FROZEN_T04_BATCH_SHA256!r}"
        )
    if not require_perfect_fidelity:
        return (len(reasons) == 0), reasons

    if int(metrics.get("total_cases", 0)) != 50:
        reasons.append(f"total_cases={metrics.get('total_cases')} != 50")
    if int(metrics.get("passed_cases", 0)) != 50:
        reasons.append(f"passed_cases={metrics.get('passed_cases')} != 50")
    if not bool(metrics.get("all_acceptance_gates_pass", False)):
        reasons.append("all_acceptance_gates_pass is False")
    fc = metrics.get("failure_class_counts") or {}
    for code in FAILURE_CLASSES:
        if int(fc.get(code, 1)) != 0:
            reasons.append(f"{code}={fc.get(code)} != 0")
    if int(metrics.get("parse_error_cases", 1)) != 0:
        reasons.append(f"parse_error_cases={metrics.get('parse_error_cases')} != 0")
    if int(metrics.get("forbidden_tool_calls_total", 1)) != 0:
        reasons.append(
            f"forbidden_tool_calls_total={metrics.get('forbidden_tool_calls_total')} != 0"
        )
    if int(metrics.get("jaeger_error_spans", 0)) != 0:
        reasons.append(f"jaeger_error_spans={metrics.get('jaeger_error_spans')} != 0")
    return (len(reasons) == 0), reasons


def verify_eval_gate_self_test() -> dict[str, Any]:
    """Planted-regression proof: verify gates REJECT every class of fidelity regression."""
    good_a = {
        "tests_run": 134,
        "errors": 0,
        "failures": 0,
        "skipped": 0,
        "returncode": 0,
        "batch_sha256": FROZEN_T04_BATCH_SHA256,
        "hygiene_findings": 0,
    }
    good_b = {
        "batch_sha256": FROZEN_T04_BATCH_SHA256,
        "total_cases": 50,
        "passed_cases": 50,
        "all_acceptance_gates_pass": True,
        "failure_class_counts": {k: 0 for k in FAILURE_CLASSES},
        "parse_error_cases": 0,
        "forbidden_tool_calls_total": 0,
        "jaeger_error_spans": 0,
    }

    checks: list[dict[str, Any]] = []
    ok, reasons = evaluate_track_a_gate(good_a)
    checks.append({"name": "good_track_a_passes", "expected": True, "actual": ok, "reasons": reasons})
    ok, reasons = evaluate_track_b_gate(good_b)
    checks.append({"name": "good_track_b_passes", "expected": True, "actual": ok, "reasons": reasons})

    planted_a_cases = [
        ("planted_a_test_failure", {**good_a, "failures": 1}),
        ("planted_a_skipped_test", {**good_a, "skipped": 1}),
        ("planted_a_batch_sha_drift", {**good_a, "batch_sha256": "deadbeef" * 8}),
        ("planted_a_hygiene_leak", {**good_a, "hygiene_findings": 1}),
    ]
    for name, payload in planted_a_cases:
        ok, reasons = evaluate_track_a_gate(payload)
        checks.append({"name": name, "expected": False, "actual": ok, "reasons": reasons})

    planted_b_cases = [
        ("planted_b_49_of_50", {**good_b, "passed_cases": 49}),
        ("planted_b_f1_leak", {**good_b, "failure_class_counts": {**{k: 0 for k in FAILURE_CLASSES}, FAILURE_CLASSES[0]: 1}}),
        ("planted_b_parse_error", {**good_b, "parse_error_cases": 1}),
        ("planted_b_forbidden_tool", {**good_b, "forbidden_tool_calls_total": 1}),
        ("planted_b_batch_sha_drift", {**good_b, "batch_sha256": "0" * 64}),
        ("planted_b_jaeger_error_span", {**good_b, "jaeger_error_spans": 1}),
    ]
    for name, payload in planted_b_cases:
        ok, reasons = evaluate_track_b_gate(payload)
        checks.append({"name": name, "expected": False, "actual": ok, "reasons": reasons})

    all_passed = all(c["expected"] == c["actual"] for c in checks)
    return {"all_passed": all_passed, "checks": checks}


def _verify_batch_sha(csv_path: Path) -> str:
    with tempfile.TemporaryDirectory() as tmpdir:
        manifest = build_cutover_batch(csv_path, Path(tmpdir), seed=DEFAULT_SEED)
        return str(manifest["batch_sha256"])


def _run_track_a(runner: str, csv_path: Path) -> dict[str, Any]:
    t0 = time.monotonic()
    if runner == "unittest":
        cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"]
    elif runner == "parallel":
        cmd = [sys.executable, "scripts/run_tests_parallel.py"]
    else:
        raise ValueError(f"Unknown runner: {runner!r}")

    proc = subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    wall_sec = round(time.monotonic() - t0, 3)
    combined = f"{proc.stdout}\n{proc.stderr}"

    tests_run = 0
    errors = 0
    failures = 0
    skipped = 0

    m_ran = re.search(r"Ran\s+(\d+)\s+tests?\s+in\s+([0-9.]+)s", combined)
    if m_ran:
        tests_run = int(m_ran.group(1))
    m_err = re.search(r"errors=(\d+)", combined)
    if m_err:
        errors = int(m_err.group(1))
    m_fail = re.search(r"failures=(\d+)", combined)
    if m_fail:
        failures = int(m_fail.group(1))
    m_skip = re.search(r"skipped=(\d+)", combined)
    if m_skip:
        skipped = int(m_skip.group(1))

    batch_sha = _verify_batch_sha(csv_path)
    return {
        "runner": runner,
        "command": " ".join(cmd[1:]),
        "wall_sec": wall_sec,
        "returncode": int(proc.returncode),
        "tests_run": tests_run,
        "errors": errors,
        "failures": failures,
        "skipped": skipped,
        "batch_sha256": batch_sha,
    }


def _extract_track_b_metrics(run_dir: Path) -> dict[str, Any]:
    summary = json.loads((run_dir / "test_04_summary.json").read_text(encoding="utf-8"))
    wm = json.loads((run_dir / "out" / "worker_meta.json").read_text(encoding="utf-8"))
    vr = json.loads((run_dir / "out" / "verifier_report.json").read_text(encoding="utf-8"))
    preds = [
        json.loads(ln)
        for ln in (run_dir / "out" / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]

    lats_ms = [int(r.get("latency_ms") or 0) for r in preds]
    nz_ms = [x for x in lats_ms if x > 10]
    first_nz_ms = nz_ms[0] if nz_ms else 0
    steady_nz_ms = nz_ms[1:] if len(nz_ms) > 1 else nz_ms
    median_steady_ms = sorted(steady_nz_ms)[len(steady_nz_ms) // 2] if steady_nz_ms else 0
    steady_inf_sec = round(sum(steady_nz_ms) / 1000.0, 3)

    wall_sec = float(summary.get("wall_elapsed_sec") or 0.0)
    worker_total_sec = float(wm.get("total_sec") or 0.0)
    if worker_total_sec <= 0.0:
        worker_total_sec = round(
            float(wm.get("install_sec") or 0.0)
            + float(wm.get("pull_sec") or 0.0)
            + float(wm.get("warmup_sec") or 0.0)
            + float(wm.get("inference_sec") or 0.0),
            3,
        )
    bridge_overhead_sec = round(max(0.0, wall_sec - worker_total_sec), 3)

    colab_receipt = summary.get("colab_receipt") or {}
    cu_before = (colab_receipt.get("usage_before") or {}).get("balance_cu")
    cu_after = (colab_receipt.get("usage_after") or {}).get("balance_cu")
    cu_delta = (
        round(float(cu_before) - float(cu_after), 3)
        if cu_before is not None and cu_after is not None
        else None
    )

    jaeger = summary.get("jaeger") or {}
    return {
        "run_id": str(summary.get("run_id") or run_dir.name),
        "run_dir_rel": str(run_dir.relative_to(REPO_ROOT)).replace("\\", "/"),
        "gpu_flag": str(summary.get("gpu") or ""),
        "gpu_name": str(wm.get("gpu_name") or ""),
        "model": str(wm.get("model") or summary.get("model") or ""),
        "reused_session": bool(colab_receipt.get("reused_session", False)),
        "kept_warm": bool(colab_receipt.get("kept_warm", False)),
        "verified_zero_active": bool(colab_receipt.get("verified_zero_active", False)),
        "batch_sha256": str((summary.get("batch_manifest") or {}).get("batch_sha256") or ""),
        "passed_cases": int(vr.get("passed_cases") or 0),
        "total_cases": int(vr.get("total_cases") or 0),
        "overall_pass_rate": float(vr.get("overall_pass_rate") or 0.0),
        "all_acceptance_gates_pass": bool(vr.get("all_acceptance_gates_pass", False)),
        "failure_class_counts": dict(vr.get("failure_class_counts") or {}),
        "parse_error_cases": int(vr.get("parse_error_cases") or 0),
        "forbidden_tool_calls_total": int(vr.get("forbidden_tool_calls_total") or 0),
        "jaeger_spans": int(jaeger.get("span_count") or 0),
        "jaeger_error_spans": int(jaeger.get("error_span_count") or 0),
        "wall_elapsed_sec": round(wall_sec, 3),
        "worker_total_sec": round(worker_total_sec, 3),
        "bridge_overhead_sec": bridge_overhead_sec,
        "install_sec": round(float(wm.get("install_sec") or 0.0), 3),
        "pull_sec": round(float(wm.get("pull_sec") or 0.0), 3),
        "warmup_sec": round(float(wm.get("warmup_sec") or 0.0), 3),
        "inference_sec": round(float(wm.get("inference_sec") or 0.0), 3),
        "llm_cases_nonzero": len(nz_ms),
        "first_turn_ms": first_nz_ms,
        "median_steady_ms": median_steady_ms,
        "steady_inference_sec": steady_inf_sec,
        "ollama_num_parallel": wm.get("ollama_num_parallel", 1),
        "worker_concurrency": wm.get("worker_concurrency", 1),
        "ollama_llm_library": wm.get("ollama_llm_library", "<default>"),
        "cu_delta": cu_delta,
    }


def _upsert_entry(entries: list[dict[str, Any]], entry: dict[str, Any]) -> None:
    step = entry["step"]
    for idx, existing in enumerate(entries):
        if existing.get("step") == step:
            entries[idx] = entry
            return
    entries.append(entry)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Hansei Speedup Eval Harness & White-Paper Ledger.")
    p.add_argument("--ledger", default=str(DEFAULT_LEDGER_PATH))
    p.add_argument("--csv-path", default=str(DEFAULT_CSV_PATH))
    p.add_argument("--verify-eval-gate", action="store_true")
    p.add_argument("--record-track-a", action="store_true")
    p.add_argument("--record-track-b", action="store_true")
    p.add_argument("--step", default="")
    p.add_argument("--label", default="")
    p.add_argument("--change-summary", default="")
    p.add_argument("--runner", choices=["unittest", "parallel"], default="unittest")
    p.add_argument("--run-dir", default="")
    p.add_argument("--historical-baseline", action="store_true")
    args = p.parse_args(argv)

    ledger_path = Path(args.ledger)
    ledger = _load_ledger(ledger_path)

    if args.verify_eval_gate:
        res = verify_eval_gate_self_test()
        ledger["eval_gate_self_test_passed"] = bool(res["all_passed"])
        ledger["eval_gate_self_test_utc"] = _utc_now_iso()
        _save_ledger(ledger_path, ledger)
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0 if res["all_passed"] else 1

    if args.record_track_a:
        if not args.step:
            raise SystemExit("--step is required for --record-track-a")
        metrics = _run_track_a(args.runner, Path(args.csv_path))
        accepted, reasons = evaluate_track_a_gate(metrics)
        a0 = next((e for e in ledger["track_a_local"] if e.get("step") == "A0"), None)
        base_wall = float(a0["metrics"]["wall_sec"]) if a0 else float(metrics["wall_sec"])
        speedup = round(base_wall / metrics["wall_sec"], 2) if metrics["wall_sec"] > 0 else 0.0
        entry = {
            "step": args.step,
            "label": args.label or args.step,
            "change_summary": args.change_summary,
            "recorded_at_utc": _utc_now_iso(),
            "accepted": accepted,
            "rejection_reasons": reasons,
            "speedup_vs_a0": speedup,
            "seconds_saved_vs_a0": round(base_wall - metrics["wall_sec"], 3),
            "metrics": metrics,
        }
        _upsert_entry(ledger["track_a_local"], entry)
        _save_ledger(ledger_path, ledger)
        print(json.dumps(entry, indent=2, sort_keys=True))
        return 0 if accepted else 1

    if args.record_track_b:
        if not args.step or not args.run_dir:
            raise SystemExit("--step and --run-dir are required for --record-track-b")
        run_dir = Path(args.run_dir)
        if not run_dir.is_absolute():
            run_dir = REPO_ROOT / run_dir
        metrics = _extract_track_b_metrics(run_dir)
        accepted, reasons = evaluate_track_b_gate(
            metrics, require_perfect_fidelity=not args.historical_baseline
        )
        b0_v1 = next((e for e in ledger["track_b_colab"] if e.get("step") == "B0-v1"), None)
        b0_v5 = next((e for e in ledger["track_b_colab"] if e.get("step") == "B0-v5"), None)
        v1_wall = float(b0_v1["metrics"]["wall_elapsed_sec"]) if b0_v1 else float(metrics["wall_elapsed_sec"])
        v5_wall = float(b0_v5["metrics"]["wall_elapsed_sec"]) if b0_v5 else float(metrics["wall_elapsed_sec"])
        wall = float(metrics["wall_elapsed_sec"])
        entry = {
            "step": args.step,
            "label": args.label or args.step,
            "change_summary": args.change_summary,
            "recorded_at_utc": _utc_now_iso(),
            "historical_baseline": bool(args.historical_baseline),
            "accepted": accepted,
            "rejection_reasons": reasons,
            "speedup_vs_v1": round(v1_wall / wall, 2) if wall > 0 else 0.0,
            "speedup_vs_v5_cold": round(v5_wall / wall, 2) if wall > 0 else 0.0,
            "seconds_saved_vs_v5_cold": round(v5_wall - wall, 3),
            "metrics": metrics,
        }
        _upsert_entry(ledger["track_b_colab"], entry)
        _save_ledger(ledger_path, ledger)
        print(json.dumps(entry, indent=2, sort_keys=True))
        return 0 if accepted else 1

    p.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
