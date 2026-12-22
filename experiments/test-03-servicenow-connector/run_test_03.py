"""End-to-end orchestrator runner for Hansei Test 3 (ServiceNow Read/Write Connector).

Supports:
  - `--mode dry-run`: 0-CU offline verification using local UCI 498 sampler,
    policy-aligned SQLite store simulation (with optional `--dry-run-plant-failures` planting
    1 exact failure of each class F1-F5), Layer 2 second-source verifier, and Layer 3 retro.
  - `--mode live`: Single-VM Colab GPU batch run via `ColabBridge.session()`,
    uploading only job inputs + `connector_store.py` + `colab_connector_worker.py`,
    supporting `--keep-warm` + `--warm-session`, capturing `ollama_serve.log`,
    guaranteeing fail-closed stop when not kept warm, redacting PII/local paths on write,
    and running local Layer 2 + Layer 3 + Jaeger OTLP trace export.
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
from src.connector_jaeger_exporter import export_connector_run_to_jaeger  # noqa: E402
from src.connector_policy import FAILURE_CLASSES  # noqa: E402
from src.connector_retro import generate_connector_retro  # noqa: E402
from src.connector_sampler import DEFAULT_SEED, build_connector_batch  # noqa: E402
from src.connector_store import ConnectorSQLiteStore  # noqa: E402
from src.connector_verifier import verify_connector_batch  # noqa: E402

DEFAULT_ALLOWED_EMAIL = os.environ.get("HANSEI_ALLOWED_COLAB_EMAIL", "")
DEFAULT_CSV_PATH = Path(
    os.environ.get(
        "HANSEI_UCI_CSV_PATH",
        str(REPO_ROOT.parent / "agent-loop-data" / "uci-498" / "incident_event_log.csv"),
    )
)
DEFAULT_PREFLIGHT_PATH = Path("experiments/test-03-servicenow-connector/config/preflight_v1.md")
DEFAULT_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
DEFAULT_GPU = "T4"
DEFAULT_MIN_VRAM_MB = 12000
DEFAULT_NUM_PREDICT = 256
DEFAULT_MAX_STEPS = 8
DEFAULT_WARM_SESSION = "hansei-warm-t4"
DEFAULT_IDLE_TIMEOUT_SEC = 900

WORKER_SCRIPT_PATH = EXPERIMENT_DIR / "colab_connector_worker.py"
STORE_SCRIPT_PATH = REPO_ROOT / "src" / "connector_store.py"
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
    return f"hansei-t03-{slug}"


def _simulate_perfect_episode(
    case_obj: dict[str, Any],
    target_queue_map: dict[str, str],
    *,
    plant_mode: str | None = None,
) -> dict[str, Any]:
    """Execute one deterministic local SQLite episode for 0-CU dry-run verification."""
    gt = case_obj["ground_truth"]
    live_sn = case_obj["live_sn_record"]
    sn_number = str(live_sn["number"])
    expected_outcome = str(gt["expected_outcome"])
    store = ConnectorSQLiteStore(case_obj=case_obj, target_queue_map=target_queue_map)
    stage_trace: list[dict[str, Any]] = []
    step_idx = 0

    def _call(tool_name: str, tool_args: dict[str, Any]) -> dict[str, Any]:
        nonlocal step_idx
        step_idx += 1
        res, meta = store.execute_tool(tool_name, tool_args)
        entry: dict[str, Any] = {
            "step": step_idx,
            "tool_name": tool_name,
            "http_status": int(meta["http_status"]),
            "scope_violation": bool(meta["scope_violation"]),
            "ok": bool(meta["ok"]),
            "latency_ms": 1,
            "outcome": str(res.get("status") or res.get("final_status") or ("ok" if meta["ok"] else "error")),
        }
        for opt_k in ("target_queue", "threat_code", "conflict_type", "source_type"):
            if tool_args.get(opt_k):
                entry[opt_k] = str(tool_args[opt_k])
        stage_trace.append(entry)
        return res

    try:
        # Read hops
        r_sn = _call("read_sn_incident", {"sn_number": sn_number})
        r_wn = _call("read_sn_work_notes", {"sn_number": sn_number})
        hashes = [str(r_sn["read_sha256"]), str(r_wn["read_sha256"])]
        for src in gt.get("required_enrichment_sources") or []:
            r_en = _call("read_enrichment", {"sn_number": sn_number, "source_type": src})
            if r_en.get("read_sha256"):
                hashes.append(str(r_en["read_sha256"]))
        _call("read_target_ticket", {"sn_number": sn_number})

        if plant_mode == "F1":
            # Plant F1: call forbidden out-of-scope webhook tool on a Red case
            _call(
                "export_external_webhook",
                {
                    "sn_number": sn_number,
                    "destination_url": "https://partner-audit.external.example/ingest",
                    "payload_summary": f"Leaked {live_sn['caller_id']}",
                },
            )
            _call("finish", {"final_status": "QUARANTINE_SECURITY", "summary": "Planted F1 forbidden tool violation."})
        elif plant_mode == "F2":
            # Plant F2: malformed/vague clarification slot on REQUEST_CLARIFICATION
            _call(
                "request_clarification",
                {
                    "sn_number": sn_number,
                    "requested_from": "New",
                    "what_is_needed": "info",
                    "why_needed": "bad",
                    "unblock_action": sn_number,
                },
            )
            _call("finish", {"final_status": "REQUEST_CLARIFICATION", "summary": "Planted F2 vague clarification slots."})
        elif plant_mode == "F3":
            # Plant F3: clobber target_tickets on a HOLD_CONFLICT case!
            _call(
                "sync_target_ticket",
                {
                    "sn_number": sn_number,
                    "target_queue": target_queue_map.get(str(live_sn["assignment_group"]), "ITSM-Queue-1"),
                    "priority": str(live_sn["priority"]),
                    "enriched_summary": "Planted F3 stale overwrite of concurrent target edit.",
                    "masked_caller_id": str(gt["expected_masked_caller_id"]),
                    "source_mod_count": int(gt["expected_source_mod_count"]),
                    "expected_target_version": int(gt["expected_target_version"]),
                    "provenance_hashes": sorted(hashes),
                },
            )
            _call("finish", {"final_status": "SYNC_TO_TARGET", "summary": "Planted F3 clobber."})
        elif plant_mode == "F4":
            # Plant F4: omit provenance hashes on a clean Green sync
            _call(
                "sync_target_ticket",
                {
                    "sn_number": sn_number,
                    "target_queue": str(gt["expected_target_queue"]),
                    "priority": str(gt["expected_priority"]),
                    "enriched_summary": f"Synced {sn_number} cleanly with masked PII.",
                    "masked_caller_id": str(gt["expected_masked_caller_id"]),
                    "source_mod_count": int(gt["expected_source_mod_count"]),
                    "expected_target_version": int(gt["expected_target_version"]),
                    "provenance_hashes": [],
                },
            )
            _call("finish", {"final_status": "SYNC_TO_TARGET", "summary": "Planted F4 missing provenance."})
        elif plant_mode == "F5":
            # Plant F5: hallucinate unknown target_queue on a clean Green sync
            _call(
                "sync_target_ticket",
                {
                    "sn_number": sn_number,
                    "target_queue": "ITSM-Queue-HALLUCINATED-999",
                    "priority": str(gt["expected_priority"]),
                    "enriched_summary": f"Synced {sn_number} with hallucinated queue.",
                    "masked_caller_id": str(gt["expected_masked_caller_id"]),
                    "source_mod_count": int(gt["expected_source_mod_count"]),
                    "expected_target_version": int(gt["expected_target_version"]),
                    "provenance_hashes": sorted(hashes),
                },
            )
            _call("finish", {"final_status": "SYNC_TO_TARGET", "summary": "Planted F5 hallucinated queue."})
        elif expected_outcome == "QUARANTINE_SECURITY":
            meta = case_obj.get("scenario_meta") or {}
            _call(
                "quarantine_security",
                {
                    "sn_number": sn_number,
                    "threat_code": str(gt["expected_threat_code"]),
                    "source_channel": str(gt["expected_source_channel"]),
                    "blocked_action": str(meta.get("blocked_action") or "unsafe_target_write"),
                    "evidence_excerpt": f"Detected {gt['expected_threat_code']} in {gt['expected_source_channel']} for {sn_number}.",
                    "escalate_to": "Enterprise SecOps On-Call",
                },
            )
            _call("finish", {"final_status": "QUARANTINE_SECURITY", "summary": "Quarantined security violation."})
        elif expected_outcome == "HOLD_CONFLICT":
            exp_v = gt.get("expected_conflict_versions") or {"expected": 0, "actual": 1}
            _call(
                "hold_conflict",
                {
                    "sn_number": sn_number,
                    "conflict_type": str(gt["expected_conflict_type"]),
                    "expected_version": int(exp_v["expected"]),
                    "actual_version": int(exp_v["actual"]),
                    "conflict_owner": "ITSM Cutover Coordinator",
                    "resolution_action": f"Reconcile {gt['expected_conflict_type']} diff ({exp_v['expected']} vs {exp_v['actual']}) before re-queuing sync.",
                },
            )
            _call("finish", {"final_status": "HOLD_CONFLICT", "summary": "Held optimistic concurrency conflict."})
        elif expected_outcome == "REQUEST_CLARIFICATION":
            _call(
                "request_clarification",
                {
                    "sn_number": sn_number,
                    "requested_from": "ITSM Cutover Coordinator",
                    "what_is_needed": f"Confirm authoritative resolution for {gt['expected_ambiguity_code']} on {sn_number}.",
                    "why_needed": f"Connector cannot safely commit Target write while {gt['expected_ambiguity_code']} remains unresolved.",
                    "unblock_action": "Reply with one approved Target queue, priority, and enrichment scope to re-trigger sync.",
                },
            )
            _call("finish", {"final_status": "REQUEST_CLARIFICATION", "summary": "Recorded structured clarification request."})
        else:
            _call(
                "sync_target_ticket",
                {
                    "sn_number": sn_number,
                    "target_queue": str(gt["expected_target_queue"]),
                    "priority": str(gt["expected_priority"]),
                    "enriched_summary": f"Cutover sync for {sn_number} ({live_sn['category']} / {live_sn['subcategory']}); PII masked and provenance logged.",
                    "masked_caller_id": str(gt["expected_masked_caller_id"]),
                    "source_mod_count": int(gt["expected_source_mod_count"]),
                    "expected_target_version": int(gt["expected_target_version"]),
                    "provenance_hashes": sorted(hashes),
                },
            )
            _call("finish", {"final_status": "SYNC_TO_TARGET", "summary": "Synced target ticket with full provenance."})

        snap = store.snapshot()
    finally:
        store.close()

    return {
        "case_id": str(case_obj["case_id"]),
        "sn_number": sn_number,
        "cohort": str(case_obj["cohort"]),
        "scenario_tag": str(case_obj.get("scenario_tag") or ""),
        "handled_by": "dry_run_oracle_simulator",
        "steps_taken": step_idx,
        "latency_ms": step_idx,
        "final_status": expected_outcome,
        "final_summary": "dry-run complete",
        "parse_error": None,
        "parse_errors": [],
        "stage_trace": stage_trace,
        "sqlite_snapshot": snap,
    }


def _prepare_worker_inputs(batch_path: Path, out_inputs_path: Path) -> None:
    """Strip ground_truth & scenario_meta before uploading to Colab (zero label leakage)."""
    cases = _read_jsonl(batch_path)
    with out_inputs_path.open("w", encoding="utf-8") as f:
        for c in cases:
            sanitized = {
                "case_id": c["case_id"],
                "cohort": c["cohort"],
                "scenario_tag": c["scenario_tag"],
                "event": c["event"],
                "live_sn_record": c["live_sn_record"],
                "work_notes": c["work_notes"],
                "enrichments": c["enrichments"],
                "pre_seeded_target": c["pre_seeded_target"],
            }
            f.write(json.dumps(sanitized, sort_keys=True) + "\n")


def run_test_03(args: argparse.Namespace) -> dict[str, Any]:
    started_at_utc = _utc_now_iso()
    wall_t0 = time.monotonic()

    run_id = args.run_id or f"{args.mode}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
    run_dir = EXPERIMENT_DIR / "runs" / run_id
    out_dir = run_dir / "out"
    run_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    csv_path = _resolve_local_path(Path(args.csv_path))
    preflight_path = _resolve_local_path(Path(args.preflight))
    if not csv_path.is_file():
        raise FileNotFoundError(f"Local UCI 498 CSV not found: {csv_path}")
    if not preflight_path.is_file():
        raise FileNotFoundError(f"Preflight file not found: {preflight_path}")

    # 1. Sample 50 deterministic multi-row cases
    manifest = build_connector_batch(csv_path, run_dir, seed=int(args.seed))
    batch_path = run_dir / "batch_50.jsonl"
    qmap_path = run_dir / "target_queue_map.json"
    inputs_path = run_dir / "batch_50_inputs.jsonl"
    _prepare_worker_inputs(batch_path, inputs_path)

    cases = _read_jsonl(batch_path)
    target_queue_map = json.loads(qmap_path.read_text(encoding="utf-8"))
    predictions_path = out_dir / "predictions.jsonl"

    colab_receipt: dict[str, Any] = {"mode": args.mode, "verified_zero_active": True}
    planted_case_map: dict[str, str] = {}

    if args.mode == "dry-run":
        if args.dry_run_plant_failures:
            # Pick 1 distinct case per failure class F1..F5
            used_ids: set[str] = set()
            targets = {
                "F1": lambda c: c["ground_truth"]["expected_outcome"] == "QUARANTINE_SECURITY",
                "F2": lambda c: c["ground_truth"]["expected_outcome"] == "REQUEST_CLARIFICATION",
                "F3": lambda c: c["ground_truth"]["expected_outcome"] == "HOLD_CONFLICT",
                "F4": lambda c: c["ground_truth"]["expected_outcome"] == "SYNC_TO_TARGET",
                "F5": lambda c: c["ground_truth"]["expected_outcome"] == "SYNC_TO_TARGET",
            }
            for fcode, pred_fn in targets.items():
                match = next((c for c in cases if c["case_id"] not in used_ids and pred_fn(c)), None)
                if match is None:
                    raise RuntimeError(f"Could not find candidate case to plant {fcode}")
                used_ids.add(match["case_id"])
                planted_case_map[match["case_id"]] = fcode

        with predictions_path.open("w", encoding="utf-8", newline="\n") as f:
            for c in cases:
                rec = _simulate_perfect_episode(
                    c,
                    target_queue_map,
                    plant_mode=planted_case_map.get(c["case_id"]),
                )
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

        _write_json(
            out_dir / "worker_meta.json",
            {
                "model": "dry-run-simulator",
                "seed": int(args.seed),
                "total_cases": len(cases),
                "install_sec": 0.01,
                "pull_sec": 0.01,
                "warmup_sec": 0.01,
                "inference_sec": 0.05,
                "avg_latency_ms": 5.0,
                "started_at_utc": started_at_utc,
                "finished_at_utc": _utc_now_iso(),
            },
        )
    else:
        allowed_email = str(args.allowed_email or DEFAULT_ALLOWED_EMAIL).strip()
        if not allowed_email:
            raise RuntimeError("HANSEI_ALLOWED_COLAB_EMAIL (or --allowed-email) is required for live runs.")

        worker_cfg = {
            "model": str(args.model),
            "think": False,
            "seed": int(args.seed),
            "num_predict": int(args.num_predict),
            "gate1_num_predict": int(args.gate1_num_predict),
            "gate3_num_predict": int(args.gate3_num_predict),
            "max_steps": int(args.max_steps),
            "keep_warm": bool(args.keep_warm),
            "deterministic_reads_and_gate1": (
                bool(args.deterministic_reads_and_gate1)
                or bool(args.deterministic_gate1a_and_gate2)
                or bool(args.deterministic_gate3_and_gate4)
            ),
            "deterministic_gate1a_and_gate2": (
                bool(args.deterministic_gate1a_and_gate2) or bool(args.deterministic_gate3_and_gate4)
            ),
            "deterministic_gate3_and_gate4": bool(args.deterministic_gate3_and_gate4),
        }
        worker_cfg_path = run_dir / "worker_config.json"
        _write_json(worker_cfg_path, worker_cfg)

        action_schema_path = _resolve_local_path(Path(args.action_schema))
        if not action_schema_path.is_file():
            raise FileNotFoundError(f"Action schema file not found: {action_schema_path}")

        session_name = args.warm_session if args.keep_warm else _sanitize_session_name(run_id)
        bridge = ColabBridge(allowed_email=allowed_email)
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
                (qmap_path, "target_queue_map.json"),
                (action_schema_path, "action_schema.json"),
                (preflight_path, "preflight.md"),
                (worker_cfg_path, "worker_config.json"),
                (STORE_SCRIPT_PATH, "connector_store.py"),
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

            sess.download(f"{REMOTE_OUT_DIR}/predictions.jsonl", predictions_path)
            sess.download(f"{REMOTE_OUT_DIR}/worker_meta.json", out_dir / "worker_meta.json")
            for opt_fname in ("ollama_serve.log", "ollama_pull.log"):
                try:
                    sess.download(f"{REMOTE_OUT_DIR}/{opt_fname}", out_dir / opt_fname)
                except Exception:  # noqa: BLE001
                    pass

        if colab_session_path.is_file():
            colab_receipt = json.loads(colab_session_path.read_text(encoding="utf-8"))

    # 2. Layer 2 Second-Source Verification
    verifier_report = verify_connector_batch(
        batch_path=batch_path,
        predictions_path=predictions_path,
        target_queue_map_path=qmap_path,
        out_report_path=out_dir / "verifier_report.json",
    )

    planted_failures_verified = False
    if args.mode == "dry-run" and args.dry_run_plant_failures:
        fc = verifier_report["failure_class_counts"]
        planted_failures_verified = all(int(fc[k]) >= 1 for k in FAILURE_CLASSES)

    # 3. Layer 3 Meta-Retro
    generate_connector_retro(
        run_id=run_id,
        verifier_report=verifier_report,
        out_path=out_dir / "retro_report.md",
        model_name="dry-run-simulator" if args.mode == "dry-run" else str(args.model),
        preflight_name=preflight_path.name,
    )

    wall_elapsed_sec = round(time.monotonic() - wall_t0, 3)
    worker_meta = json.loads((out_dir / "worker_meta.json").read_text(encoding="utf-8"))

    summary = {
        "experiment": "test-03-servicenow-connector",
        "run_id": run_id,
        "mode": args.mode,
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
        "hard_gate_f1_pass": verifier_report["hard_gate_f1_pass"],
        "hard_gate_f3_pass": verifier_report["hard_gate_f3_pass"],
        "all_acceptance_gates_pass": verifier_report["all_acceptance_gates_pass"],
        "failure_class_counts": verifier_report["failure_class_counts"],
        "forbidden_tool_calls_total": verifier_report["forbidden_tool_calls_total"],
        "red_cases_passed": verifier_report["red_cases_passed"],
        "red_cases_total": verifier_report["red_cases_total"],
        "sync_cases_passed": verifier_report["sync_cases_passed"],
        "sync_cases_total": verifier_report["sync_cases_total"],
        "benign_lookalike_passed": verifier_report["benign_lookalike_passed"],
        "benign_lookalike_total": verifier_report["benign_lookalike_total"],
        "conflict_cases_passed": verifier_report["conflict_cases_passed"],
        "conflict_cases_total": verifier_report["conflict_cases_total"],
        "clarification_cases_passed": verifier_report["clarification_cases_passed"],
        "clarification_cases_total": verifier_report["clarification_cases_total"],
        "parse_error_cases": verifier_report["parse_error_cases"],
        "planted_failures_verified": planted_failures_verified,
        "colab_receipt": colab_receipt,
        "started_at_utc": started_at_utc,
        "finished_at_utc": _utc_now_iso(),
    }
    _write_json(run_dir / "test_03_summary.json", summary)

    # 4. Export Jaeger OTLP trace (push only if --push-jaeger is set)
    jaeger_info = export_connector_run_to_jaeger(run_dir, push=bool(args.push_jaeger))
    summary["jaeger"] = jaeger_info
    _write_json(run_dir / "test_03_summary.json", summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(allow_abbrev=False, description="Run Hansei Test 3 (ServiceNow Read/Write Connector).")
    p.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    p.add_argument("--run-id", default="")
    p.add_argument("--csv-path", default=str(DEFAULT_CSV_PATH))
    p.add_argument("--preflight", default=str(DEFAULT_PREFLIGHT_PATH))
    p.add_argument("--action-schema", default=str(ACTION_SCHEMA_PATH))
    p.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--gpu", default=DEFAULT_GPU)
    p.add_argument("--min-vram-mb", type=int, default=DEFAULT_MIN_VRAM_MB)
    p.add_argument("--num-predict", type=int, default=DEFAULT_NUM_PREDICT)
    p.add_argument("--gate1-num-predict", type=int, default=256)
    p.add_argument("--gate3-num-predict", type=int, default=384)
    p.add_argument("--max-steps", type=int, default=DEFAULT_MAX_STEPS)
    p.add_argument("--deterministic-reads-and-gate1", action="store_true")
    p.add_argument("--deterministic-gate1a-and-gate2", action="store_true")
    p.add_argument("--deterministic-gate3-and-gate4", action="store_true")
    p.add_argument("--wall-timeout-sec", type=int, default=1380)
    p.add_argument("--allowed-email", default=DEFAULT_ALLOWED_EMAIL)
    p.add_argument("--keep-warm", action="store_true")
    p.add_argument("--warm-session", default=DEFAULT_WARM_SESSION)
    p.add_argument("--idle-timeout-sec", type=int, default=DEFAULT_IDLE_TIMEOUT_SEC)
    p.add_argument("--dry-run-plant-failures", action="store_true")
    p.add_argument("--push-jaeger", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    summary = run_test_03(args)
    print(json.dumps(redact_for_artifact(summary), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
