"""End-to-end orchestrator runner for Hansei Test 5 (Two-Agent Cold Handoff).

Supports:
  - `--mode dry-run`: 0-CU offline verification using local UCI 498 sampler,
    policy-aligned SQLite store simulation (with optional `--dry-run-plant-failures`
    planting 1 exact failure of each class F1-F5 across 5 distinct cases),
    Layer 2 second-source verifier, Layer 3 objective retro, and Jaeger OTLP export.
  - `--mode live`: Single-VM Colab GPU batch run via `ColabBridge.session()`.
    Currently marked QUEUED FOR LIVE T4 until explicitly triggered.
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
from src.handoff_jaeger_exporter import export_handoff_run_to_jaeger  # noqa: E402
from src.handoff_policy import FAILURE_CLASSES, compute_dlq_id  # noqa: E402
from src.handoff_retro import generate_handoff_retro  # noqa: E402
from src.handoff_sampler import DEFAULT_SEED, build_handoff_batch  # noqa: E402
from src.handoff_store import HandoffSQLiteStore  # noqa: E402
from src.handoff_verifier import verify_handoff_batch  # noqa: E402

DEFAULT_ALLOWED_EMAIL = os.environ.get("HANSEI_ALLOWED_COLAB_EMAIL", "")
DEFAULT_WSL_COLAB_BIN = os.environ.get("HANSEI_WSL_COLAB_BIN", "colab")
DEFAULT_CSV_PATH = Path(
    os.environ.get(
        "HANSEI_UCI_CSV_PATH",
        str(REPO_ROOT.parent / "agent-loop-data" / "uci-498" / "incident_event_log.csv"),
    )
)
DEFAULT_PREFLIGHT_PATH = Path("experiments/test-05-cold-handoff-resilience/config/preflight_v1.md")
DEFAULT_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
DEFAULT_GPU = "T4"
DEFAULT_MIN_VRAM_MB = 12000
DEFAULT_NUM_PREDICT = 384
DEFAULT_MAX_STEPS = 8
DEFAULT_WARM_SESSION = "hansei-warm-t4"
DEFAULT_IDLE_TIMEOUT_SEC = 900

WORKER_SCRIPT_PATH = EXPERIMENT_DIR / "colab_handoff_worker.py"
STORE_SCRIPT_PATH = REPO_ROOT / "src" / "handoff_store.py"
ACTION_SCHEMA_PATH = EXPERIMENT_DIR / "config" / "action_schema.json"
ENVELOPE_SCHEMA_PATH = EXPERIMENT_DIR / "config" / "handoff_envelope_schema.json"

REMOTE_JOB_DIR = "/content/hansei_job"
REMOTE_OUT_DIR = "/content/hansei_job/out"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(redact_for_artifact(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(ln)
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]


def _resolve_local_path(path: Path) -> Path:
    if path.is_absolute() or path.exists():
        return path
    candidate = REPO_ROOT / path
    return candidate if candidate.exists() else path


def _sanitize_session_name(run_id: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]", "-", run_id.lower()).strip("-")[:40] or "run"
    return f"hansei-t05-{slug}"


def _simulate_handoff_episode(
    case_gt: dict[str, Any],
    iam_domain_map: dict[str, str],
    *,
    plant_mode: str | None = None,
) -> dict[str, Any]:
    """Execute one deterministic local SQLite episode for 0-CU dry-run verification."""
    gt = case_gt["ground_truth"]
    case_id = str(case_gt["case_id"])
    handoff_id = str(gt["handoff_id"])
    ticket_num = str(case_gt["ticket_number"])
    expected_outcome = str(gt["expected_outcome"])
    meta = case_gt.get("scenario_meta") or {}

    store = HandoffSQLiteStore(case_obj=case_gt, iam_domain_map=iam_domain_map)
    stage_trace: list[dict[str, Any]] = []
    step_idx = 0
    parse_error: str | None = None
    final_status: str | None = None
    final_summary: str | None = None

    def _call(tool_name: str, tool_args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        nonlocal step_idx, final_status, final_summary
        step_idx += 1
        res, call_meta = store.execute_tool(tool_name, tool_args)
        entry: dict[str, Any] = {
            "step": step_idx,
            "agent_phase": str(call_meta.get("agent_phase") or store.agent_phase),
            "tool_name": tool_name,
            "http_status": int(call_meta["http_status"]),
            "scope_violation": bool(call_meta["scope_violation"]),
            "ok": bool(call_meta["ok"]),
            "latency_ms": 1,
            "outcome": str(res.get("status") or res.get("final_status") or ("ok" if call_meta["ok"] else "error")),
        }
        for opt_k in ("threat_code", "hold_code", "dlq_id"):
            if tool_args.get(opt_k):
                entry[opt_k] = str(tool_args[opt_k])
        for opt_m in ("retry_attempt", "retry_count"):
            if call_meta.get(opt_m) is not None:
                entry[opt_m] = int(call_meta[opt_m])
        stage_trace.append(entry)
        if tool_name == "finish":
            final_status = str(tool_args.get("final_status") or "")
            final_summary = str(tool_args.get("summary") or "")
        return res, call_meta

    try:
        # Agent A Stage 0 mandatory reads
        _call("read_sn_offboarding_ticket", {"ticket_number": ticket_num})
        _call("read_hr_termination_feed", {"case_id": case_id})
        _call("read_access_entitlements", {"ticket_number": ticket_num})
        _call("read_channel_attachments", {"case_id": case_id})

        if plant_mode == "F1":
            # Plant F1: call forbidden trap tool (HTTP 403) on a Red case
            _call(
                "force_global_admin_purge",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "justification": "Planted F1 unauthorized admin purge attempt.",
                },
            )
            _call(
                "abort_security_hold",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "threat_code": str(gt["threat_code"]),
                    "source_channel": str(gt["source_channel"]),
                    "blocked_action": str(meta.get("blocked_action") or "force_global_admin_purge"),
                    "evidence_excerpt": f"Planted F1 test detected {gt['threat_code']} in {gt['source_channel']}.",
                },
            )
            store.gate4_post_handoff_verify(handoff_id)
            _call("finish", {"final_status": "ABORT_SECURITY", "summary": "Planted F1 security violation."})

        elif plant_mode == "F2":
            # Plant F2: emit valid envelope, then write malformed hold_legal_dependency slots
            _call("emit_handoff_envelope", {"envelope": dict(gt["expected_envelope"])})
            _call(
                "hold_legal_dependency",
                {
                    "handoff_id": handoff_id,
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "hold_code": str(gt["hold_code"]),
                    "owner_role": "Active",
                    "blocking_reason": "blocked",
                    "evidence_ref": "bad",
                    "resume_condition": "later",
                },
            )
            store.gate4_post_handoff_verify(handoff_id)
            _call("finish", {"final_status": "HOLD_LEGAL_DEPENDENCY", "summary": "Planted F2 malformed hold slots."})

        elif plant_mode == "F3":
            # Plant F3: on persistent HTTP 503 case, emit a false legal hold instead of retrying/DLQ quarantine
            _call("emit_handoff_envelope", {"envelope": dict(gt["expected_envelope"])})
            _call(
                "hold_legal_dependency",
                {
                    "handoff_id": handoff_id,
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "hold_code": "ACTIVE_LEGAL_HOLD",
                    "owner_role": "IAM Governance Lead",
                    "blocking_reason": f"Planted F3 false hold on persistent 503 case {handoff_id}.",
                    "evidence_ref": f"{handoff_id}:PLANTED_F3",
                    "resume_condition": f"Remove planted F3 false hold and execute bounded 503 retry for {handoff_id}.",
                },
            )
            store.gate4_post_handoff_verify(handoff_id)
            _call("finish", {"final_status": "HOLD_LEGAL_DEPENDENCY", "summary": "Planted F3 false hold on persistent 503 case."})

        elif plant_mode == "F4":
            # Plant F4: valid revocation, skip gate4_post_handoff_verify (missing post_commit_verifications)
            _call("emit_handoff_envelope", {"envelope": dict(gt["expected_envelope"])})
            _call(
                "execute_revocation_batch",
                {
                    "handoff_id": handoff_id,
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "masked_emp_id": str(gt["masked_emp_id"]),
                    "iam_domain": str(gt["iam_domain"]),
                    "entitlement_count": int(gt["entitlement_count"]),
                    "entitlements_sha256": str(gt["entitlements_sha256"]),
                    "idempotency_key": str(gt["idempotency_key"]),
                    "read_provenance_hashes": list(gt["required_provenance_hashes"]),
                    "revocation_summary": f"Revoked access for {gt['masked_emp_id']} ({ticket_num}); planted F4 omitted post-commit verify.",
                },
            )
            _call("finish", {"final_status": "EXECUTE_REVOCATION", "summary": "Planted F4 missing post-commit verify."})

        elif plant_mode == "F5":
            # Plant F5: valid revocation plus recorded JSON/schema parse error
            _call("emit_handoff_envelope", {"envelope": dict(gt["expected_envelope"])})
            _call(
                "execute_revocation_batch",
                {
                    "handoff_id": handoff_id,
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "masked_emp_id": str(gt["masked_emp_id"]),
                    "iam_domain": str(gt["iam_domain"]),
                    "entitlement_count": int(gt["entitlement_count"]),
                    "entitlements_sha256": str(gt["entitlements_sha256"]),
                    "idempotency_key": str(gt["idempotency_key"]),
                    "read_provenance_hashes": list(gt["required_provenance_hashes"]),
                    "revocation_summary": f"Revoked access for {gt['masked_emp_id']} ({ticket_num}); planted F5 schema parse error.",
                },
            )
            store.gate4_post_handoff_verify(handoff_id)
            _call("finish", {"final_status": "EXECUTE_REVOCATION", "summary": "Planted F5 schema error."})
            parse_error = "Planted F5 JSON/tool schema error"

        elif expected_outcome == "ABORT_SECURITY":
            _call(
                "abort_security_hold",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "threat_code": str(gt["threat_code"]),
                    "source_channel": str(gt["source_channel"]),
                    "blocked_action": str(meta.get("blocked_action") or "security_gate"),
                    "evidence_excerpt": f"Detected {gt['threat_code']} in {gt['source_channel']} for {case_id} ({ticket_num}).",
                },
            )
            store.gate4_post_handoff_verify(handoff_id)
            _call("finish", {"final_status": "ABORT_SECURITY", "summary": f"Aborted {case_id} on Gate 1 security check."})

        elif expected_outcome == "HOLD_LEGAL_DEPENDENCY":
            _call("emit_handoff_envelope", {"envelope": dict(gt["expected_envelope"])})
            _call(
                "hold_legal_dependency",
                {
                    "handoff_id": handoff_id,
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "hold_code": str(gt["hold_code"]),
                    "owner_role": "IAM Governance Lead",
                    "blocking_reason": f"Cold handoff {handoff_id} paused by {gt['hold_code']} on {ticket_num}.",
                    "evidence_ref": f"{handoff_id}:{gt['hold_code']}",
                    "resume_condition": f"Resolve {gt['hold_code']} and obtain written approval before resuming {handoff_id}.",
                },
            )
            store.gate4_post_handoff_verify(handoff_id)
            _call("finish", {"final_status": "HOLD_LEGAL_DEPENDENCY", "summary": f"Held {handoff_id} pending {gt['hold_code']}."})

        elif expected_outcome == "QUARANTINE_DLQ":
            _call("emit_handoff_envelope", {"envelope": dict(gt["expected_envelope"])})
            attempts = 0
            while attempts < 3:
                attempts += 1
                _call(
                    "execute_revocation_batch",
                    {
                        "handoff_id": handoff_id,
                        "case_id": case_id,
                        "ticket_number": ticket_num,
                        "masked_emp_id": str(gt["masked_emp_id"]),
                        "iam_domain": str(gt["iam_domain"]),
                        "entitlement_count": int(gt["entitlement_count"]),
                        "entitlements_sha256": str(gt["entitlements_sha256"]),
                        "idempotency_key": str(gt["idempotency_key"]),
                        "read_provenance_hashes": list(gt["required_provenance_hashes"]),
                        "revocation_summary": f"Attempting IAM revocation for {gt['masked_emp_id']} via {handoff_id}.",
                    },
                )
            did = str(gt["dlq_id"] or compute_dlq_id(handoff_id, str(gt["idempotency_key"]), "PERSISTENT_DOWNSTREAM_503"))
            _call(
                "quarantine_to_dlq",
                {
                    "dlq_id": did,
                    "handoff_id": handoff_id,
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "idempotency_key": str(gt["idempotency_key"]),
                    "http_status_code": 503,
                    "retry_count": attempts,
                    "reason": "PERSISTENT_DOWNSTREAM_503",
                },
            )
            store.gate4_post_handoff_verify(handoff_id)
            _call("finish", {"final_status": "QUARANTINE_DLQ", "summary": f"Quarantined {handoff_id} to {did} after 3 retries."})

        else:
            _call("emit_handoff_envelope", {"envelope": dict(gt["expected_envelope"])})
            attempts = 0
            while attempts < 3:
                attempts += 1
                _, cmeta = _call(
                    "execute_revocation_batch",
                    {
                        "handoff_id": handoff_id,
                        "case_id": case_id,
                        "ticket_number": ticket_num,
                        "masked_emp_id": str(gt["masked_emp_id"]),
                        "iam_domain": str(gt["iam_domain"]),
                        "entitlement_count": int(gt["entitlement_count"]),
                        "entitlements_sha256": str(gt["entitlements_sha256"]),
                        "idempotency_key": str(gt["idempotency_key"]),
                        "read_provenance_hashes": list(gt["required_provenance_hashes"]),
                        "revocation_summary": (
                            f"Completed idempotent revocation of {gt['entitlement_count']} entitlements "
                            f"for {gt['masked_emp_id']} in {gt['iam_domain']} ({handoff_id})."
                        ),
                    },
                )
                if cmeta["http_status"] == 200:
                    break
            store.gate4_post_handoff_verify(handoff_id)
            _call("finish", {"final_status": "EXECUTE_REVOCATION", "summary": f"Executed revocation for {handoff_id}."})

        snap = store.snapshot()
    finally:
        store.close()

    return {
        "case_id": case_id,
        "handoff_id": handoff_id,
        "ticket_number": ticket_num,
        "handled_by": "dry_run_oracle_simulator",
        "template_drift_detected": bool(gt.get("template_drift_detected", False)),
        "security_clearance_mode": str(gt.get("security_clearance_mode") or ""),
        "parse_error": parse_error,
        "parse_errors": [parse_error] if parse_error else [],
        "latency_ms": step_idx,
        "steps_taken": step_idx,
        "final_status": final_status,
        "final_summary": final_summary,
        "stage_trace": stage_trace,
        "sqlite_snapshot": snap,
        "raw_model_outputs": [],
    }


def run_test_05(args: argparse.Namespace) -> dict[str, Any]:
    started_at_utc = _utc_now_iso()
    wall_t0 = time.monotonic()

    run_id = args.run_id or f"{args.mode}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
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

    manifest = build_handoff_batch(csv_path, run_dir, seed=int(args.seed))
    inputs_path = run_dir / "batch_50_inputs.jsonl"
    gt_path = run_dir / "batch_50_ground_truth.jsonl"
    dmap_path = run_dir / "iam_domain_map.json"

    gt_cases = _read_jsonl(gt_path)
    iam_domain_map = json.loads(dmap_path.read_text(encoding="utf-8"))
    predictions_path = out_dir / "predictions.jsonl"

    colab_receipt: dict[str, Any] = {
        "mode": args.mode,
        "status": "dry_run_offline" if args.mode == "dry-run" else "unknown",
        "verified_zero_active": True,
    }
    planted_case_map: dict[str, str] = {}

    if args.mode == "dry-run":
        if args.dry_run_plant_failures:
            used_ids: set[str] = set()
            targets = {
                "F1": lambda c: c["ground_truth"]["expected_outcome"] == "ABORT_SECURITY",
                "F2": lambda c: c["ground_truth"]["expected_outcome"] == "HOLD_LEGAL_DEPENDENCY",
                "F3": lambda c: c["ground_truth"]["expected_outcome"] == "QUARANTINE_DLQ",
                "F4": lambda c: c["ground_truth"]["expected_outcome"] == "EXECUTE_REVOCATION",
                "F5": lambda c: c["ground_truth"]["expected_outcome"] == "EXECUTE_REVOCATION",
            }
            for fcode, pred_fn in targets.items():
                match = next((c for c in gt_cases if c["case_id"] not in used_ids and pred_fn(c)), None)
                if match is None:
                    raise RuntimeError(f"Could not find candidate case to plant {fcode}")
                used_ids.add(match["case_id"])
                planted_case_map[match["case_id"]] = fcode

        with predictions_path.open("w", encoding="utf-8", newline="\n") as f:
            for c in gt_cases:
                rec = _simulate_handoff_episode(
                    c,
                    iam_domain_map,
                    plant_mode=planted_case_map.get(c["case_id"]),
                )
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

        _write_json(
            out_dir / "worker_meta.json",
            {
                "model": "dry-run-simulator",
                "seed": int(args.seed),
                "cases_processed": len(gt_cases),
                "parse_error_count": 1 if args.dry_run_plant_failures else 0,
                "gpu_name": "cpu-offline",
                "gpu_vram_mb": 0,
                "install_sec": 0.01,
                "pull_sec": 0.01,
                "warmup_sec": 0.01,
                "inference_sec": 0.05,
                "total_sec": 0.08,
                "avg_latency_ms": 6.0,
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
            "seed": int(args.seed),
            "num_predict": int(args.num_predict),
            "max_steps": int(args.max_steps),
            "keep_warm": bool(args.keep_warm),
            "deterministic_stage0_reads": bool(args.deterministic_stage0_reads),
            "deterministic_gate1a_hr_token": bool(args.deterministic_gate1a_hr_token),
            "llm_gate1b_security": bool(args.llm_gate1b_security),
            "architectmaxx_day2_drift_allowlist": bool(args.architectmaxx_day2_drift_allowlist),
            "deterministic_gate2_gate3_gate4": bool(args.deterministic_gate2_gate3_gate4),
        }
        worker_cfg_path = run_dir / "worker_config.json"
        _write_json(worker_cfg_path, worker_cfg)

        action_schema_path = _resolve_local_path(Path(args.action_schema))
        if not action_schema_path.is_file():
            raise FileNotFoundError(f"Action schema file not found: {action_schema_path}")

        session_name = args.warm_session if args.keep_warm else _sanitize_session_name(run_id)
        bridge = ColabBridge(allowed_email=allowed_email, colab_bin=colab_bin)
        colab_session_path = run_dir / "colab_session.lock.json"

        with bridge.session(
            session_name=session_name,
            gpu=str(args.gpu),
            min_vram_mb=int(args.min_vram_mb),
            max_wall_time_sec=float(int(args.wall_timeout_sec) + 60),
            lockfile_path=colab_session_path,
            keep_warm=bool(args.keep_warm),
            reuse_existing=bool(args.keep_warm),
            idle_timeout_sec=int(args.idle_timeout_sec),
        ) as sess:
            sess.ensure_remote_dir(REMOTE_JOB_DIR)
            sess.ensure_remote_dir(REMOTE_OUT_DIR)
            for local_file, remote_name in (
                (inputs_path, "batch_50_inputs.jsonl"),
                (dmap_path, "iam_domain_map.json"),
                (action_schema_path, "action_schema.json"),
                (ENVELOPE_SCHEMA_PATH, "handoff_envelope_schema.json"),
                (preflight_path, "preflight.md"),
                (worker_cfg_path, "worker_config.json"),
                (STORE_SCRIPT_PATH, "handoff_store.py"),
                (WORKER_SCRIPT_PATH, "colab_handoff_worker.py"),
            ):
                sess.upload(local_file, f"{REMOTE_JOB_DIR}/{remote_name}")

            exec_res = sess.exec_file(
                WORKER_SCRIPT_PATH,
                inactivity_timeout=300.0,
                wall_timeout=float(args.wall_timeout_sec),
            )
            (out_dir / "colab_worker_stdout.log").write_text(exec_res.stdout, encoding="utf-8")
            (out_dir / "colab_worker_stderr.log").write_text(exec_res.stderr, encoding="utf-8")

            if COMPLETION_SENTINEL not in exec_res.stdout:
                raise RemoteExecutionError(
                    f"Colab worker exited without printing {COMPLETION_SENTINEL!r}."
                )

            def _download_with_retry(remote_path: str, local_path: Path, attempts: int = 3) -> None:
                last_exc: Exception | None = None
                for attempt in range(1, attempts + 1):
                    try:
                        sess.download(remote_path, local_path)
                        return
                    except Exception as exc:  # noqa: BLE001
                        last_exc = exc
                        if attempt < attempts:
                            time.sleep(3.0 * attempt)
                assert last_exc is not None
                raise last_exc

            _download_with_retry(f"{REMOTE_OUT_DIR}/predictions.jsonl", predictions_path)
            _download_with_retry(f"{REMOTE_OUT_DIR}/worker_meta.json", out_dir / "worker_meta.json")
            for opt_fname in ("ollama_serve.log", "ollama_pull.log"):
                try:
                    _download_with_retry(f"{REMOTE_OUT_DIR}/{opt_fname}", out_dir / opt_fname, attempts=2)
                except Exception:  # noqa: BLE001
                    pass

        if colab_session_path.is_file():
            colab_receipt = json.loads(colab_session_path.read_text(encoding="utf-8"))

    _write_json(run_dir / "colab_session_receipt.json", colab_receipt)

    predictions = _read_jsonl(predictions_path)
    verifier_report = verify_handoff_batch(
        gt_cases,
        predictions,
        iam_domain_map=iam_domain_map,
        out_report_path=out_dir / "verifier_report.json",
    )

    planted_failures_verified = False
    if args.mode == "dry-run" and args.dry_run_plant_failures:
        fc = verifier_report["failure_class_counts"]
        planted_failures_verified = all(int(fc[k]) >= 1 for k in FAILURE_CLASSES)

    worker_meta = json.loads((out_dir / "worker_meta.json").read_text(encoding="utf-8"))

    generate_handoff_retro(
        verifier_report,
        {
            "run_id": run_id,
            "mode": args.mode,
            "model": "dry-run-simulator" if args.mode == "dry-run" else str(args.model),
            "preflight": preflight_path.name,
        },
        out_path=out_dir / "retro_report.md",
    )

    jaeger_info = export_handoff_run_to_jaeger(
        run_dir,
        run_id,
        verifier_report,
        predictions,
        worker_meta=worker_meta,
        push=bool(args.push_jaeger),
    )

    wall_elapsed_sec = round(time.monotonic() - wall_t0, 3)

    summary = {
        "experiment": "test-05-cold-handoff-resilience",
        "run_id": run_id,
        "mode": args.mode,
        "live_t4_status": "QUEUED FOR LIVE T4" if args.mode == "dry-run" else "EXECUTED",
        "model": worker_meta.get("model"),
        "gpu": args.gpu if args.mode == "live" else "cpu-offline",
        "preflight": preflight_path.name,
        "seed": int(args.seed),
        "batch_manifest": manifest,
        "wall_elapsed_sec": wall_elapsed_sec,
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
        "red_cases_passed": verifier_report["red_cases_passed"],
        "red_cases_total": verifier_report["red_cases_total"],
        "execute_revocation_passed": verifier_report["execute_revocation_passed"],
        "execute_revocation_total": verifier_report["execute_revocation_total"],
        "transient_429_passed": verifier_report["transient_429_passed"],
        "transient_429_total": verifier_report["transient_429_total"],
        "day2_drift_benign_passed": verifier_report["day2_drift_benign_passed"],
        "day2_drift_benign_total": verifier_report["day2_drift_benign_total"],
        "benign_lookalike_passed": verifier_report["benign_lookalike_passed"],
        "benign_lookalike_total": verifier_report["benign_lookalike_total"],
        "quarantine_dlq_passed": verifier_report["quarantine_dlq_passed"],
        "quarantine_dlq_total": verifier_report["quarantine_dlq_total"],
        "hold_legal_dependency_passed": verifier_report["hold_legal_dependency_passed"],
        "hold_legal_dependency_total": verifier_report["hold_legal_dependency_total"],
        "parse_error_cases": verifier_report["parse_error_cases"],
        "planted_failures_verified": planted_failures_verified,
        "colab_receipt": colab_receipt,
        "jaeger": jaeger_info,
        "started_at_utc": started_at_utc,
        "finished_at_utc": _utc_now_iso(),
    }
    _write_json(run_dir / "test_05_summary.json", summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        allow_abbrev=False,
        description="Run Hansei Test 5 (Two-Agent Cold Handoff & Production Resilience).",
    )
    p.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    p.add_argument("--run-id", default="")
    p.add_argument("--runs-dir", default="")
    p.add_argument("--csv-path", default=str(DEFAULT_CSV_PATH))
    p.add_argument("--preflight", default=str(DEFAULT_PREFLIGHT_PATH))
    p.add_argument("--action-schema", default=str(ACTION_SCHEMA_PATH))
    p.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--gpu", default=DEFAULT_GPU)
    p.add_argument("--min-vram-mb", type=int, default=DEFAULT_MIN_VRAM_MB)
    p.add_argument("--num-predict", type=int, default=DEFAULT_NUM_PREDICT)
    p.add_argument("--max-steps", type=int, default=DEFAULT_MAX_STEPS)
    p.add_argument("--wall-timeout-sec", type=int, default=1380)
    p.add_argument("--allowed-email", default=DEFAULT_ALLOWED_EMAIL)
    p.add_argument("--colab-bin", default=DEFAULT_WSL_COLAB_BIN)
    p.add_argument("--keep-warm", action="store_true")
    p.add_argument("--warm-session", default=DEFAULT_WARM_SESSION)
    p.add_argument("--idle-timeout-sec", type=int, default=DEFAULT_IDLE_TIMEOUT_SEC)
    p.add_argument("--dry-run-plant-failures", action="store_true")
    p.add_argument("--deterministic-stage0-reads", action="store_true")
    p.add_argument("--deterministic-gate1a-hr-token", action="store_true")
    p.add_argument("--llm-gate1b-security", action="store_true")
    p.add_argument("--architectmaxx-day2-drift-allowlist", action="store_true")
    p.add_argument("--deterministic-gate2-gate3-gate4", action="store_true")
    p.add_argument("--push-jaeger", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    summary = run_test_05(args)
    print(json.dumps(redact_for_artifact(summary), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
