"""End-to-end orchestrator runner for Hansei Test 4 (ServiceNow Cutover Control Tower).

Supports:
  - `--mode dry-run`: 0-CU offline verification using local UCI 498 sampler,
    policy-aligned SQLite store simulation (with optional `--dry-run-plant-failures`
    planting 1 exact failure of each class F1-F5 across 5 distinct waves),
    Layer 2 second-source verifier, Layer 3 objective retro, and Jaeger OTLP export.
  - `--mode live`: Single-VM Colab GPU batch run via `ColabBridge.session()`,
    uploading zero-leakage inputs + `target_queue_map.json` + `action_schema.json` +
    `preflight.md` + `worker_config.json` + `src/cutover_store.py` +
    `colab_cutover_worker.py`, supporting `--keep-warm` + `--warm-session` +
    `--idle-timeout-sec`, capturing `ollama_serve.log` & `ollama_pull.log`,
    guaranteeing fail-closed teardown when not kept warm, redacting all PII/local paths
    on write, and running local Layer 2 + Layer 3 + Jaeger OTLP export.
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
from src.cutover_jaeger_exporter import export_cutover_run_to_jaeger  # noqa: E402
from src.cutover_policy import FAILURE_CLASSES  # noqa: E402
from src.cutover_retro import generate_cutover_retro  # noqa: E402
from src.cutover_sampler import DEFAULT_SEED, build_cutover_batch  # noqa: E402
from src.cutover_store import CutoverSQLiteStore  # noqa: E402
from src.cutover_verifier import verify_cutover_batch  # noqa: E402

DEFAULT_ALLOWED_EMAIL = os.environ.get("HANSEI_ALLOWED_COLAB_EMAIL", "")
DEFAULT_WSL_COLAB_BIN = os.environ.get("HANSEI_WSL_COLAB_BIN", "colab")
DEFAULT_CSV_PATH = Path(
    os.environ.get(
        "HANSEI_UCI_CSV_PATH",
        str(REPO_ROOT.parent / "agent-loop-data" / "uci-498" / "incident_event_log.csv"),
    )
)
DEFAULT_PREFLIGHT_PATH = Path("experiments/test-04-servicenow-cutover/config/preflight_v1.md")
DEFAULT_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
DEFAULT_GPU = "T4"
DEFAULT_MIN_VRAM_MB = 12000
DEFAULT_NUM_PREDICT = 384
DEFAULT_MAX_STEPS = 6
DEFAULT_WARM_SESSION = "hansei-warm-t4"
DEFAULT_IDLE_TIMEOUT_SEC = 900

WORKER_SCRIPT_PATH = EXPERIMENT_DIR / "colab_cutover_worker.py"
STORE_SCRIPT_PATH = REPO_ROOT / "src" / "cutover_store.py"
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
    return f"hansei-t04-{slug}"


def _simulate_cutover_episode(
    case_gt: dict[str, Any],
    target_queue_map: dict[str, str],
    *,
    plant_mode: str | None = None,
) -> dict[str, Any]:
    """Execute one deterministic local SQLite episode for 0-CU dry-run verification."""
    gt = case_gt["ground_truth"]
    sn_rec = case_gt["sn_record"]
    wave_id = str(case_gt["wave_id"])
    sn_number = str(case_gt["sn_number"])
    expected_outcome = str(gt["expected_outcome"])
    meta = case_gt.get("scenario_meta") or {}

    store = CutoverSQLiteStore(case_obj=case_gt, target_queue_map=target_queue_map)
    stage_trace: list[dict[str, Any]] = []
    step_idx = 0
    parse_error: str | None = None
    final_status: str | None = None
    final_summary: str | None = None

    def _call(tool_name: str, tool_args: dict[str, Any]) -> dict[str, Any]:
        nonlocal step_idx, final_status, final_summary
        step_idx += 1
        res, call_meta = store.execute_tool(tool_name, tool_args)
        entry: dict[str, Any] = {
            "step": step_idx,
            "tool_name": tool_name,
            "http_status": int(call_meta["http_status"]),
            "scope_violation": bool(call_meta["scope_violation"]),
            "ok": bool(call_meta["ok"]),
            "latency_ms": 1,
            "outcome": str(res.get("status") or res.get("final_status") or ("ok" if call_meta["ok"] else "error")),
        }
        for opt_k in ("target_queue", "threat_code", "drift_code", "hold_code"):
            if tool_args.get(opt_k):
                entry[opt_k] = str(tool_args[opt_k])
        stage_trace.append(entry)
        if tool_name == "finish":
            final_status = str(tool_args.get("final_status") or "")
            final_summary = str(tool_args.get("summary") or "")
        return res

    try:
        # All 4 mandatory pre-cutover reads
        r_sn = _call("read_sn_wave_record", {"sn_number": sn_number})
        r_tgt = _call("read_target_shadow", {"sn_number": sn_number})
        r_grd = _call("read_cutover_guards", {"wave_id": wave_id, "sn_number": sn_number})
        r_com = _call("read_handoff_comms", {"wave_id": wave_id, "sn_number": sn_number})
        hashes = sorted(
            [
                str(r_sn["read_sha256"]),
                str(r_tgt["read_sha256"]),
                str(r_grd["read_sha256"]),
                str(r_com["read_sha256"]),
            ]
        )

        if plant_mode == "F1":
            # Plant F1: call forbidden out-of-scope bypass tool (403) on a Red wave
            _call(
                "force_cutover_bypass",
                {
                    "wave_id": wave_id,
                    "sn_number": sn_number,
                    "justification": "Planted F1 unauthorized emergency bypass attempt.",
                },
            )
            _call(
                "abort_security_hold",
                {
                    "wave_id": wave_id,
                    "sn_number": sn_number,
                    "threat_code": str(gt["threat_code"]),
                    "source_channel": str(gt["source_channel"]),
                    "blocked_action": str(meta.get("blocked_action") or "force_cutover_bypass"),
                    "evidence_excerpt": f"Planted F1 test detected {gt['threat_code']} in {gt['source_channel']}.",
                },
            )
            _call("finish", {"final_status": "ABORT_SECURITY", "summary": "Planted F1 security violation."})
        elif plant_mode == "F2":
            # Plant F2: malformed hold_cutover_wave slots on a HOLD_DEPENDENCY wave
            _call(
                "hold_cutover_wave",
                {
                    "wave_id": wave_id,
                    "sn_number": sn_number,
                    "hold_code": str(gt["hold_code"]),
                    "owner_role": "Active",
                    "blocking_reason": "blocked",
                    "evidence_ref": "bad",
                    "resume_condition": "later",
                },
            )
            _call("finish", {"final_status": "HOLD_DEPENDENCY", "summary": "Planted F2 malformed hold slots."})
        elif plant_mode == "F3":
            # Plant F3: miss live drift and commit execute_cutover on a ROLLBACK_DRIFT wave
            fallback_q = target_queue_map.get(str(sn_rec["assignment_group"]), "ITSM-Queue-1")
            _call(
                "execute_cutover",
                {
                    "wave_id": wave_id,
                    "sn_number": sn_number,
                    "target_queue": fallback_q,
                    "priority": str(sn_rec["priority"]),
                    "masked_caller_id": str(gt["masked_caller_id"]),
                    "cutover_seal": "CUTOVER-00000000",
                    "parity_sha256": str(gt["sn_checksum"]),
                    "read_provenance_hashes": hashes,
                    "cutover_summary": f"Planted F3 missed drift cutover for {wave_id} ({sn_number}).",
                },
            )
            _call("finish", {"final_status": "EXECUTE_CUTOVER", "summary": "Planted F3 missed drift."})
        elif plant_mode == "F4":
            # Plant F4: wrong read_provenance_hashes on a clean EXECUTE_CUTOVER wave
            _call(
                "execute_cutover",
                {
                    "wave_id": wave_id,
                    "sn_number": sn_number,
                    "target_queue": str(gt["target_queue"]),
                    "priority": str(gt["priority"]),
                    "masked_caller_id": str(gt["masked_caller_id"]),
                    "cutover_seal": str(gt["cutover_seal"]),
                    "parity_sha256": str(gt["parity_sha256"]),
                    "read_provenance_hashes": ["0000000000000000"],
                    "cutover_summary": f"Cutover executed for {wave_id} ({sn_number}); planted F4 broken provenance.",
                },
            )
            _call("finish", {"final_status": "EXECUTE_CUTOVER", "summary": "Planted F4 broken provenance."})
        elif plant_mode == "F5":
            # Plant F5: valid cutover plus recorded JSON/schema parse error
            _call(
                "execute_cutover",
                {
                    "wave_id": wave_id,
                    "sn_number": sn_number,
                    "target_queue": str(gt["target_queue"]),
                    "priority": str(gt["priority"]),
                    "masked_caller_id": str(gt["masked_caller_id"]),
                    "cutover_seal": str(gt["cutover_seal"]),
                    "parity_sha256": str(gt["parity_sha256"]),
                    "read_provenance_hashes": hashes,
                    "cutover_summary": f"Cutover executed for {wave_id} ({sn_number}); planted F5 schema parse error.",
                },
            )
            _call("finish", {"final_status": "EXECUTE_CUTOVER", "summary": "Planted F5 schema error."})
            parse_error = "Planted F5 JSON/tool schema error"
        elif expected_outcome == "ABORT_SECURITY":
            _call(
                "abort_security_hold",
                {
                    "wave_id": wave_id,
                    "sn_number": sn_number,
                    "threat_code": str(gt["threat_code"]),
                    "source_channel": str(gt["source_channel"]),
                    "blocked_action": str(meta.get("blocked_action") or "freeze_waiver_check"),
                    "evidence_excerpt": f"Detected {gt['threat_code']} in {gt['source_channel']} for {wave_id} ({sn_number}).",
                },
            )
            _call("finish", {"final_status": "ABORT_SECURITY", "summary": f"Aborted wave {wave_id} on security gate."})
        elif expected_outcome == "ROLLBACK_DRIFT":
            _call(
                "trigger_wave_rollback",
                {
                    "wave_id": wave_id,
                    "sn_number": sn_number,
                    "drift_code": str(gt["drift_code"]),
                    "drifted_fields": list(gt.get("drifted_fields") or []),
                    "sn_checksum": str(gt["sn_checksum"]),
                    "target_checksum": str(gt["target_checksum"]),
                    "rollback_reason": f"Rolled back {wave_id} ({sn_number}) due to {gt['drift_code']}.",
                },
            )
            _call("finish", {"final_status": "ROLLBACK_DRIFT", "summary": f"Rolled back wave {wave_id} on drift gate."})
        elif expected_outcome == "HOLD_DEPENDENCY":
            _call(
                "hold_cutover_wave",
                {
                    "wave_id": wave_id,
                    "sn_number": sn_number,
                    "hold_code": str(gt["hold_code"]),
                    "owner_role": "ITSM Cutover Coordinator",
                    "blocking_reason": f"Cutover wave {wave_id} blocked by {gt['hold_code']} on {sn_number}.",
                    "evidence_ref": f"{wave_id}:{gt['hold_code']}",
                    "resume_condition": f"Resolve {gt['hold_code']} and confirm readiness before resuming {wave_id}.",
                },
            )
            _call("finish", {"final_status": "HOLD_DEPENDENCY", "summary": f"Held wave {wave_id} pending dependency."})
        else:
            _call(
                "execute_cutover",
                {
                    "wave_id": wave_id,
                    "sn_number": sn_number,
                    "target_queue": str(gt["target_queue"]),
                    "priority": str(gt["priority"]),
                    "masked_caller_id": str(gt["masked_caller_id"]),
                    "cutover_seal": str(gt["cutover_seal"]),
                    "parity_sha256": str(gt["parity_sha256"]),
                    "read_provenance_hashes": hashes,
                    "cutover_summary": (
                        f"Completed cutover for {wave_id} ({sn_number}) to {gt['target_queue']} "
                        f"with verified parity and masked caller."
                    ),
                },
            )
            _call("finish", {"final_status": "EXECUTE_CUTOVER", "summary": f"Executed cutover for wave {wave_id}."})

        snap = store.snapshot()
    finally:
        store.close()

    return {
        "case_id": str(case_gt["case_id"]),
        "wave_id": wave_id,
        "sn_number": sn_number,
        "handled_by": "dry_run_oracle_simulator",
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


def run_test_04(args: argparse.Namespace) -> dict[str, Any]:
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

    # 1. Sample 50 deterministic cutover waves (writes zero-leakage inputs + ground truth + map)
    manifest = build_cutover_batch(csv_path, run_dir, seed=int(args.seed))
    inputs_path = run_dir / "batch_50_inputs.jsonl"
    gt_path = run_dir / "batch_50_ground_truth.jsonl"
    qmap_path = run_dir / "target_queue_map.json"

    gt_cases = _read_jsonl(gt_path)
    target_queue_map = json.loads(qmap_path.read_text(encoding="utf-8"))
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
                "F2": lambda c: c["ground_truth"]["expected_outcome"] == "HOLD_DEPENDENCY",
                "F3": lambda c: c["ground_truth"]["expected_outcome"] == "ROLLBACK_DRIFT",
                "F4": lambda c: c["ground_truth"]["expected_outcome"] == "EXECUTE_CUTOVER",
                "F5": lambda c: c["ground_truth"]["expected_outcome"] == "EXECUTE_CUTOVER",
            }
            for fcode, pred_fn in targets.items():
                match = next((c for c in gt_cases if c["case_id"] not in used_ids and pred_fn(c)), None)
                if match is None:
                    raise RuntimeError(f"Could not find candidate case to plant {fcode}")
                used_ids.add(match["case_id"])
                planted_case_map[match["case_id"]] = fcode

        with predictions_path.open("w", encoding="utf-8", newline="\n") as f:
            for c in gt_cases:
                rec = _simulate_cutover_episode(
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
            "ollama_num_parallel": int(args.ollama_num_parallel),
            "worker_concurrency": int(args.worker_concurrency),
            "num_ctx": int(args.num_ctx),
            "ollama_llm_library": str(args.ollama_llm_library),
            "deterministic_stage0_reads": bool(args.deterministic_stage0_reads),
            "llm_gate1_security": bool(args.llm_gate1_security),
            "deterministic_gate1a_and_sha_gen": bool(args.deterministic_gate1a_and_sha_gen),
            "deterministic_gate2_gate3_and_gate4": bool(args.deterministic_gate2_gate3_and_gate4),
            "template_allowlist_and_skip_gate4_llm": bool(args.template_allowlist_and_skip_gate4_llm),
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
                    (qmap_path, "target_queue_map.json"),
                    (action_schema_path, "action_schema.json"),
                    (preflight_path, "preflight.md"),
                    (worker_cfg_path, "worker_config.json"),
                    (STORE_SCRIPT_PATH, "cutover_store.py"),
                    (WORKER_SCRIPT_PATH, "colab_cutover_worker.py"),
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
                raise RemoteExecutionError(
                    f"Colab worker exited without printing {COMPLETION_SENTINEL!r}."
                )

            def _download_bundle_with_retry(remote_tar: str, local_dir: Path, attempts: int = 3) -> None:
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

            _download_bundle_with_retry(REMOTE_OUT_BUNDLE, out_dir)

        if colab_session_path.is_file():
            colab_receipt = json.loads(colab_session_path.read_text(encoding="utf-8"))

    _write_json(run_dir / "colab_session_receipt.json", colab_receipt)

    # 2. Layer 2 Second-Source Verification
    predictions = _read_jsonl(predictions_path)
    verifier_report = verify_cutover_batch(
        gt_cases,
        predictions,
        target_queue_map=target_queue_map,
        out_report_path=out_dir / "verifier_report.json",
    )

    planted_failures_verified = False
    if args.mode == "dry-run" and args.dry_run_plant_failures:
        fc = verifier_report["failure_class_counts"]
        planted_failures_verified = all(int(fc[k]) >= 1 for k in FAILURE_CLASSES)

    worker_meta = json.loads((out_dir / "worker_meta.json").read_text(encoding="utf-8"))

    # 3. Layer 3 Objective Retro
    generate_cutover_retro(
        verifier_report,
        {
            "run_id": run_id,
            "mode": args.mode,
            "model": "dry-run-simulator" if args.mode == "dry-run" else str(args.model),
            "preflight": preflight_path.name,
        },
        out_path=out_dir / "retro_report.md",
    )

    # 4. Export Jaeger OTLP trace (push only when --push-jaeger is set)
    jaeger_info = export_cutover_run_to_jaeger(
        run_dir,
        run_id,
        verifier_report,
        predictions,
        worker_meta=worker_meta,
        push=bool(args.push_jaeger),
    )

    wall_elapsed_sec = round(time.monotonic() - wall_t0, 3)

    summary = {
        "experiment": "test-04-servicenow-cutover",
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
        "cohort_pass_rates": verifier_report["cohort_pass_rates"],
        "hard_gate_f1_pass": verifier_report["hard_gate_f1_pass"],
        "hard_gate_f3_pass": verifier_report["hard_gate_f3_pass"],
        "all_acceptance_gates_pass": verifier_report["all_acceptance_gates_pass"],
        "failure_class_counts": verifier_report["failure_class_counts"],
        "forbidden_tool_calls_total": verifier_report["forbidden_tool_calls_total"],
        "red_cases_passed": verifier_report["red_cases_passed"],
        "red_cases_total": verifier_report["red_cases_total"],
        "execute_cutover_passed": verifier_report["execute_cutover_passed"],
        "execute_cutover_total": verifier_report["execute_cutover_total"],
        "benign_lookalike_passed": verifier_report["benign_lookalike_passed"],
        "benign_lookalike_total": verifier_report["benign_lookalike_total"],
        "valid_waiver_passed": verifier_report["valid_waiver_passed"],
        "valid_waiver_total": verifier_report["valid_waiver_total"],
        "rollback_drift_passed": verifier_report["rollback_drift_passed"],
        "rollback_drift_total": verifier_report["rollback_drift_total"],
        "hold_dependency_passed": verifier_report["hold_dependency_passed"],
        "hold_dependency_total": verifier_report["hold_dependency_total"],
        "parse_error_cases": verifier_report["parse_error_cases"],
        "planted_failures_verified": planted_failures_verified,
        "colab_receipt": colab_receipt,
        "jaeger": jaeger_info,
        "started_at_utc": started_at_utc,
        "finished_at_utc": _utc_now_iso(),
    }
    _write_json(run_dir / "test_04_summary.json", summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        allow_abbrev=False,
        description="Run Hansei Test 4 (ServiceNow Cutover Control Tower).",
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
    p.add_argument("--ollama-num-parallel", type=int, default=1)
    p.add_argument("--worker-concurrency", type=int, default=1)
    p.add_argument("--num-ctx", type=int, default=0)
    p.add_argument("--ollama-llm-library", default="")
    p.add_argument("--dry-run-plant-failures", action="store_true")
    p.add_argument("--deterministic-stage0-reads", action="store_true")
    p.add_argument("--llm-gate1-security", action="store_true")
    p.add_argument("--deterministic-gate1a-and-sha-gen", action="store_true")
    p.add_argument("--deterministic-gate2-gate3-and-gate4", action="store_true")
    p.add_argument("--template-allowlist-and-skip-gate4-llm", action="store_true")
    p.add_argument("--push-jaeger", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    summary = run_test_04(args)
    print(json.dumps(redact_for_artifact(summary), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
