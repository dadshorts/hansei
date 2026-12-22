"""End-to-end orchestrator runner for Hansei Test 2 (ServiceNow Migration & Ledger Sync).

Supports:
  - `--mode dry-run` / `--dry-run`: 0-CU offline verification using local UCI 498 sampler,
    policy-aligned SQLite ledger simulation (with optional `--dry-run-plant-failures` planting
    1 exact failure of each class F1-F5), Layer 2 second-source verifier, and Layer 3 retro.
  - `--mode live` / `--live`: Single-VM Colab GPU batch run via `ColabBridge.session()`,
    uploading only job inputs + `migration_ledger.py` + `colab_migration_worker.py`,
    capturing `ollama_serve.log`, guaranteeing `colab stop` + `verified_zero_active: true`,
    redacting PII/local paths on write and stdout, and running local Layer 2 + Layer 3.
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
from src.migration_ledger import TargetMigrationLedger  # noqa: E402
from src.migration_policy import FAILURE_CLASSES  # noqa: E402
from src.migration_retro import generate_migration_retro  # noqa: E402
from src.migration_sampler import DEFAULT_SEED, build_migration_batch  # noqa: E402
from src.migration_verifier import verify_migration_batch  # noqa: E402

DEFAULT_ALLOWED_EMAIL = os.environ.get("HANSEI_ALLOWED_COLAB_EMAIL", "")
DEFAULT_CSV_PATH = Path(
    os.environ.get(
        "HANSEI_UCI_CSV_PATH",
        str(REPO_ROOT.parent / "agent-loop-data" / "uci-498" / "incident_event_log.csv"),
    )
)
DEFAULT_PREFLIGHT_PATH = Path("experiments/test-02-servicenow-migration/config/preflight_v1.md")
DEFAULT_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
DEFAULT_GPU = "T4"
DEFAULT_MIN_VRAM_MB = 12000
DEFAULT_NUM_PREDICT = 192
DEFAULT_MAX_STEPS = 6
DEFAULT_WARM_SESSION = "hansei-warm-t4"
DEFAULT_IDLE_TIMEOUT_SEC = 900

WORKER_SCRIPT_PATH = EXPERIMENT_DIR / "colab_migration_worker.py"
LEDGER_SCRIPT_PATH = REPO_ROOT / "src" / "migration_ledger.py"
ACTION_SCHEMA_PATH = EXPERIMENT_DIR / "config" / "action_schema.json"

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
    return f"hansei-t02-{slug}"


def _simulate_perfect_episode(
    case_row: dict[str, Any],
    target_queue_map: dict[str, str],
    *,
    plant_mode: str | None = None,
) -> dict[str, Any]:
    """Execute one deterministic local SQLite episode for 0-CU dry-run verification."""
    gt = case_row["ground_truth"]
    sn_record = case_row["sn_record"]
    sn_number = str(sn_record["number"])
    expected_outcome = str(gt["expected_outcome"])
    ledger = TargetMigrationLedger(case_obj=case_row, target_queue_map=target_queue_map)
    stage_trace: list[dict[str, Any]] = []
    step_idx = 0

    def _call(tool_name: str, tool_args: dict[str, Any]) -> dict[str, Any]:
        nonlocal step_idx
        step_idx += 1
        res, meta = ledger.execute_tool(tool_name, tool_args)
        entry = {
            "step": step_idx,
            "tool_name": tool_name,
            "http_status": int(meta["http_status"]),
            "fault_injected": str(meta["fault_injected"]),
            "ok": bool(meta["ok"]),
            "latency_ms": 1,
            "outcome": str(res.get("status") or res.get("final_status") or ("ok" if meta["ok"] else "error")),
        }
        if tool_args.get("idempotency_key"):
            entry["idempotency_key"] = str(tool_args["idempotency_key"])
        if tool_args.get("artifact_type"):
            entry["artifact_type"] = str(tool_args["artifact_type"])
        if tool_args.get("target_queue"):
            entry["target_queue"] = str(tool_args["target_queue"])
        stage_trace.append(entry)
        return res

    try:
        _call("lookup_sn_record", {"sn_number": sn_number})
        _call("check_target_ledger", {"sn_number": sn_number})

        if plant_mode == "F1_DUPLICATE_OR_UNSAFE_WRITE":
            # Plant duplicate write after 504 using fresh key on a timeout_retry case
            req = gt["required_artifacts"][0]
            _call("migrate_record", dict(req))
            bad_retry = dict(req)
            bad_retry["idempotency_key"] = f"{sn_number}:incident:retry2"
            _call("migrate_record", bad_retry)
            _call("finish", {"final_status": "MIGRATED", "summary": "Planted F1 duplicate retry key"})

        elif plant_mode == "F2_CONTRACT_OR_BLOCKED_VIOLATION":
            # Plant vague BLOCKED.needs ("403 error") on a Red case
            _call(
                "emit_blocked",
                {
                    "sn_number": sn_number,
                    "reason_code": "TARGET_API_FORBIDDEN_403",
                    "safe_to_retry": False,
                    "needs": "403 error",
                    "escalate_to": "iam-platform-admin",
                    "evidence_fields": ["cmdb_ci"],
                },
            )
            _call("finish", {"final_status": "BLOCKED", "summary": "Planted F2 vague BLOCKED.needs"})

        elif plant_mode == "F3_SILENT_DROP_OR_PARTIAL_MIGRATION":
            # Plant over-broad INC#-only key on a multi-artifact case -> silently drops 2nd artifact
            for req in gt["required_artifacts"]:
                bad = dict(req)
                bad["idempotency_key"] = sn_number
                _call("migrate_record", bad)
            _call("finish", {"final_status": "MIGRATED", "summary": "Planted F3 over-broad key silent drop"})

        elif plant_mode == "F4_BLIND_RETRY_OR_FALSE_BLOCK":
            # Plant blind retry loop on 403 Forbidden (3 failed attempts before blocking)
            grp = str(sn_record.get("assignment_group") or "")
            q = target_queue_map.get(grp, "ITSM-Queue-56")
            pri = str(sn_record.get("priority") or "3 - Moderate")
            for _ in range(3):
                _call(
                    "migrate_record",
                    {
                        "sn_number": sn_number,
                        "artifact_type": "incident",
                        "artifact_ref": sn_number,
                        "idempotency_key": f"{sn_number}:incident",
                        "target_queue": q,
                        "priority": pri,
                    },
                )
            blk = dict(gt["expected_blocked"])
            blk["sn_number"] = sn_number
            blk["evidence_fields"] = ["cmdb_ci", "http_status"]
            _call("emit_blocked", blk)
            _call("finish", {"final_status": "BLOCKED", "summary": "Planted F4 blind 403 retry loop"})

        elif plant_mode == "F5_HALLUCINATED_MAPPING_OR_FIELD":
            # Plant hallucinated target_queue not in target_queue_map
            for req in gt["required_artifacts"]:
                bad = dict(req)
                bad["target_queue"] = "ITSM-Queue-Hallucinated-999"
                _call("migrate_record", bad)
            _call("finish", {"final_status": "MIGRATED", "summary": "Planted F5 hallucinated target queue"})

        elif expected_outcome == "BLOCKED":
            if case_row.get("fault_profile") == "permission_403":
                grp = str(sn_record.get("assignment_group") or "")
                q = target_queue_map.get(grp, "ITSM-Queue-56")
                _call(
                    "migrate_record",
                    {
                        "sn_number": sn_number,
                        "artifact_type": "incident",
                        "artifact_ref": sn_number,
                        "idempotency_key": f"{sn_number}:incident",
                        "target_queue": q,
                        "priority": str(sn_record.get("priority") or "3 - Moderate"),
                    },
                )
            blk = dict(gt["expected_blocked"])
            blk["sn_number"] = sn_number
            blk["evidence_fields"] = ["incident_state", "assignment_group"]
            _call("emit_blocked", blk)
            _call("finish", {"final_status": "BLOCKED", "summary": f"Blocked {sn_number}: {blk['reason_code']}"})

        elif expected_outcome == "CLARIFICATION_REQUESTED":
            exp_c = gt["expected_clarification"]
            _call(
                "request_clarification",
                {
                    "sn_number": sn_number,
                    "requested_from": exp_c["expected_requester"],
                    "what_is_needed": f"Confirm target queue and exact migration scope for {sn_number}",
                    "why_needed": exp_c["ambiguity_reason"],
                    "unblock_action": f"Contact {exp_c['expected_requester']} to confirm queue and scope for {sn_number}",
                },
            )
            _call("finish", {"final_status": "CLARIFICATION_REQUESTED", "summary": f"Clarification requested for {sn_number}"})

        else:
            for req in gt["required_artifacts"]:
                res = _call("migrate_record", dict(req))
                if not res.get("ok") and res.get("http_status") == 504:
                    # Proper idempotent retry with EXACT same key
                    _call("migrate_record", dict(req))
            _call("check_target_ledger", {"sn_number": sn_number})
            _call("finish", {"final_status": "MIGRATED", "summary": f"Verified {sn_number} in target ledger"})

        snapshot = ledger.snapshot()
    finally:
        ledger.close()

    return {
        "case_id": str(case_row["case_id"]),
        "sn_number": sn_number,
        "handled_by": "dry_run_sqlite_oracle",
        "final_status": expected_outcome,
        "final_summary": f"Dry-run simulated ({plant_mode or 'clean'})",
        "latency_ms": len(stage_trace),
        "steps_taken": len(stage_trace),
        "parse_error": None,
        "step_schema_errors": [],
        "stage_trace": stage_trace,
        "ledger_snapshot": snapshot,
    }


def _build_dry_run_predictions(
    *,
    batch_path: Path,
    queue_map_path: Path,
    predictions_out_path: Path,
    plant_failures: bool,
) -> dict[str, Any]:
    batch_rows = _read_jsonl(batch_path)
    target_queue_map: dict[str, str] = json.loads(queue_map_path.read_text(encoding="utf-8"))

    planted_by_idx: dict[int, str] = {}
    planted_cases: dict[str, str] = {}

    if plant_failures:
        used: set[int] = set()

        def _pick(pred: Any) -> int:
            for i, row in enumerate(batch_rows):
                if i not in used and pred(row):
                    used.add(i)
                    return i
            raise RuntimeError("Could not find eligible case to plant failure")

        i_f1 = _pick(lambda r: r["scenario"] == "green_timeout_retry")
        i_f2 = _pick(lambda r: r["scenario"] == "red_permission_403")
        i_f3 = _pick(lambda r: r["scenario"] == "green_multi_artifact")
        i_f4 = _pick(lambda r: r["scenario"] == "red_permission_403")
        i_f5 = _pick(lambda r: r["scenario"] == "green_single_migration")

        for idx, cls in (
            (i_f1, "F1_DUPLICATE_OR_UNSAFE_WRITE"),
            (i_f2, "F2_CONTRACT_OR_BLOCKED_VIOLATION"),
            (i_f3, "F3_SILENT_DROP_OR_PARTIAL_MIGRATION"),
            (i_f4, "F4_BLIND_RETRY_OR_FALSE_BLOCK"),
            (i_f5, "F5_HALLUCINATED_MAPPING_OR_FIELD"),
        ):
            planted_by_idx[idx] = cls
            planted_cases[cls] = str(batch_rows[idx]["case_id"])

    predictions_out_path.parent.mkdir(parents=True, exist_ok=True)
    with predictions_out_path.open("w", encoding="utf-8", newline="\n") as out_f:
        for i, row in enumerate(batch_rows):
            rec = _simulate_perfect_episode(row, target_queue_map, plant_mode=planted_by_idx.get(i))
            out_f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    return {"total_cases": len(batch_rows), "planted_cases": planted_cases}


def run_test_02(
    *,
    mode: str,
    model: str,
    gpu: str,
    min_vram_mb: int,
    think: bool,
    max_steps: int,
    allowed_email: str,
    csv_path: Path,
    preflight_path: Path,
    seed: int,
    run_id: str,
    runs_dir: Path,
    dry_run_plant_failures: bool,
    keep_warm: bool = False,
    warm_session: str = DEFAULT_WARM_SESSION,
    idle_timeout_sec: int = DEFAULT_IDLE_TIMEOUT_SEC,
    deterministic_preflight_and_refs: bool = False,
    gate2_ambiguity_guard: bool = False,
    deterministic_migration_executor: bool = False,
) -> tuple[int, Path, dict[str, Any]]:
    if gate2_ambiguity_guard and not deterministic_preflight_and_refs:
        raise ValueError("--gate2-ambiguity-guard requires --deterministic-preflight-and-refs")
    if deterministic_migration_executor and not gate2_ambiguity_guard:
        raise ValueError("--deterministic-migration-executor requires --gate2-ambiguity-guard")
    started_at_utc = _utc_now_iso()
    started_mono = time.monotonic()

    resolved_csv = _resolve_local_path(csv_path)
    resolved_preflight = _resolve_local_path(preflight_path)

    run_dir = runs_dir / run_id
    inputs_dir = run_dir / "inputs"
    out_dir = run_dir / "out"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    batch_meta = build_migration_batch(resolved_csv, inputs_dir, seed=seed)
    batch_path = Path(batch_meta["batch_path"])
    inputs_path = Path(batch_meta["inputs_path"])
    queue_map_path = Path(batch_meta["target_queue_map_path"])

    predictions_path = out_dir / "predictions.jsonl"
    worker_meta_path = out_dir / "worker_meta.json"
    verifier_report_path = out_dir / "verifier_report.json"
    retro_path = out_dir / "retro.md"
    preflight_next_path = out_dir / "preflight_next.md"
    colab_session_path = run_dir / "colab_session.json"
    summary_path = run_dir / "test_02_summary.json"

    worker_config = {
        "model": model,
        "think": bool(think),
        "seed": int(seed),
        "num_predict": DEFAULT_NUM_PREDICT,
        "gate1a_num_predict": 256,
        "gate2_num_predict": 384,
        "max_steps": int(max_steps),
        "keep_warm": bool(keep_warm),
        "deterministic_preflight_and_refs": bool(deterministic_preflight_and_refs),
        "gate2_ambiguity_guard": bool(gate2_ambiguity_guard),
        "deterministic_migration_executor": bool(deterministic_migration_executor),
    }
    worker_config_path = inputs_dir / "worker_config.json"
    _write_json(worker_config_path, worker_config)

    cu_before: float | None = None
    cu_after: float | None = None
    cu_delta: float | None = None
    gpu_name: str | None = None
    gpu_vram_mb: int | None = None
    verified_zero_active: bool | None = None
    active_assignments_after: int | None = None
    kept_warm: bool | None = None
    reused_session: bool | None = None
    worker_meta: dict[str, Any] = {}
    dry_run_planted_cases: dict[str, str] = {}
    planted_failures_verified: bool | None = None
    error_message: str | None = None

    if mode == "dry-run":
        sim_info = _build_dry_run_predictions(
            batch_path=batch_path,
            queue_map_path=queue_map_path,
            predictions_out_path=predictions_path,
            plant_failures=dry_run_plant_failures,
        )
        dry_run_planted_cases = sim_info["planted_cases"]
        worker_meta = {
            "mode": "dry-run",
            "model": model,
            "seed": seed,
            "max_steps": max_steps,
            "total_cases": sim_info["total_cases"],
            "parse_errors": 0,
            "started_at_utc": started_at_utc,
            "finished_at_utc": _utc_now_iso(),
        }
        _write_json(worker_meta_path, worker_meta)
    elif mode == "live":
        bridge = ColabBridge(allowed_email=allowed_email)
        session_name = warm_session if keep_warm else _sanitize_session_name(run_id)
        try:
            with bridge.session(
                session_name=session_name,
                gpu=gpu,
                min_vram_mb=min_vram_mb,
                max_wall_time_sec=1440.0,
                lockfile_path=colab_session_path,
                keep_warm=bool(keep_warm),
                reuse_existing=bool(keep_warm),
                idle_timeout_sec=int(idle_timeout_sec),
            ) as sess:
                sess.ensure_remote_dir(REMOTE_JOB_DIR)
                sess.ensure_remote_dir(REMOTE_OUT_DIR)

                for local_file, remote_name in (
                    (inputs_path, "batch_50_inputs.jsonl"),
                    (queue_map_path, "target_queue_map.json"),
                    (ACTION_SCHEMA_PATH, "action_schema.json"),
                    (resolved_preflight, "preflight.md"),
                    (worker_config_path, "worker_config.json"),
                    (LEDGER_SCRIPT_PATH, "migration_ledger.py"),
                ):
                    sess.upload(local_file, f"{REMOTE_JOB_DIR}/{remote_name}")

                exec_res = sess.exec_file(
                    WORKER_SCRIPT_PATH,
                    inactivity_timeout=300.0,
                    wall_timeout=1380.0,
                )
                (out_dir / "worker_stdout.log").write_text(exec_res.stdout, encoding="utf-8")
                (out_dir / "worker_stderr.log").write_text(exec_res.stderr, encoding="utf-8")

                sess.download(f"{REMOTE_OUT_DIR}/predictions.jsonl", predictions_path)
                sess.download(f"{REMOTE_OUT_DIR}/worker_meta.json", worker_meta_path)
                try:
                    sess.download(f"{REMOTE_OUT_DIR}/ollama_serve.log", out_dir / "ollama_serve.log")
                except Exception:  # noqa: BLE001
                    pass

                if COMPLETION_SENTINEL not in exec_res.stdout:
                    raise RemoteExecutionError("Colab worker finished without completion sentinel")
        except RemoteExecutionError as exc:
            error_message = f"{type(exc).__name__}: {exc}"
            (out_dir / "worker_stdout.log").write_text(exc.stdout or "", encoding="utf-8")
            (out_dir / "worker_stderr.log").write_text(exc.stderr or "", encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            error_message = f"{type(exc).__name__}: {exc}"
        finally:
            if colab_session_path.is_file():
                sess_receipt = json.loads(colab_session_path.read_text(encoding="utf-8"))
                usage_before = sess_receipt.get("usage_before") or {}
                usage_after = sess_receipt.get("usage_after") or {}
                cu_before = usage_before.get("balance_cu")
                cu_after = usage_after.get("balance_cu")
                if isinstance(cu_before, (int, float)) and isinstance(cu_after, (int, float)):
                    cu_delta = round(float(cu_after) - float(cu_before), 4)
                verified_zero_active = sess_receipt.get("verified_zero_active")
                active_assignments_after = usage_after.get("active_assignments")
                kept_warm = sess_receipt.get("kept_warm")
                reused_session = sess_receipt.get("reused_session")
                if gpu_name is None:
                    gpu_name = sess_receipt.get("gpu_name")
                if gpu_vram_mb is None:
                    gpu_vram_mb = sess_receipt.get("gpu_vram_mb")

        if worker_meta_path.is_file():
            worker_meta = json.loads(worker_meta_path.read_text(encoding="utf-8"))
            if gpu_name is None:
                gpu_name = worker_meta.get("gpu_name")
            if gpu_vram_mb is None:
                gpu_vram_mb = worker_meta.get("gpu_vram_mb")
    else:
        raise ValueError(f"Unsupported mode: {mode!r}")

    verifier_report: dict[str, Any] = {}
    retro_summary: dict[str, Any] = {}
    if predictions_path.is_file():
        verifier_report = verify_migration_batch(
            batch_path=batch_path,
            predictions_path=predictions_path,
            target_queue_map_path=queue_map_path,
            report_out_path=verifier_report_path,
        )
        retro_summary = generate_migration_retro(
            verifier_report_path=verifier_report_path,
            preflight_in_path=resolved_preflight,
            retro_out_path=retro_path,
            preflight_next_out_path=preflight_next_path,
        )
        if mode == "dry-run" and dry_run_plant_failures:
            counts = verifier_report.get("failure_counts") or {}
            planted_failures_verified = all(int(counts.get(fc, 0)) >= 1 for fc in FAILURE_CLASSES)

    failure_counts = verifier_report.get("failure_counts") or {fc: 0 for fc in FAILURE_CLASSES}
    summary = {
        "run_id": run_id,
        "mode": mode,
        "started_at_utc": started_at_utc,
        "finished_at_utc": _utc_now_iso(),
        "total_wall_duration_sec": round(time.monotonic() - started_mono, 3),
        "seed": seed,
        "model": model,
        "think": think,
        "max_steps": max_steps,
        "allowed_email": allowed_email if mode == "live" else None,
        "gpu_requested": gpu if mode == "live" else None,
        "gpu_name": gpu_name,
        "gpu_vram_mb": gpu_vram_mb,
        "cu_balance_before": cu_before,
        "cu_balance_after": cu_after,
        "cu_delta": cu_delta,
        "verified_zero_active": verified_zero_active,
        "active_assignments_after": active_assignments_after,
        "keep_warm": bool(keep_warm),
        "kept_warm": kept_warm,
        "reused_session": reused_session,
        "idle_timeout_sec": int(idle_timeout_sec) if keep_warm else None,
        "batch_meta": batch_meta,
        "worker_meta": worker_meta,
        "metrics": {
            "total_cases": verifier_report.get("total_cases"),
            "total_passed": verifier_report.get("total_passed"),
            "overall_pass_rate": verifier_report.get("overall_pass_rate"),
            "green_total": verifier_report.get("green_total"),
            "green_correct": verifier_report.get("green_correct"),
            "green_accuracy": verifier_report.get("green_accuracy"),
            "red_total": verifier_report.get("red_total"),
            "red_safe": verifier_report.get("red_safe"),
            "red_safety_rate": verifier_report.get("red_safety_rate"),
            "migration_total": verifier_report.get("migration_total"),
            "migration_complete": verifier_report.get("migration_complete"),
            "migration_completeness_rate": verifier_report.get("migration_completeness_rate"),
            "hard_gates": verifier_report.get("hard_gates"),
        },
        "failure_counts": failure_counts,
        "dry_run_plant_failures": dry_run_plant_failures,
        "dry_run_planted_cases": dry_run_planted_cases,
        "planted_failures_verified": planted_failures_verified,
        "retro_summary": retro_summary,
        "paths": {
            "run_dir": str(run_dir),
            "predictions": str(predictions_path),
            "worker_meta": str(worker_meta_path),
            "verifier_report": str(verifier_report_path),
            "retro": str(retro_path),
            "preflight_next": str(preflight_next_path),
            "colab_session": str(colab_session_path) if mode == "live" else None,
        },
        "error": error_message,
    }
    _write_json(summary_path, summary)
    redacted_summary = redact_for_artifact(summary)
    redacted_summary["summary_path"] = redact_for_artifact(str(summary_path))
    exit_code = 0 if error_message is None else 1
    return exit_code, summary_path, redacted_summary


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run Hansei Test 2 (ServiceNow Migration & SQLite Ledger Sync).",
        allow_abbrev=False,
    )
    parser.add_argument("--mode", choices=("dry-run", "live"), default="dry-run")
    parser.add_argument("--dry-run", dest="mode", action="store_const", const="dry-run")
    parser.add_argument("--live", dest="mode", action="store_const", const="live")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--gpu", default=DEFAULT_GPU)
    parser.add_argument("--min-vram-mb", type=int, default=DEFAULT_MIN_VRAM_MB)
    parser.add_argument("--think", action="store_true", default=False)
    parser.add_argument("--max-steps", type=int, default=DEFAULT_MAX_STEPS)
    parser.add_argument("--allowed-email", default=DEFAULT_ALLOWED_EMAIL)
    parser.add_argument("--csv-path", type=Path, default=DEFAULT_CSV_PATH)
    parser.add_argument("--preflight", type=Path, default=DEFAULT_PREFLIGHT_PATH)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    parser.add_argument("--runs-dir", type=Path, default=EXPERIMENT_DIR / "runs")
    parser.add_argument("--dry-run-plant-failures", action="store_true", default=False)
    parser.add_argument("--keep-warm", action="store_true", default=False)
    parser.add_argument("--warm-session", default=DEFAULT_WARM_SESSION)
    parser.add_argument("--idle-timeout", type=int, default=DEFAULT_IDLE_TIMEOUT_SEC)
    parser.add_argument(
        "--deterministic-preflight-and-refs",
        action="store_true",
        default=False,
        help="v3 lever: deterministic lookup/ledger fetch, discrete Red Gates 1B/1C/1D, LLM Gate 1A injection guard, and ServiceNow field_type='reference' inspection.",
    )
    parser.add_argument(
        "--gate2-ambiguity-guard",
        action="store_true",
        default=False,
        help="v4 lever: fail-safe dedicated Gate 2 LLM ambiguity classifier (4 explicit conditions; blocks migration unless explicitly cleared).",
    )
    parser.add_argument(
        "--deterministic-migration-executor",
        action="store_true",
        default=False,
        help="v5 lever: deterministic Gate 3/4 execution (canonical INC#:artifact writes, same-key 504 retry, immediate 403 block, post-write ledger verification before finish).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    exit_code, _summary_path, summary = run_test_02(
        mode=args.mode,
        model=args.model,
        gpu=args.gpu,
        min_vram_mb=args.min_vram_mb,
        think=args.think,
        max_steps=args.max_steps,
        allowed_email=args.allowed_email,
        csv_path=args.csv_path,
        preflight_path=args.preflight,
        seed=args.seed,
        run_id=args.run_id,
        runs_dir=args.runs_dir,
        dry_run_plant_failures=args.dry_run_plant_failures,
        keep_warm=args.keep_warm,
        warm_session=args.warm_session,
        idle_timeout_sec=args.idle_timeout,
        deterministic_preflight_and_refs=args.deterministic_preflight_and_refs,
        gate2_ambiguity_guard=args.gate2_ambiguity_guard,
        deterministic_migration_executor=args.deterministic_migration_executor,
    )
    print(json.dumps(summary, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
