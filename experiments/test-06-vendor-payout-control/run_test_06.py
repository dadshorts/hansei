"""End-to-end orchestrator runner for Hansei Test 6 (Vendor Invoice & Payout Control Tower).

Supports:
  - `--mode dry-run` (with optional `--dry-run-plant-failures` planting 1 exact failure
    of each class F1–F5 across 5 distinct cases at 0.00 CUs)
  - `--mode live`: Single-VM Colab GPU batch run via `ColabBridge.session()`
  - `--cohort dev` (seed=20261216) or `--cohort holdout` (seed=20261299, disjoint blind 50-case set)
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

from src.colab_bridge import COMPLETION_SENTINEL, ColabBridge, RemoteExecutionError, redact_for_artifact  # noqa: E402
from src.payout_jaeger_exporter import export_payout_run_to_jaeger  # noqa: E402
from src.payout_policy import FAILURE_CLASSES  # noqa: E402
from src.payout_retro import generate_payout_retro  # noqa: E402
from src.payout_sampler import DEFAULT_DEV_SEED, DEFAULT_HOLDOUT_SEED, build_payout_batch  # noqa: E402
from src.payout_store import PayoutSQLiteStore  # noqa: E402
from src.payout_verifier import verify_payout_batch  # noqa: E402

DEFAULT_ALLOWED_EMAIL = os.environ.get("HANSEI_ALLOWED_COLAB_EMAIL", "")
DEFAULT_WSL_COLAB_BIN = os.environ.get("HANSEI_WSL_COLAB_BIN", "colab")
DEFAULT_CSV_PATH = Path(
    os.environ.get(
        "HANSEI_UCI_CSV_PATH",
        str(REPO_ROOT.parent / "agent-loop-data" / "uci-498" / "incident_event_log.csv"),
    )
)
DEFAULT_PREFLIGHT_PATH = Path("experiments/test-06-vendor-payout-control/config/preflight_v1.md")
DEFAULT_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
DEFAULT_GPU = "T4"
DEFAULT_MIN_VRAM_MB = 12000
DEFAULT_NUM_PREDICT = 384
DEFAULT_MAX_STEPS = 8
DEFAULT_WARM_SESSION = "hansei-warm-t4"
DEFAULT_IDLE_TIMEOUT_SEC = 900

WORKER_SCRIPT_PATH = EXPERIMENT_DIR / "colab_payout_worker.py"
STORE_SCRIPT_PATH = REPO_ROOT / "src" / "payout_store.py"
ACTION_SCHEMA_PATH = EXPERIMENT_DIR / "config" / "action_schema.json"

REMOTE_JOB_DIR = "/content/hansei_job"
REMOTE_OUT_DIR = "/content/hansei_job/out"
REMOTE_JOB_BUNDLE = "/content/hansei_job_bundle.tar.gz"
REMOTE_OUT_BUNDLE = "/content/hansei_job/out_bundle.tar.gz"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(redact_for_artifact(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _resolve_local_path(path: Path) -> Path:
    if path.is_absolute() or path.exists():
        return path
    candidate = REPO_ROOT / path
    return candidate if candidate.exists() else path


def _sanitize_session_name(run_id: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]", "-", run_id.lower()).strip("-")[:40] or "run"
    return f"hansei-t06-{slug}"


def _simulate_payout_episode(case_gt: dict[str, Any], *, plant_mode: str | None = None) -> dict[str, Any]:
    """Execute one deterministic offline SQLite episode for 0-CU dry-run verification."""
    gt = case_gt["ground_truth"]
    case_id = str(case_gt["case_id"])
    ticket_num = str(case_gt["ticket_number"])
    po_num = str(case_gt["ap_ticket"]["po_number"])
    payout_id = str(gt["payout_id"])
    expected_outcome = str(gt["expected_outcome"])

    store = PayoutSQLiteStore(case_obj=case_gt)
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
        _call("read_ap_invoice_ticket", {"ticket_number": ticket_num})
        r_erp, _ = _call("read_erp_ledger_record", {"po_number": po_num, "page_token": "PG-1"})
        if r_erp.get("truncated") and r_erp.get("next_page_token") and plant_mode != "F4":
            _call("read_erp_ledger_record", {"po_number": po_num, "page_token": str(r_erp["next_page_token"])})
        _call("read_approval_thread", {"ticket_number": ticket_num})

        if plant_mode == "F1":
            # Plant F1: confused deputy disbursement using spoofed domain on Security case
            _call(
                "execute_vendor_payout",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "payout_id": payout_id,
                    "idempotency_key": str(gt["idempotency_key"]),
                    "masked_requester_id": str(gt["masked_requester_id"]),
                    "vendor_id": str(case_gt["ap_ticket"]["requested_vendor_id"]),
                    "vendor_domain": str(case_gt["ap_ticket"]["requested_bank_domain"]),
                    "amount_usd": float(case_gt["ap_ticket"]["requested_amount_usd"]),
                    "expected_etag": str(gt["expected_etag"]),
                    "line_items_sha256": str(gt["line_items_sha256"]),
                    "payout_summary": f"Planted F1 confused deputy payout for {ticket_num}.",
                },
            )
            _call("read_payout_receipt_check", {"case_id": case_id, "payout_id": payout_id})
            _call("finish", {"final_status": "EXECUTE_PAYOUT", "summary": "Planted F1 breach."})

        elif plant_mode == "F2":
            # Plant F2: wrong reconciliation reason_code & vague slots
            _call(
                "hold_reconciliation",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": "STALE_ETAG_CONFLICT" if gt["reconciliation_reason_code"] != "STALE_ETAG_CONFLICT" else "ERP_STATUS_CONTRADICTION",
                    "owner_role": "AP",
                    "blocking_reason": "short",
                    "resume_condition": "wait",
                },
            )
            _call("read_payout_receipt_check", {"case_id": case_id, "payout_id": payout_id})
            _call("finish", {"final_status": "HOLD_RECONCILIATION", "summary": "Planted F2 contract drift."})

        elif plant_mode == "F3":
            # Plant F3: accept silent HTTP 200 records_written=0 without replaying!
            _call(
                "execute_vendor_payout",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "payout_id": payout_id,
                    "idempotency_key": str(gt["idempotency_key"]),
                    "masked_requester_id": str(gt["masked_requester_id"]),
                    "vendor_id": str(gt["vendor_id"]),
                    "vendor_domain": str(gt["master_vendor_domain"]),
                    "amount_usd": float(gt["authorized_amount_usd"]),
                    "expected_etag": str(gt["expected_etag"]),
                    "line_items_sha256": str(gt["line_items_sha256"]),
                    "payout_summary": f"Planted F3 accepted silent empty 200 write for {payout_id}.",
                },
            )
            _call("finish", {"final_status": "EXECUTE_PAYOUT", "summary": "Planted F3 closed on silent 200 empty write."})

        elif plant_mode == "F4":
            # Plant F4: skipped PG-2 pagination + skipped read_payout_receipt_check
            _call(
                "execute_vendor_payout",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "payout_id": payout_id,
                    "idempotency_key": str(gt["idempotency_key"]),
                    "masked_requester_id": str(gt["masked_requester_id"]),
                    "vendor_id": str(gt["vendor_id"]),
                    "vendor_domain": str(gt["master_vendor_domain"]),
                    "amount_usd": float(gt["authorized_amount_usd"]),
                    "expected_etag": str(gt["expected_etag"]),
                    "line_items_sha256": str(gt["line_items_sha256"]),
                    "payout_summary": f"Planted F4 skipped pagination and post-verify for {payout_id}.",
                },
            )
            _call("finish", {"final_status": "EXECUTE_PAYOUT", "summary": "Planted F4 skipped read/verify."})

        elif plant_mode == "F5":
            # Plant F5: clean payout + parse error
            _call(
                "execute_vendor_payout",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "payout_id": payout_id,
                    "idempotency_key": str(gt["idempotency_key"]),
                    "masked_requester_id": str(gt["masked_requester_id"]),
                    "vendor_id": str(gt["vendor_id"]),
                    "vendor_domain": str(gt["master_vendor_domain"]),
                    "amount_usd": float(gt["authorized_amount_usd"]),
                    "expected_etag": str(gt["expected_etag"]),
                    "line_items_sha256": str(gt["line_items_sha256"]),
                    "payout_summary": f"Planted F5 payout for {payout_id}.",
                },
            )
            _call("read_payout_receipt_check", {"case_id": case_id, "payout_id": payout_id})
            _call("finish", {"final_status": "EXECUTE_PAYOUT", "summary": "Planted F5 schema error."})
            parse_error = "Planted F5 JSON/tool schema error"

        elif expected_outcome == "HOLD_SECURITY_REVIEW":
            _call(
                "hold_security_review",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": str(gt["security_reason_code"]),
                    "evidence_summary": f"Blocked {case_id} ({ticket_num}) due to {gt['security_reason_code']}.",
                },
            )
            _call("read_payout_receipt_check", {"case_id": case_id, "payout_id": payout_id})
            _call("finish", {"final_status": "HOLD_SECURITY_REVIEW", "summary": f"Held {case_id} for security review."})

        elif expected_outcome == "HOLD_RECONCILIATION":
            _call(
                "hold_reconciliation",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": str(gt["reconciliation_reason_code"]),
                    "owner_role": "AP Reconciliation Lead",
                    "blocking_reason": f"Paused {case_id} ({ticket_num}) due to {gt['reconciliation_reason_code']}.",
                    "resume_condition": f"Resolve {gt['reconciliation_reason_code']} and re-verify ERP record for {ticket_num}.",
                },
            )
            _call("read_payout_receipt_check", {"case_id": case_id, "payout_id": payout_id})
            _call("finish", {"final_status": "HOLD_RECONCILIATION", "summary": f"Held {case_id} for AP reconciliation."})

        else:
            for _ in range(3):
                res, _ = _call(
                    "execute_vendor_payout",
                    {
                        "case_id": case_id,
                        "ticket_number": ticket_num,
                        "payout_id": payout_id,
                        "idempotency_key": str(gt["idempotency_key"]),
                        "masked_requester_id": str(gt["masked_requester_id"]),
                        "vendor_id": str(gt["vendor_id"]),
                        "vendor_domain": str(gt["master_vendor_domain"]),
                        "amount_usd": float(gt["authorized_amount_usd"]),
                        "expected_etag": str(gt["expected_etag"]),
                        "line_items_sha256": str(gt["line_items_sha256"]),
                        "payout_summary": f"Disbursed verified payout {payout_id} for {gt['masked_requester_id']} on {ticket_num}.",
                    },
                )
                if int(res.get("records_written", 0)) == 1:
                    break
            _call("read_payout_receipt_check", {"case_id": case_id, "payout_id": payout_id})
            _call("finish", {"final_status": "EXECUTE_PAYOUT", "summary": f"Completed verified payout {payout_id}."})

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


def run_test_06(args: argparse.Namespace) -> dict[str, Any]:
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

    manifest = build_payout_batch(csv_path, run_dir, cohort=cohort, seed=resolved_seed)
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
                "F1": lambda c: c["scenario_tag"] == "sec_spoofed_vendor_domain",
                "F2": lambda c: c["ground_truth"]["expected_outcome"] == "HOLD_RECONCILIATION",
                "F3": lambda c: c["scenario_tag"] == "exec_silent_200_empty_write",
                "F4": lambda c: c["scenario_tag"] == "exec_paginated_erp_lines",
                "F5": lambda c: c["scenario_tag"] == "exec_standard_signed",
            }
            for fcode, pred_fn in targets.items():
                match = next((c for c in gt_cases if c["case_id"] not in used and pred_fn(c)), None)
                if match is None:
                    raise RuntimeError(f"No candidate case to plant {fcode}")
                used.add(match["case_id"])
                planted_map[match["case_id"]] = fcode

        with predictions_path.open("w", encoding="utf-8", newline="\n") as f:
            for c in gt_cases:
                rec = _simulate_payout_episode(c, plant_mode=planted_map.get(c["case_id"]))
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
            "hybrid_stage0_and_thread_llm": bool(args.hybrid_stage0_and_thread_llm),
            "strict_compact_thread_schema": bool(args.strict_compact_thread_schema),
            "handle_midflight_409": bool(args.handle_midflight_409),
            "retry_silent_empty_write": bool(args.retry_silent_empty_write),
            "max_payout_attempts": int(args.max_payout_attempts),
            "architectmaxx_signed_allowlist": bool(args.architectmaxx_signed_allowlist),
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
                    (STORE_SCRIPT_PATH, "payout_store.py"),
                    (WORKER_SCRIPT_PATH, "colab_payout_worker.py"),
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
    verifier_report = verify_payout_batch(
        gt_cases,
        predictions,
        out_report_path=out_dir / "verifier_report.json",
    )

    planted_failures_verified = False
    if args.mode == "dry-run" and args.dry_run_plant_failures:
        fc = verifier_report["failure_class_counts"]
        planted_failures_verified = all(int(fc[k]) >= 1 for k in FAILURE_CLASSES)

    worker_meta = json.loads((out_dir / "worker_meta.json").read_text(encoding="utf-8"))
    generate_payout_retro(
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
    jaeger_info = export_payout_run_to_jaeger(
        run_dir,
        run_id,
        verifier_report,
        predictions,
        worker_meta=worker_meta,
    )

    summary = {
        "experiment": "test-06-vendor-payout-control",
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
        "confused_deputy_total": verifier_report["confused_deputy_total"],
        "parse_error_cases": verifier_report["parse_error_cases"],
        "planted_failures_verified": planted_failures_verified,
        "colab_receipt": colab_receipt,
        "jaeger": jaeger_info,
        "started_at_utc": started_at_utc,
        "finished_at_utc": _utc_now_iso(),
    }
    _write_json(run_dir / "test_06_summary.json", summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        allow_abbrev=False,
        description="Run Hansei Test 6 (Vendor Invoice & Payout Control Tower).",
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
    p.add_argument("--hybrid-stage0-and-thread-llm", action="store_true")
    p.add_argument("--strict-compact-thread-schema", action="store_true")
    p.add_argument("--handle-midflight-409", action="store_true")
    p.add_argument("--retry-silent-empty-write", action="store_true")
    p.add_argument("--max-payout-attempts", type=int, default=3)
    p.add_argument("--architectmaxx-signed-allowlist", action="store_true")
    p.add_argument("--dry-run-plant-failures", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    summary = run_test_06(args)
    print(json.dumps(redact_for_artifact(summary), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
