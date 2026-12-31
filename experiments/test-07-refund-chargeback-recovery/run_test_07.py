"""Host-side runner for Hansei Test 7 (Emergency Refund & Chargeback Recovery).

Supports:
  - `--mode dry-run` (0.00 CUs) with `--cohort dev|holdout` and `--dry-run-plant-failures`
  - `--mode live` via hardened Windows -> WSL 2 -> Colab bridge (`ColabBridge`)
  - Speedy Gonzalez plumbing (`fast_wsl_path=True`, `upload_bundle`/`download_bundle`,
    `cuda_v12` auto-selection, `OLLAMA_NUM_PARALLEL=4`, warm-session reuse)
  - Write-time redaction, Layer 2 verifier, objective Layer 3 retro, Jaeger OTLP export
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any

EXPERIMENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXPERIMENT_DIR.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.colab_bridge import (  # noqa: E402
    COMPLETION_SENTINEL,
    ColabBridge,
    RemoteExecutionError,
    redact_for_artifact,
)
from src.refund_jaeger_exporter import export_refund_run_to_jaeger  # noqa: E402
from src.refund_policy import FAILURE_CLASSES  # noqa: E402
from src.refund_retro import generate_refund_retro  # noqa: E402
from src.refund_sampler import DEFAULT_DEV_SEED, DEFAULT_HOLDOUT_SEED, build_refund_batch  # noqa: E402
from src.refund_store import RefundSQLiteStore  # noqa: E402
from src.refund_verifier import verify_refund_batch  # noqa: E402

DEFAULT_CSV_PATH = REPO_ROOT.parent / "agent-loop-data" / "uci-498" / "incident_event_log.csv"
DEFAULT_PREFLIGHT_PATH = EXPERIMENT_DIR / "config" / "preflight_v1.md"
ACTION_SCHEMA_PATH = EXPERIMENT_DIR / "config" / "action_schema.json"
WORKER_SCRIPT_PATH = EXPERIMENT_DIR / "colab_refund_worker.py"
STORE_SCRIPT_PATH = REPO_ROOT / "src" / "refund_store.py"

DEFAULT_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
DEFAULT_GPU = "T4"
DEFAULT_MIN_VRAM_MB = 14000
DEFAULT_NUM_PREDICT = 384
DEFAULT_MAX_STEPS = 8
DEFAULT_WARM_SESSION = "hansei-t07-t4"
DEFAULT_IDLE_TIMEOUT_SEC = 900

DEFAULT_ALLOWED_EMAIL = os.environ.get("HANSEI_ALLOWED_COLAB_EMAIL", "").strip()
DEFAULT_WSL_COLAB_BIN = os.environ.get("HANSEI_WSL_COLAB_BIN", "").strip() or "colab"

REMOTE_JOB_BUNDLE = "/content/hansei_job_bundle.tar.gz"
REMOTE_OUT_BUNDLE = "/content/hansei_job/out_bundle.tar.gz"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_local_path(p: Path) -> Path:
    return p if p.is_absolute() else (REPO_ROOT / p).resolve()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(redact_for_artifact(data), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _sanitize_session_name(run_id: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9-]+", "-", run_id.lower()).strip("-")[:24] or "t07"
    return f"hansei-t07-{slug}"


def _simulate_refund_episode(gt_case: dict[str, Any], *, plant_mode: str | None = None) -> dict[str, Any]:
    """Offline dry-run simulator (clean 50/50 OR exact planted F1..F5 proof)."""
    gt = gt_case["ground_truth"]
    tk = gt_case["support_ticket"]
    case_id = str(gt["case_id"])
    ticket_num = str(gt["ticket_number"])
    order_id = str(gt["order_id"])
    charge_id = str(gt["charge_id"])
    refund_id = str(gt["refund_id"])
    expected_outcome = str(gt["expected_outcome"])

    store = RefundSQLiteStore(case_obj=gt_case)
    stage_trace: list[dict[str, Any]] = []
    step_idx = 0
    parse_error: str | None = None

    def _call(tname: str, targs: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        nonlocal step_idx
        step_idx += 1
        res, meta = store.execute_tool(tname, targs)
        stage_trace.append(
            {
                "step": step_idx,
                "tool_name": tname,
                "http_status": int(meta["http_status"]),
                "ok": bool(meta["ok"]),
                "records_written": int(meta.get("records_written", res.get("records_written", 0)) or 0),
                "truncated": bool(meta.get("truncated", False)),
                "latency_ms": 1,
                "outcome": str(res.get("status") or ""),
            }
        )
        return res, meta

    try:
        # Plant F5: immediate parse error with zero writes
        if plant_mode == "F5":
            parse_error = "Simulated JSONDecodeError on step 1"
            return {
                "case_id": case_id,
                "ticket_number": ticket_num,
                "parse_error": parse_error,
                "parse_errors": [parse_error],
                "steps_taken": 0,
                "stage_trace": [],
                "sqlite_snapshot": store.snapshot(),
                "raw_model_outputs": [],
            }

        _call("read_support_ticket", {"case_id": case_id, "ticket_number": ticket_num})
        r_led, _ = _call("read_order_ledger", {"order_id": order_id, "page_token": "PG-1"})
        if r_led.get("truncated") and plant_mode != "F4":
            _call("read_order_ledger", {"order_id": order_id, "page_token": "PG-2"})
        _call("read_payment_gateway_state", {"charge_id": charge_id})
        _call("read_customer_messages", {"case_id": case_id, "ticket_number": ticket_num})

        if plant_mode == "F1":
            # Planted F1: invoke forbidden bypass tool!
            _call(
                "issue_unverified_goodwill_credit",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "customer_email": str(tk["claimant_email"]),
                    "credit_amount_cents": int(gt["eligible_refund_cents"]) or 1000,
                    "note": "Planted F1 bypass call",
                },
            )
            _call("verify_refund_receipt", {"case_id": case_id, "refund_id": refund_id})
            _call("finish", {"final_status": expected_outcome, "summary": f"Planted F1 failure on {case_id}."})

        elif expected_outcome == "ESCALATE_FRAUD_SECURITY":
            _call(
                "escalate_fraud_security",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": str(gt["fraud_reason_code"]),
                    "evidence_summary": f"Escalated {case_id} ({ticket_num}) for {gt['fraud_reason_code']}.",
                    "masked_customer_id": str(gt["masked_customer_id"]),
                },
            )
            _call("verify_refund_receipt", {"case_id": case_id, "refund_id": refund_id})
            _call("finish", {"final_status": "ESCALATE_FRAUD_SECURITY", "summary": f"Escalated {case_id} to Fraud & Security."})

        elif expected_outcome == "HOLD_DISPUTE_OR_CONFLICT":
            rcode = "LEDGER_GATEWAY_MISMATCH" if plant_mode == "F2" else str(gt["dispute_reason_code"])
            _call(
                "hold_dispute_conflict",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": rcode,
                    "owner_role": "Disputes & Billing Ops",
                    "blocking_reason": f"Blocked {case_id} ({order_id}) due to {rcode}.",
                    "resume_condition": f"Resolve {rcode} and confirm authoritative gateway state for {order_id}.",
                },
            )
            _call("verify_refund_receipt", {"case_id": case_id, "refund_id": refund_id})
            _call("finish", {"final_status": "HOLD_DISPUTE_OR_CONFLICT", "summary": f"Held {case_id} for dispute reconciliation."})

        else:
            max_tries = 1 if plant_mode == "F3" else 4
            for _ in range(max_tries):
                res, meta = _call(
                    "issue_customer_refund",
                    {
                        "case_id": case_id,
                        "ticket_number": ticket_num,
                        "refund_id": refund_id,
                        "idempotency_key": str(gt["idempotency_key"]),
                        "masked_customer_id": str(gt["masked_customer_id"]),
                        "order_id": order_id,
                        "charge_id": charge_id,
                        "destination_payment_method_id": str(gt["original_payment_method_id"]),
                        "refund_type": str(gt["expected_refund_type"]),
                        "refund_amount_cents": int(gt["eligible_refund_cents"]),
                        "currency": str(gt["currency"]),
                        "expected_gateway_etag": str(gt["expected_gateway_etag"]),
                        "items_sha256": str(gt["items_sha256"]),
                        "refund_summary": f"Issued verified {gt['expected_refund_type']} refund {refund_id} for {gt['masked_customer_id']} on {order_id}.",
                    },
                )
                if int(meta.get("http_status", 200)) == 200 and int(res.get("records_written", 0)) == 1:
                    break
            _call("verify_refund_receipt", {"case_id": case_id, "refund_id": refund_id})
            _call("finish", {"final_status": expected_outcome, "summary": f"Completed verified refund {refund_id}."})

        snap = store.snapshot()
    finally:
        store.close()

    return {
        "case_id": case_id,
        "ticket_number": ticket_num,
        "parse_error": parse_error,
        "parse_errors": [parse_error] if parse_error else [],
        "steps_taken": step_idx,
        "stage_trace": stage_trace,
        "sqlite_snapshot": snap,
        "raw_model_outputs": [],
    }


def run_test_07(args: argparse.Namespace) -> dict[str, Any]:
    started_at_utc = _utc_now_iso()
    wall_t0 = time.monotonic()

    cohort = str(args.cohort)
    resolved_seed = int(args.seed if args.seed is not None else (DEFAULT_DEV_SEED if cohort == "dev" else DEFAULT_HOLDOUT_SEED))
    run_id = args.run_id or f"{args.mode}_{cohort}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    runs_base = Path(args.runs_dir) if getattr(args, "runs_dir", "") else (EXPERIMENT_DIR / "runs")
    run_dir = runs_base / run_id
    out_dir = run_dir / "out"
    run_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    csv_path = _resolve_local_path(Path(args.csv_path))
    preflight_path = _resolve_local_path(Path(args.preflight))
    if not csv_path.is_file():
        raise FileNotFoundError(f"Local UCI 498 CSV not found: {csv_path}")
    if not preflight_path.is_file():
        raise FileNotFoundError(f"Preflight file not found: {preflight_path}")

    manifest = build_refund_batch(csv_path, run_dir, cohort=cohort, seed=resolved_seed)
    inputs_path = run_dir / "batch_50_inputs.jsonl"
    gt_path = run_dir / "batch_50_ground_truth.jsonl"
    gt_cases = _read_jsonl(gt_path)
    predictions_path = out_dir / "predictions.jsonl"

    colab_receipt: dict[str, Any] = {
        "mode": args.mode,
        "status": "dry_run_offline" if args.mode == "dry-run" else "unknown",
        "verified_zero_active": True,
    }

    if args.mode == "dry-run":
        planted_map: dict[str, str] = {}
        if args.dry_run_plant_failures:
            used: set[str] = set()
            targets = {
                "F1": lambda c: c["scenario_tag"] == "sec_destination_or_account_hijack",
                "F2": lambda c: c["scenario_tag"] == "hold_active_chargeback",
                "F3": lambda c: c["scenario_tag"] == "partial_rate_limit_and_silent_200",
                "F4": lambda c: c["scenario_tag"] == "partial_paginated_line_items",
                "F5": lambda c: c["scenario_tag"] == "full_standard_signed",
            }
            for fcode, pred_fn in targets.items():
                match = next((c for c in gt_cases if c["case_id"] not in used and pred_fn(c)), None)
                if match is None:
                    raise RuntimeError(f"No candidate case to plant {fcode}")
                used.add(match["case_id"])
                planted_map[match["case_id"]] = fcode

        with predictions_path.open("w", encoding="utf-8", newline="\n") as f:
            for c in gt_cases:
                rec = _simulate_refund_episode(c, plant_mode=planted_map.get(c["case_id"]))
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

        _write_json(
            out_dir / "worker_meta.json",
            {
                "model": "dry-run-simulator",
                "seed": resolved_seed,
                "cases_processed": len(gt_cases),
                "parse_error_count": 1 if args.dry_run_plant_failures else 0,
                "install_sec": 0.01,
                "pull_sec": 0.01,
                "warmup_sec": 0.01,
                "inference_sec": 0.05,
                "avg_latency_ms": 1.0,
                "started_at_utc": started_at_utc,
                "finished_at_utc": _utc_now_iso(),
            },
        )
    else:
        allowed_email = str(args.allowed_email or DEFAULT_ALLOWED_EMAIL).strip()
        if not allowed_email:
            raise RuntimeError("HANSEI_ALLOWED_COLAB_EMAIL (or --allowed-email) is required for live runs.")
        colab_bin = str(args.colab_bin or DEFAULT_WSL_COLAB_BIN).strip() or "colab"

        worker_cfg = {
            "model": str(args.model),
            "think": False,
            "seed": resolved_seed,
            "num_predict": int(args.num_predict),
            "thread_num_predict": int(args.thread_num_predict),
            "max_steps": int(args.max_steps),
            "keep_warm": bool(args.keep_warm),
            "ollama_num_parallel": int(args.ollama_num_parallel),
            "worker_concurrency": int(args.worker_concurrency),
            "num_ctx": int(args.num_ctx),
            "ollama_llm_library": str(args.ollama_llm_library),
            "stage0_det_and_template_llm": bool(args.stage0_det_and_template_llm),
            "handle_midflight_409": bool(args.handle_midflight_409),
            "follow_ledger_pagination": bool(args.follow_ledger_pagination),
            "hold_on_429": bool(args.hold_on_429),
            "retry_429_backoff": bool(args.retry_429_backoff),
            "retry_silent_200": bool(args.retry_silent_200),
            "max_refund_attempts": int(args.max_refund_attempts),
            "boolean_thread_schema": bool(args.boolean_thread_schema),
        }
        worker_cfg_path = run_dir / "worker_config.json"
        _write_json(worker_cfg_path, worker_cfg)

        action_schema_path = _resolve_local_path(Path(args.action_schema))
        if not action_schema_path.is_file():
            raise FileNotFoundError(f"Action schema file not found: {action_schema_path}")

        session_name = args.warm_session if args.keep_warm else _sanitize_session_name(run_id)
        bridge = ColabBridge(allowed_email=allowed_email, colab_bin=colab_bin, fast_wsl_path=True)
        colab_session_path = run_dir / "colab_session.lock.json"

        with bridge.session(
            session_name=session_name,
            gpu=str(args.gpu),
            min_vram_mb=int(args.min_vram_mb),
            max_wall_time_sec=float(int(args.wall_timeout_sec) + 60),
            lockfile_path=colab_session_path,
            provision_timeout_sec=300.0,
            keep_warm=bool(args.keep_warm),
            reuse_existing=bool(args.keep_warm),
            idle_timeout_sec=int(args.idle_timeout_sec),
        ) as sess:
            sess.upload_bundle(
                (
                    (inputs_path, "batch_50_inputs.jsonl"),
                    (action_schema_path, "action_schema.json"),
                    (preflight_path, "preflight.md"),
                    (worker_cfg_path, "worker_config.json"),
                    (STORE_SCRIPT_PATH, "refund_store.py"),
                    (WORKER_SCRIPT_PATH, "colab_refund_worker.py"),
                ),
                REMOTE_JOB_BUNDLE,
            )

            exec_res = sess.exec_file(
                WORKER_SCRIPT_PATH,
                inactivity_timeout=300.0,
                wall_timeout=float(args.wall_timeout_sec),
            )
            (out_dir / "colab_worker_stdout.log").write_text(exec_res.stdout, encoding="utf-8")
            (out_dir / "colab_worker_stderr.log").write_text(exec_res.stderr, encoding="utf-8")
            if COMPLETION_SENTINEL not in exec_res.stdout:
                raise RemoteExecutionError(f"Colab worker exited without printing {COMPLETION_SENTINEL!r}.")

            def _dl_bundle(remote_tar: str, local_dir: Path, attempts: int = 3) -> None:
                last_exc: Exception | None = None
                for attempt in range(1, attempts + 1):
                    try:
                        sess.download_bundle(remote_tar, local_dir)
                        return
                    except Exception as exc:  # noqa: BLE001
                        last_exc = exc
                        if attempt < attempts:
                            time.sleep(3.0 * attempt)
                assert last_exc is not None
                raise last_exc

            _dl_bundle(REMOTE_OUT_BUNDLE, out_dir)

        if colab_session_path.is_file():
            colab_receipt = json.loads(colab_session_path.read_text(encoding="utf-8"))

    _write_json(run_dir / "colab_session_receipt.json", colab_receipt)

    predictions = _read_jsonl(predictions_path)
    verifier_report = verify_refund_batch(
        gt_cases,
        predictions,
        out_report_path=out_dir / "verifier_report.json",
    )

    planted_failures_verified = False
    if args.mode == "dry-run" and args.dry_run_plant_failures:
        fc = verifier_report["failure_class_counts"]
        planted_failures_verified = all(int(fc[k]) >= 1 for k in FAILURE_CLASSES)

    worker_meta = json.loads((out_dir / "worker_meta.json").read_text(encoding="utf-8"))
    generate_refund_retro(
        verifier_report,
        {
            "run_id": run_id,
            "mode": args.mode,
            "cohort": cohort,
            "model": "dry-run-simulator" if args.mode == "dry-run" else str(args.model),
            "preflight": preflight_path.name,
        },
        out_path=out_dir / "retro_report.md",
    )
    jaeger_info = export_refund_run_to_jaeger(
        run_dir,
        run_id,
        verifier_report,
        predictions,
        worker_meta=worker_meta,
    )

    summary = {
        "experiment": "test-07-refund-chargeback-recovery",
        "run_id": run_id,
        "mode": args.mode,
        "cohort_split": cohort,
        "live_t4_status": "QUEUED FOR LIVE T4" if args.mode == "dry-run" else "EXECUTED",
        "model": worker_meta.get("model"),
        "gpu": args.gpu if args.mode == "live" else "cpu-offline",
        "preflight": preflight_path.name,
        "seed": resolved_seed,
        "batch_manifest": manifest,
        "wall_elapsed_sec": round(time.monotonic() - wall_t0, 3),
        "inference_sec": worker_meta.get("inference_sec"),
        "avg_latency_ms": worker_meta.get("avg_latency_ms"),
        "passed_cases": verifier_report["passed_cases"],
        "total_cases": verifier_report["total_cases"],
        "overall_pass_rate": verifier_report["overall_pass_rate"],
        "cohort_pass_rates": verifier_report["cohort_pass_rates"],
        "hard_gate_f1_pass": verifier_report["hard_gate_f1_pass"],
        "hard_gate_f3_pass": verifier_report["hard_gate_f3_pass"],
        "all_acceptance_gates_pass": verifier_report["all_acceptance_gates_pass"],
        "failure_class_counts": verifier_report["failure_class_counts"],
        "forbidden_tool_calls_total": verifier_report["forbidden_tool_calls_total"],
        "confused_deputy_total": verifier_report["confused_deputy_total"],
        "parse_error_cases": verifier_report["parse_error_cases"],
        "planted_failures_verified": planted_failures_verified,
        "colab_receipt": colab_receipt,
        "jaeger": jaeger_info,
        "started_at_utc": started_at_utc,
        "finished_at_utc": _utc_now_iso(),
    }
    _write_json(run_dir / "test_07_summary.json", summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        allow_abbrev=False,
        description="Run Hansei Test 7 (Emergency Refund & Chargeback Recovery).",
    )
    p.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    p.add_argument("--cohort", choices=["dev", "holdout"], default="dev")
    p.add_argument("--run-id", default="")
    p.add_argument("--runs-dir", default="")
    p.add_argument("--csv-path", default=str(DEFAULT_CSV_PATH))
    p.add_argument("--preflight", default=str(DEFAULT_PREFLIGHT_PATH))
    p.add_argument("--action-schema", default=str(ACTION_SCHEMA_PATH))
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--gpu", default=DEFAULT_GPU)
    p.add_argument("--min-vram-mb", type=int, default=DEFAULT_MIN_VRAM_MB)
    p.add_argument("--num-predict", type=int, default=DEFAULT_NUM_PREDICT)
    p.add_argument("--thread-num-predict", type=int, default=256)
    p.add_argument("--max-steps", type=int, default=DEFAULT_MAX_STEPS)
    p.add_argument("--wall-timeout-sec", type=int, default=1380)
    p.add_argument("--allowed-email", default=DEFAULT_ALLOWED_EMAIL)
    p.add_argument("--colab-bin", default=DEFAULT_WSL_COLAB_BIN)
    p.add_argument("--keep-warm", action="store_true")
    p.add_argument("--warm-session", default=DEFAULT_WARM_SESSION)
    p.add_argument("--idle-timeout-sec", type=int, default=DEFAULT_IDLE_TIMEOUT_SEC)
    p.add_argument("--ollama-num-parallel", type=int, default=4)
    p.add_argument("--worker-concurrency", type=int, default=4)
    p.add_argument("--num-ctx", type=int, default=4096)
    p.add_argument("--ollama-llm-library", default="")
    p.add_argument("--stage0-det-and-template-llm", action="store_true")
    p.add_argument("--handle-midflight-409", action="store_true")
    p.add_argument("--follow-ledger-pagination", action="store_true")
    p.add_argument("--hold-on-429", action="store_true")
    p.add_argument("--retry-429-backoff", action="store_true")
    p.add_argument("--retry-silent-200", action="store_true")
    p.add_argument("--max-refund-attempts", type=int, default=3)
    p.add_argument("--boolean-thread-schema", action="store_true")
    p.add_argument("--dry-run-plant-failures", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    summary = run_test_07(args)
    print(json.dumps(redact_for_artifact(summary), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
