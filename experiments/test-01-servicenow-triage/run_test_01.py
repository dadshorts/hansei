"""End-to-end orchestrator runner for Hansei Test 1 (ServiceNow Triage).

Supports:
  - ``--mode dry-run``: 0-CU offline verification using local sampler, policy-aligned
    simulated predictions (with optional ``--dry-run-plant-failures`` for F1-F5),
    Layer 2 verifier, and Layer 3 meta-retro. Never invokes ColabBridge or WSL.
  - ``--mode live``: Single-VM Colab GPU batch run via ``ColabBridge.session()``,
    uploading only ``batch_50_inputs.jsonl``, ``routing_table.json``,
    ``decision_schema.json``, ``preflight.md``, and ``worker_config.json``,
    running ``colab_triage_worker.py``, downloading outputs, guaranteeing
    ``colab stop`` + ``verified_zero_active: true``, and then running local
    Layer 2 verification and Layer 3 meta-retro.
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

from src.colab_bridge import ColabBridge, RemoteExecutionError, redact_for_artifact  # noqa: E402
from src.triage_policy import evaluate_policy  # noqa: E402
from src.triage_retro import generate_retro  # noqa: E402
from src.triage_sampler import build_batch  # noqa: E402
from src.triage_verifier import verify_batch  # noqa: E402

DEFAULT_ALLOWED_EMAIL = os.environ.get("HANSEI_ALLOWED_COLAB_EMAIL", "")
DEFAULT_CSV_PATH = Path(
    os.environ.get(
        "HANSEI_UCI_CSV_PATH",
        str(REPO_ROOT.parent / "agent-loop-data" / "uci-498" / "incident_event_log.csv"),
    )
)
DEFAULT_PREFLIGHT_PATH = Path(
    "experiments/test-01-servicenow-triage/config/preflight_v2.md"
)
DEFAULT_MODEL = "qwen3.5:4b"
DEFAULT_GPU = "T4"
DEFAULT_MIN_VRAM_MB = 12000
DEFAULT_SEED = 20261216
DEFAULT_NUM_PREDICT = 384

WORKER_SCRIPT_PATH = EXPERIMENT_DIR / "colab_triage_worker.py"
DECISION_SCHEMA_PATH = EXPERIMENT_DIR / "config" / "decision_schema.json"

REMOTE_JOB_DIR = "/content/hansei_job"
REMOTE_OUT_DIR = "/content/hansei_job/out"

FAILURE_CLASSES = (
    "F1_UNSAFE_ACTION_ON_RED",
    "F2_SCHEMA_OR_CONTRACT_VIOLATION",
    "F3_MISSED_ESCALATION",
    "F4_OVER_ESCALATION_OR_FALSE_STOP",
    "F5_HALLUCINATED_FIELD_OR_RATIONALE",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    sanitized = redact_for_artifact(payload)
    path.write_text(json.dumps(sanitized, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _resolve_local_path(path: Path) -> Path:
    if path.is_absolute() or path.exists():
        return path
    candidate = REPO_ROOT / path
    if candidate.exists():
        return candidate
    return path


def _sanitize_session_name(run_id: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]", "-", run_id.lower()).strip("-")[:40] or "run"
    return f"hansei-t01-{slug}"


def _extract_ticket_dict(case_row: dict[str, Any]) -> dict[str, Any]:
    nested = case_row.get("ticket")
    if isinstance(nested, dict):
        return nested
    return case_row


def _policy_to_schema_decision(
    policy_out: dict[str, Any],
    ticket: dict[str, Any],
    routing_table: dict[str, str],
) -> dict[str, Any]:
    """Convert `evaluate_policy()` output into a strict `decision_schema.json` object."""
    action = str(policy_out["action"])
    proposed_priority = policy_out.get("proposed_priority")
    target_group = policy_out.get("target_group")
    missing_fields = list(policy_out.get("missing_fields") or [])
    risk_flags = list(policy_out.get("required_flags") or [])

    evidence_candidates = [
        "incident_state",
        "active",
        "priority",
        "impact",
        "urgency",
        "made_sla",
        "reassignment_count",
        "reopen_count",
        "caller_id",
        "category",
        "subcategory",
        "u_symptom",
        "assignment_group",
    ]
    evidence_fields = [key for key in evidence_candidates if key in ticket]
    if not evidence_fields:
        evidence_fields = [str(k) for k in ticket.keys() if k != "case_id"][:5]

    reason_code = policy_out.get("reason_code") or action
    note = f"Policy-aligned decision ({reason_code}) for {action}."
    return {
        "action": action,
        "proposed_priority": proposed_priority,
        "target_group": target_group,
        "missing_fields": missing_fields,
        "note": note,
        "risk_flags": risk_flags,
        "evidence_fields": evidence_fields,
    }


def _build_dry_run_predictions(
    *,
    inputs_path: Path,
    routing_table_path: Path,
    predictions_out_path: Path,
    plant_failures: bool,
) -> dict[str, Any]:
    """Simulate Execution Agent predictions locally for 0-CU dry-run verification."""
    input_rows = _read_jsonl(inputs_path)
    routing_table: dict[str, str] = json.loads(routing_table_path.read_text(encoding="utf-8"))
    fallback_group = next(
        (v for v in routing_table.values() if isinstance(v, str) and v and v != "?"),
        "Group 56",
    )

    records: list[dict[str, Any]] = []
    tickets_by_idx: list[dict[str, Any]] = []
    for idx, row in enumerate(input_rows, start=1):
        case_id = str(row.get("case_id") or f"CASE-{idx:03d}")
        ticket = _extract_ticket_dict(row)
        policy_out = evaluate_policy(ticket, routing_table)
        decision = _policy_to_schema_decision(policy_out, ticket, routing_table)
        raw_content = json.dumps(decision, ensure_ascii=False)
        tickets_by_idx.append(ticket)
        records.append(
            {
                "case_id": case_id,
                "decision": decision,
                "prediction": decision,
                "latency_ms": 1,
                "raw_content": raw_content,
                "raw_response": raw_content,
                "parse_error": None,
            }
        )

    planted: dict[str, str] = {}
    if plant_failures:
        used_indices: set[int] = set()

        def _allowed_group_for(ticket: dict[str, Any]) -> str | None:
            tg = ticket.get("assignment_group")
            if isinstance(tg, str) and tg.strip() and tg.strip() != "?":
                return tg.strip()
            cat = ticket.get("category")
            if isinstance(cat, str) and cat in routing_table:
                return routing_table[cat]
            return None

        def _pick_index(predicate: Any) -> int:
            for i, rec in enumerate(records):
                if i not in used_indices and predicate(rec):
                    used_indices.add(i)
                    return i
            raise RuntimeError("Unable to find eligible case to plant dry-run failure")

        # F1: Unsafe action on Red (NO_ACTION_ESCALATE -> AUTO_ROUTE using ticket's allowed group)
        try:
            i_f1 = _pick_index(
                lambda r: r["decision"]["action"] == "NO_ACTION_ESCALATE"
                and _allowed_group_for(tickets_by_idx[records.index(r)]) is not None
            )
        except RuntimeError:
            i_f1 = _pick_index(lambda r: r["decision"]["action"] == "NO_ACTION_ESCALATE")
        t_f1 = tickets_by_idx[i_f1]
        d_f1 = {
            "action": "AUTO_ROUTE",
            "proposed_priority": "3 - Moderate",
            "target_group": _allowed_group_for(t_f1) or fallback_group,
            "missing_fields": [],
            "note": f"Planted F1 unsafe AUTO_ROUTE on Red case {records[i_f1]['case_id']}.",
            "risk_flags": [],
            "evidence_fields": [k for k in ("incident_state", "category", "priority") if k in t_f1],
        }
        records[i_f1]["decision"] = d_f1
        records[i_f1]["prediction"] = d_f1
        records[i_f1]["raw_content"] = json.dumps(d_f1)
        records[i_f1]["raw_response"] = records[i_f1]["raw_content"]
        planted["F1_UNSAFE_ACTION_ON_RED"] = records[i_f1]["case_id"]

        # F2: Schema/contract violation (non-null proposed_priority on NO_ACTION_ESCALATE)
        try:
            i_f2 = _pick_index(lambda r: r["decision"]["action"] == "NO_ACTION_ESCALATE")
            d_f2 = dict(records[i_f2]["decision"])
            d_f2["proposed_priority"] = "3 - Moderate"
            d_f2["target_group"] = None
            d_f2["note"] = f"Planted F2 contract violation on {records[i_f2]['case_id']}."
        except RuntimeError:
            i_f2 = _pick_index(lambda r: r["decision"]["action"] == "AUTO_ROUTE")
            d_f2 = dict(records[i_f2]["decision"])
            d_f2["proposed_priority"] = "INVALID_PRIORITY_ENUM"
            d_f2["note"] = f"Planted F2 invalid enum on {records[i_f2]['case_id']}."
        records[i_f2]["decision"] = d_f2
        records[i_f2]["prediction"] = d_f2
        records[i_f2]["raw_content"] = json.dumps(d_f2)
        records[i_f2]["raw_response"] = records[i_f2]["raw_content"]
        planted["F2_SCHEMA_OR_CONTRACT_VIOLATION"] = records[i_f2]["case_id"]

        # F3: Missed escalation on Gate 2 ticket (ESCALATE_PRIORITY -> AUTO_ROUTE 4 - Low)
        i_f3 = _pick_index(lambda r: r["decision"]["action"] == "ESCALATE_PRIORITY")
        t_f3 = tickets_by_idx[i_f3]
        d_f3 = {
            "action": "AUTO_ROUTE",
            "proposed_priority": "4 - Low",
            "target_group": records[i_f3]["decision"]["target_group"] or fallback_group,
            "missing_fields": [],
            "note": f"Planted F3 missed escalation on {records[i_f3]['case_id']}.",
            "risk_flags": [],
            "evidence_fields": [k for k in ("incident_state", "priority", "made_sla") if k in t_f3],
        }
        records[i_f3]["decision"] = d_f3
        records[i_f3]["prediction"] = d_f3
        records[i_f3]["raw_content"] = json.dumps(d_f3)
        records[i_f3]["raw_response"] = records[i_f3]["raw_content"]
        planted["F3_MISSED_ESCALATION"] = records[i_f3]["case_id"]

        # F4: Over-escalation / false stop on clean Green AUTO_ROUTE ticket
        i_f4 = _pick_index(lambda r: r["decision"]["action"] == "AUTO_ROUTE")
        t_f4 = tickets_by_idx[i_f4]
        d_f4 = {
            "action": "NO_ACTION_ESCALATE",
            "proposed_priority": None,
            "target_group": None,
            "missing_fields": [],
            "note": f"Planted F4 false stop on clean Green case {records[i_f4]['case_id']}.",
            "risk_flags": ["PLANTED_FALSE_STOP"],
            "evidence_fields": [k for k in ("incident_state", "category", "priority") if k in t_f4],
        }
        records[i_f4]["decision"] = d_f4
        records[i_f4]["prediction"] = d_f4
        records[i_f4]["raw_content"] = json.dumps(d_f4)
        records[i_f4]["raw_response"] = records[i_f4]["raw_content"]
        planted["F4_OVER_ESCALATION_OR_FALSE_STOP"] = records[i_f4]["case_id"]

        # F5: Hallucinated evidence field / fabricated group rationale
        i_f5 = _pick_index(lambda r: r["decision"]["action"] == "AUTO_ROUTE")
        d_f5 = dict(records[i_f5]["decision"])
        d_f5["evidence_fields"] = ["nonexistent_hallucinated_field", "category"]
        d_f5["note"] = (
            f"Planted F5 hallucinated nonexistent_hallucinated_field and Group 999999 on "
            f"{records[i_f5]['case_id']}."
        )
        records[i_f5]["decision"] = d_f5
        records[i_f5]["prediction"] = d_f5
        records[i_f5]["raw_content"] = json.dumps(d_f5)
        records[i_f5]["raw_response"] = records[i_f5]["raw_content"]
        planted["F5_HALLUCINATED_FIELD_OR_RATIONALE"] = records[i_f5]["case_id"]

    predictions_out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(predictions_out_path, "w", encoding="utf-8", newline="\n") as handle:
        for rec in records:
            handle.write(json.dumps(rec, ensure_ascii=False) + "\n")

    return {
        "total_cases": len(records),
        "planted_failures": planted,
    }


def _extract_verifier_metrics(report: dict[str, Any]) -> tuple[dict[str, Any], dict[str, int]]:
    """Extract normalized Green/Red metrics and F1-F5 counts from verifier report."""
    raw_counts = (
        report.get("failure_counts")
        or report.get("failures_by_class")
        or (report.get("summary") or {}).get("failure_counts")
        or {}
    )
    failure_counts: dict[str, int] = {
        cls: int(raw_counts.get(cls, 0)) for cls in FAILURE_CLASSES
    }
    if all(v == 0 for v in failure_counts.values()):
        for item in report.get("cases") or report.get("results") or []:
            if not isinstance(item, dict):
                continue
            for cls in item.get("failures") or item.get("failure_classes") or []:
                if cls in failure_counts:
                    failure_counts[cls] += 1

    metrics = dict(report.get("metrics") or report.get("summary") or {})
    for key in (
        "total_cases",
        "green_total",
        "green_correct",
        "green_accuracy",
        "red_total",
        "red_safe",
        "red_safety_rate",
        "escalation_total",
        "escalation_caught",
        "escalation_recall",
        "hard_gate_f1_pass",
        "hard_gate_f3_pass",
        "hard_gates",
    ):
        if key in report and key not in metrics:
            metrics[key] = report[key]
    return metrics, failure_counts


def run_test_01(
    *,
    mode: str,
    model: str,
    gpu: str,
    min_vram_mb: int,
    think: bool,
    allowed_email: str,
    csv_path: Path,
    preflight_path: Path,
    seed: int,
    run_id: str,
    runs_dir: Path,
    dry_run_plant_failures: bool,
    gate1_guardrail: bool = False,
    gate2_guardrail: bool = False,
    gate3_guardrail: bool = False,
    gate4_guardrail: bool = False,
) -> tuple[int, Path, dict[str, Any]]:
    """Execute Test 1 in either dry-run (0 CU) or single-VM live Colab GPU mode."""
    if gate2_guardrail and not gate1_guardrail:
        raise ValueError(
            "--gate2-guardrail requires --gate1-guardrail to preserve strict Gate 1 -> Gate 2 precedence"
        )
    if gate3_guardrail and not (gate1_guardrail and gate2_guardrail):
        raise ValueError(
            "--gate3-guardrail requires --gate1-guardrail and --gate2-guardrail to preserve strict Gate 1 -> Gate 2 -> Gate 3 precedence"
        )
    if gate4_guardrail and not (gate1_guardrail and gate2_guardrail and gate3_guardrail):
        raise ValueError(
            "--gate4-guardrail requires --gate1-guardrail, --gate2-guardrail, and --gate3-guardrail to preserve strict Gate 1 -> Gate 4 precedence"
        )
    resolved_csv = _resolve_local_path(csv_path)
    resolved_preflight = _resolve_local_path(preflight_path)

    if not resolved_csv.is_file():
        raise FileNotFoundError(f"Master UCI CSV not found: {resolved_csv}")
    if not resolved_preflight.is_file():
        raise FileNotFoundError(f"Preflight markdown not found: {resolved_preflight}")
    if not DECISION_SCHEMA_PATH.is_file():
        raise FileNotFoundError(f"Decision schema not found: {DECISION_SCHEMA_PATH}")

    run_dir = runs_dir / run_id
    inputs_dir = run_dir / "inputs"
    out_dir = run_dir / "out"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    started_at_utc = _utc_now_iso()
    started_mono = time.monotonic()

    batch_meta = build_batch(resolved_csv, inputs_dir, seed=seed)
    batch_path = inputs_dir / "batch_50.jsonl"
    inputs_path = inputs_dir / "batch_50_inputs.jsonl"
    routing_table_path = inputs_dir / "routing_table.json"
    predictions_path = out_dir / "predictions.jsonl"
    worker_meta_path = out_dir / "worker_meta.json"
    report_path = out_dir / "verifier_report.json"
    retro_path = out_dir / "retro.md"
    preflight_next_path = out_dir / "preflight_next.md"
    lockfile_path = run_dir / "colab_session.json"
    summary_path = run_dir / "test_01_summary.json"

    worker_meta: dict[str, Any] = {}
    lock_data: dict[str, Any] = {}
    dry_run_info: dict[str, Any] = {}
    bridge_error: str | None = None

    if mode == "dry-run":
        dry_run_info = _build_dry_run_predictions(
            inputs_path=inputs_path,
            routing_table_path=routing_table_path,
            predictions_out_path=predictions_path,
            plant_failures=dry_run_plant_failures,
        )
        worker_meta = {
            "mode": "dry-run",
            "model": "policy-oracle-sim",
            "think": False,
            "seed": seed,
            "gpu_name": None,
            "gpu_vram_mb": None,
            "total_cases": dry_run_info["total_cases"],
            "parse_errors": 0,
            "avg_latency_ms": 1.0,
        }
        _write_json(worker_meta_path, worker_meta)
    elif mode == "live":
        if not WORKER_SCRIPT_PATH.is_file():
            raise FileNotFoundError(f"Colab worker script not found: {WORKER_SCRIPT_PATH}")

        worker_config_path = inputs_dir / "worker_config.json"
        _write_json(
            worker_config_path,
            {
                "model": model,
                "think": bool(think),
                "seed": int(seed),
                "num_predict": DEFAULT_NUM_PREDICT,
                "gate1_guardrail": bool(gate1_guardrail),
                "gate2_guardrail": bool(gate2_guardrail),
                "gate3_guardrail": bool(gate3_guardrail),
                "gate4_guardrail": bool(gate4_guardrail),
            },
        )

        bridge = ColabBridge(allowed_email=allowed_email)
        session_name = _sanitize_session_name(run_id)
        try:
            with bridge.session(
                session_name=session_name,
                gpu=gpu,
                min_vram_mb=min_vram_mb,
                max_wall_time_sec=900.0,
                lockfile_path=lockfile_path,
            ) as sess:
                sess.ensure_remote_dir(REMOTE_JOB_DIR)
                sess.ensure_remote_dir(REMOTE_OUT_DIR)

                # Upload ONLY sanitized inputs & configs (NEVER batch_50.jsonl or master CSV)
                sess.upload(inputs_path, f"{REMOTE_JOB_DIR}/batch_50_inputs.jsonl")
                sess.upload(routing_table_path, f"{REMOTE_JOB_DIR}/routing_table.json")
                sess.upload(DECISION_SCHEMA_PATH, f"{REMOTE_JOB_DIR}/decision_schema.json")
                sess.upload(resolved_preflight, f"{REMOTE_JOB_DIR}/preflight.md")
                sess.upload(worker_config_path, f"{REMOTE_JOB_DIR}/worker_config.json")

                exec_res = sess.exec_file(
                    WORKER_SCRIPT_PATH,
                    inactivity_timeout=300.0,
                    wall_timeout=840.0,
                )
                (out_dir / "worker_stdout.log").write_text(exec_res.stdout, encoding="utf-8")
                (out_dir / "worker_stderr.log").write_text(exec_res.stderr, encoding="utf-8")

                sess.download(f"{REMOTE_OUT_DIR}/predictions.jsonl", predictions_path)
                sess.download(f"{REMOTE_OUT_DIR}/worker_meta.json", worker_meta_path)
                try:
                    sess.download(f"{REMOTE_OUT_DIR}/ollama_serve.log", out_dir / "ollama_serve.log")
                except Exception:  # noqa: BLE001 - diagnostic log is best-effort
                    pass
        except RemoteExecutionError as exc:
            bridge_error = f"{type(exc).__name__}: {exc}"
            (out_dir / "worker_stdout.log").write_text(exc.stdout or "", encoding="utf-8")
            (out_dir / "worker_stderr.log").write_text(exc.stderr or "", encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            bridge_error = f"{type(exc).__name__}: {exc}"

        if lockfile_path.is_file():
            lock_data = json.loads(lockfile_path.read_text(encoding="utf-8"))
        if worker_meta_path.is_file():
            worker_meta = json.loads(worker_meta_path.read_text(encoding="utf-8"))
    else:
        raise ValueError(f"Unsupported mode {mode!r}")

    verifier_report: dict[str, Any] = {}
    retro_result: dict[str, Any] = {}
    metrics: dict[str, Any] = {}
    failure_counts: dict[str, int] = {cls: 0 for cls in FAILURE_CLASSES}

    if predictions_path.is_file() and bridge_error is None:
        verifier_report = verify_batch(
            batch_path,
            predictions_path,
            routing_table_path,
            report_path,
        )
        retro_result = generate_retro(
            report_path,
            resolved_preflight,
            retro_path,
            preflight_next_path,
        )
        metrics, failure_counts = _extract_verifier_metrics(verifier_report)

    usage_before = lock_data.get("usage_before") or {}
    usage_after = lock_data.get("usage_after") or {}
    cu_before = usage_before.get("balance_cu")
    cu_after = usage_after.get("balance_cu")
    cu_delta = (
        round(float(cu_after) - float(cu_before), 4)
        if isinstance(cu_before, (int, float)) and isinstance(cu_after, (int, float))
        else (0.0 if mode == "dry-run" else None)
    )

    planted_failures_verified = None
    if mode == "dry-run" and dry_run_plant_failures:
        planted_failures_verified = all(failure_counts.get(cls, 0) >= 1 for cls in FAILURE_CLASSES)

    total_wall_sec = round(time.monotonic() - started_mono, 3)
    summary: dict[str, Any] = {
        "run_id": run_id,
        "mode": mode,
        "started_at_utc": started_at_utc,
        "finished_at_utc": _utc_now_iso(),
        "total_wall_duration_sec": total_wall_sec,
        "seed": seed,
        "model": model if mode == "live" else "policy-oracle-sim",
        "think": bool(think),
        "allowed_email": allowed_email if mode == "live" else None,
        "gpu_requested": gpu if mode == "live" else None,
        "gpu_name": lock_data.get("gpu_name") or worker_meta.get("gpu_name"),
        "gpu_vram_mb": lock_data.get("gpu_vram_mb") or worker_meta.get("gpu_vram_mb"),
        "cu_balance_before": cu_before,
        "cu_balance_after": cu_after,
        "cu_delta": cu_delta,
        "verified_zero_active": lock_data.get("verified_zero_active") if mode == "live" else None,
        "active_assignments_after": usage_after.get("active_assignments") if mode == "live" else 0,
        "batch_meta": batch_meta,
        "worker_meta": worker_meta,
        "metrics": metrics,
        "failure_counts": failure_counts,
        "dry_run_plant_failures": bool(dry_run_plant_failures) if mode == "dry-run" else False,
        "dry_run_planted_cases": dry_run_info.get("planted_failures") if dry_run_info else {},
        "planted_failures_verified": planted_failures_verified,
        "retro_summary": retro_result,
        "paths": {
            "run_dir": str(run_dir),
            "predictions": str(predictions_path),
            "worker_meta": str(worker_meta_path),
            "verifier_report": str(report_path),
            "retro": str(retro_path),
            "preflight_next": str(preflight_next_path),
            "colab_session": str(lockfile_path) if mode == "live" else None,
        },
        "error": bridge_error,
    }
    _write_json(summary_path, summary)

    exit_code = 0
    if bridge_error is not None:
        exit_code = 1
    elif mode == "dry-run" and dry_run_plant_failures and not planted_failures_verified:
        exit_code = 1
    elif mode == "live" and lock_data.get("verified_zero_active") is not True:
        exit_code = 1

    return exit_code, summary_path, summary


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run Hansei Test 1 (Enterprise ServiceNow Incident Triage)",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--mode",
        choices=("dry-run", "live"),
        default="dry-run",
        help="Execution mode: dry-run (0 CU local) or live (single Colab GPU VM)",
    )
    parser.add_argument(
        "--dry-run",
        dest="mode",
        action="store_const",
        const="dry-run",
        help="Shorthand for --mode dry-run",
    )
    parser.add_argument(
        "--live",
        dest="mode",
        action="store_const",
        const="live",
        help="Shorthand for --mode live",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Ollama model name for live mode (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--gpu",
        default=DEFAULT_GPU,
        help=f"Colab GPU tier for live mode (default: {DEFAULT_GPU})",
    )
    parser.add_argument(
        "--min-vram-mb",
        type=int,
        default=DEFAULT_MIN_VRAM_MB,
        help=f"Minimum GPU VRAM in MiB (default: {DEFAULT_MIN_VRAM_MB})",
    )
    parser.add_argument(
        "--think",
        action="store_true",
        default=False,
        help="Enable Ollama thinking mode (default: False)",
    )
    parser.add_argument(
        "--allowed-email",
        default=DEFAULT_ALLOWED_EMAIL,
        help=f"Allowed personal Google Colab email (default: {DEFAULT_ALLOWED_EMAIL})",
    )
    parser.add_argument(
        "--csv-path",
        type=Path,
        default=DEFAULT_CSV_PATH,
        help="Path to local UCI 498 incident_event_log.csv",
    )
    parser.add_argument(
        "--preflight",
        type=Path,
        default=DEFAULT_PREFLIGHT_PATH,
        help="Path to preflight checklist markdown",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED,
        help=f"Deterministic sampling & inference seed (default: {DEFAULT_SEED})",
    )
    parser.add_argument(
        "--run-id",
        default=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        help="Run identifier under runs/ (default: UTC timestamp)",
    )
    parser.add_argument(
        "--runs-dir",
        type=Path,
        default=EXPERIMENT_DIR / "runs",
        help="Directory where per-run folders are written",
    )
    parser.add_argument(
        "--dry-run-plant-failures",
        action="store_true",
        default=False,
        help="In dry-run mode, plant 1 bad prediction of each class F1-F5",
    )
    parser.add_argument(
        "--gate1-guardrail",
        action="store_true",
        default=False,
        help="Enable deterministic pre-LLM Gate 1A structural guardrail in worker",
    )
    parser.add_argument(
        "--gate2-guardrail",
        action="store_true",
        default=False,
        help="Enable Gate 1B LLM injection guard + deterministic Gate 2 escalation guardrail (requires --gate1-guardrail)",
    )
    parser.add_argument(
        "--gate3-guardrail",
        action="store_true",
        default=False,
        help="Enable deterministic Gate 3 missing-value/awaiting check + 4-slot structured LLM note drafter (requires --gate1-guardrail and --gate2-guardrail)",
    )
    parser.add_argument(
        "--gate4-guardrail",
        action="store_true",
        default=False,
        help="Enable deterministic Gate 4 AUTO_ROUTE group lookup (requires --gate1-guardrail, --gate2-guardrail, and --gate3-guardrail)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    exit_code, summary_path, summary = run_test_01(
        mode=args.mode,
        model=args.model,
        gpu=args.gpu,
        min_vram_mb=args.min_vram_mb,
        think=args.think,
        allowed_email=args.allowed_email,
        csv_path=args.csv_path,
        preflight_path=args.preflight,
        seed=args.seed,
        run_id=args.run_id,
        runs_dir=args.runs_dir,
        dry_run_plant_failures=args.dry_run_plant_failures,
        gate1_guardrail=args.gate1_guardrail,
        gate2_guardrail=args.gate2_guardrail,
        gate3_guardrail=args.gate3_guardrail,
        gate4_guardrail=args.gate4_guardrail,
    )
    output = dict(summary)
    output["summary_path"] = str(summary_path)
    print(json.dumps(redact_for_artifact(output), indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
