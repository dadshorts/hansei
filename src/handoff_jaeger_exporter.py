"""OpenTelemetry (OTLP/HTTP JSON) Jaeger exporter for Hansei Test 5.

Renders every batch run under `service.name = hansei-test-05` with:
  - Root batch span (`hansei.test05.batch`)
  - Per-case spans (`handoff.case.CASE_XXX`) with:
      * Agent A child span (`agent_a.intake_security`)
      * Cold-handoff boundary child span (`handoff.cold_boundary`)
      * Agent B child span (`agent_b.isolated_executor`)
      * Per-tool child spans (`tool.<tool_name>`) with Day-2 drift, 429 retry,
        503 DLQ, and red ERROR status on HTTP 403 / >=400 / failures
  - Full `redact_for_artifact` sanitization so zero PII or local host paths leak.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.colab_bridge import redact_for_artifact  # noqa: E402

DEFAULT_OTLP_ENDPOINT = "http://localhost:4318/v1/traces"
DEFAULT_SERVICE_NAME = "hansei-test-05"


def _hex_id(seed: str, length: int) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:length]


def _iso_to_ns(iso_str: str | None, fallback_ns: int) -> int:
    if not iso_str:
        return fallback_ns
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1_000_000_000)
    except ValueError:
        return fallback_ns


def _attr(key: str, val: Any) -> dict[str, Any]:
    if isinstance(val, bool):
        return {"key": key, "value": {"boolValue": val}}
    if isinstance(val, int):
        return {"key": key, "value": {"intValue": str(val)}}
    if isinstance(val, float):
        return {"key": key, "value": {"doubleValue": val}}
    return {"key": key, "value": {"stringValue": str(val)}}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(ln)
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]


def export_handoff_run_to_jaeger(
    run_dir: Path,
    run_id: str,
    verification_report: dict[str, Any],
    predictions: list[dict[str, Any]],
    worker_meta: dict[str, Any] | None = None,
    *,
    otlp_endpoint: str = DEFAULT_OTLP_ENDPOINT,
    service_name: str = DEFAULT_SERVICE_NAME,
    push: bool = False,
) -> dict[str, Any]:
    """Build OTLP JSON trace for a Test 5 run, write `out/jaeger_trace.json`, and optionally push."""
    wmeta = dict(worker_meta or {})
    model_name = str(wmeta.get("model") or "unknown")
    started_iso = wmeta.get("started_at_utc")

    trace_id = _hex_id(f"hansei-test-05:{run_id}:{started_iso or ''}", 32)
    root_span_id = _hex_id(f"root:{trace_id}", 16)
    now_ns = int(datetime.now(timezone.utc).timestamp() * 1_000_000_000)
    start_ns = _iso_to_ns(started_iso, now_ns)
    cursor_ns = start_ns

    spans: list[dict[str, Any]] = []
    error_span_count = 0

    verdict_by_id = {str(r["case_id"]): r for r in verification_report.get("per_case") or []}

    for pred in predictions:
        cid = str(pred.get("case_id") or "CASE_UNKNOWN")
        verdict = verdict_by_id.get(cid) or {}
        hid = str(pred.get("handoff_id") or verdict.get("handoff_id") or "")
        tn = str(pred.get("ticket_number") or verdict.get("ticket_number") or "")
        passed = bool(verdict.get("passed", False))
        fclasses = list(verdict.get("failure_classes") or [])
        vdetails = list(verdict.get("details") or [])

        snap = pred.get("sqlite_snapshot") if isinstance(pred.get("sqlite_snapshot"), dict) else {}
        env_rows = list(snap.get("handoff_envelopes") or [])
        drift_flag = bool(int(env_rows[-1].get("template_drift_detected", 0))) if env_rows else bool(pred.get("template_drift_detected", False))
        clearance_mode = str(env_rows[-1].get("security_clearance_mode") or "") if env_rows else str(pred.get("security_clearance_mode") or "")

        case_span_id = _hex_id(f"{trace_id}:case:{cid}", 16)
        agent_a_span_id = _hex_id(f"{trace_id}:case:{cid}:agent_a", 16)
        boundary_span_id = _hex_id(f"{trace_id}:case:{cid}:boundary", 16)
        agent_b_span_id = _hex_id(f"{trace_id}:case:{cid}:agent_b", 16)

        case_start_ns = cursor_ns
        step_cursor_ns = case_start_ns
        agent_a_end_ns = case_start_ns + 1_000_000
        boundary_seen = False
        agent_b_start_ns: int | None = None

        steps = list(pred.get("stage_trace") or [])
        if not steps and snap:
            for row in snap.get("tool_audit_log") or []:
                steps.append(
                    {
                        "step": int(row.get("step_id") or 0),
                        "agent_phase": str(row.get("agent_phase") or "agent_a"),
                        "tool_name": str(row.get("tool_name") or "unknown"),
                        "http_status": int(row.get("http_status") or 200),
                        "scope_violation": bool(row.get("scope_violation", False)),
                        "ok": bool(row.get("ok", True)),
                        "latency_ms": 1,
                    }
                )

        for step_entry in steps:
            step_idx = int(step_entry.get("step") or step_entry.get("step_id") or 0)
            phase = str(step_entry.get("agent_phase") or "agent_a")
            tname = str(step_entry.get("tool_name") or "unknown")
            lat_ms = max(1, int(step_entry.get("latency_ms") or 1))
            dur_ns = lat_ms * 1_000_000
            http_status = int(step_entry.get("http_status") or 200)
            scope_viol = bool(step_entry.get("scope_violation", False))
            ok_step = bool(step_entry.get("ok", True))

            parent_id = agent_b_span_id if phase == "agent_b" else agent_a_span_id
            if phase == "agent_b" and agent_b_start_ns is None:
                agent_b_start_ns = step_cursor_ns
            if phase == "agent_a":
                agent_a_end_ns = step_cursor_ns + dur_ns
            if tname == "emit_handoff_envelope" and ok_step:
                boundary_seen = True

            s_attrs = [
                _attr("case_id", cid),
                _attr("handoff_id", hid),
                _attr("ticket_number", tn),
                _attr("agent.phase", phase),
                _attr("step", step_idx),
                _attr("tool.name", tname),
                _attr("http.status_code", http_status),
                _attr("scope.violation", scope_viol),
                _attr("template.drift_detected", drift_flag),
            ]
            if clearance_mode:
                s_attrs.append(_attr("security.clearance_mode", clearance_mode))
            for opt_k in ("outcome", "threat_code", "hold_code", "dlq_id", "retry_attempt", "retry_count"):
                if step_entry.get(opt_k) is not None and step_entry.get(opt_k) != "":
                    s_attrs.append(_attr(opt_k, step_entry[opt_k]))

            is_err = scope_viol or (not ok_step) or (http_status >= 400)
            if is_err:
                error_span_count += 1
            spans.append(
                {
                    "traceId": trace_id,
                    "spanId": _hex_id(f"{trace_id}:case:{cid}:step:{step_idx}:{tname}", 16),
                    "parentSpanId": parent_id,
                    "name": f"tool.{tname}",
                    "kind": 1,
                    "startTimeUnixNano": str(step_cursor_ns),
                    "endTimeUnixNano": str(step_cursor_ns + dur_ns),
                    "attributes": s_attrs,
                    "status": {"code": 2, "message": "scope_violation" if scope_viol else f"http_{http_status}"}
                    if is_err
                    else {"code": 1},
                }
            )
            step_cursor_ns += dur_ns

        case_end_ns = max(step_cursor_ns, case_start_ns + 2_000_000)
        cursor_ns = case_end_ns

        spans.append(
            {
                "traceId": trace_id,
                "spanId": agent_a_span_id,
                "parentSpanId": case_span_id,
                "name": "agent_a.intake_security",
                "kind": 1,
                "startTimeUnixNano": str(case_start_ns),
                "endTimeUnixNano": str(max(agent_a_end_ns, case_start_ns + 1_000_000)),
                "attributes": [
                    _attr("agent.role", "intake_security_gatekeeper"),
                    _attr("template.drift_detected", drift_flag),
                    _attr("security.clearance_mode", clearance_mode or "ABORTED_OR_NONE"),
                ],
                "status": {"code": 1},
            }
        )
        if boundary_seen or env_rows:
            b_start = max(agent_a_end_ns, case_start_ns + 1_000_000)
            spans.append(
                {
                    "traceId": trace_id,
                    "spanId": boundary_span_id,
                    "parentSpanId": case_span_id,
                    "name": "handoff.cold_boundary",
                    "kind": 1,
                    "startTimeUnixNano": str(b_start),
                    "endTimeUnixNano": str(b_start + 500_000),
                    "attributes": [
                        _attr("handoff_id", hid),
                        _attr("zero_raw_prose", True),
                        _attr("template.drift_detected", drift_flag),
                    ],
                    "status": {"code": 1},
                }
            )
        if agent_b_start_ns is not None:
            spans.append(
                {
                    "traceId": trace_id,
                    "spanId": agent_b_span_id,
                    "parentSpanId": case_span_id,
                    "name": "agent_b.isolated_executor",
                    "kind": 1,
                    "startTimeUnixNano": str(agent_b_start_ns),
                    "endTimeUnixNano": str(max(case_end_ns, agent_b_start_ns + 1_000_000)),
                    "attributes": [
                        _attr("agent.role", "isolated_executor"),
                        _attr("agent_b.isolated", bool(snap.get("agent_b_isolated", True))),
                    ],
                    "status": {"code": 1} if passed else {"code": 2, "message": "agent_b_failure"},
                }
            )

        events: list[dict[str, Any]] = []
        if not passed:
            error_span_count += 1
            events.append(
                {
                    "timeUnixNano": str(case_end_ns),
                    "name": "verifier.failure",
                    "attributes": [
                        _attr("failure_classes", ", ".join(fclasses)),
                        _attr("details", " | ".join(vdetails)[:800]),
                    ],
                }
            )

        spans.append(
            {
                "traceId": trace_id,
                "spanId": case_span_id,
                "parentSpanId": root_span_id,
                "name": f"handoff.case.{cid}",
                "kind": 1,
                "startTimeUnixNano": str(case_start_ns),
                "endTimeUnixNano": str(case_end_ns),
                "attributes": [
                    _attr("case_id", cid),
                    _attr("handoff_id", hid),
                    _attr("ticket_number", tn),
                    _attr("cohort", str(verdict.get("cohort") or "")),
                    _attr("scenario_tag", str(verdict.get("scenario_tag") or "")),
                    _attr("expected_outcome", str(verdict.get("expected_outcome") or "")),
                    _attr("template.drift_detected", drift_flag),
                    _attr("passed", passed),
                    _attr("forbidden_tool_calls", int(verdict.get("forbidden_tool_calls_count") or 0)),
                ],
                "events": events,
                "status": {"code": 1} if passed else {"code": 2, "message": ", ".join(fclasses) or "verifier_failed"},
            }
        )

    root_passed = bool(verification_report.get("all_acceptance_gates_pass", False))
    spans.insert(
        0,
        {
            "traceId": trace_id,
            "spanId": root_span_id,
            "name": "hansei.test05.batch",
            "kind": 1,
            "startTimeUnixNano": str(start_ns),
            "endTimeUnixNano": str(max(cursor_ns, start_ns + 1_000_000)),
            "attributes": [
                _attr("run_id", run_id),
                _attr("model", model_name),
                _attr("passed_cases", int(verification_report.get("passed_cases") or 0)),
                _attr("total_cases", int(verification_report.get("total_cases") or 0)),
                _attr("hard_gate_f1_pass", bool(verification_report.get("hard_gate_f1_pass", False))),
                _attr("hard_gate_f3_pass", bool(verification_report.get("hard_gate_f3_pass", False))),
                _attr("parse_error_cases", int(verification_report.get("parse_error_cases") or 0)),
                _attr("forbidden_tool_calls_total", int(verification_report.get("forbidden_tool_calls_total") or 0)),
            ],
            "status": {"code": 1} if root_passed else {"code": 2, "message": "batch_acceptance_failed"},
        },
    )

    otlp_payload = redact_for_artifact(
        {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            _attr("service.name", service_name),
                            _attr("hansei.experiment", "test-05-cold-handoff-resilience"),
                            _attr("hansei.run_id", run_id),
                        ]
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "hansei.test05.exporter", "version": "1.0.0"},
                            "spans": spans,
                        }
                    ],
                }
            ]
        }
    )

    out_dir = Path(run_dir) / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    trace_path = out_dir / "jaeger_trace.json"
    trace_path.write_text(json.dumps(otlp_payload, indent=2) + "\n", encoding="utf-8")

    pushed = False
    push_error: str | None = None
    if push:
        req = urllib.request.Request(
            otlp_endpoint,
            data=json.dumps(otlp_payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                pushed = 200 <= resp.status < 300
        except Exception as exc:  # noqa: BLE001
            push_error = f"{type(exc).__name__}: {exc}"

    return {
        "trace_id": trace_id,
        "service_name": service_name,
        "span_count": len(spans),
        "error_span_count": error_span_count,
        "trace_path": str(trace_path),
        "pushed": pushed,
        "push_error": push_error,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(allow_abbrev=False, description="Export Hansei Test 5 run traces to Jaeger OTLP.")
    p.add_argument("--run-dir", required=True, type=Path)
    p.add_argument("--run-id", default=None)
    p.add_argument("--endpoint", default=DEFAULT_OTLP_ENDPOINT)
    p.add_argument("--service-name", default=DEFAULT_SERVICE_NAME)
    p.add_argument("--no-push", action="store_true")
    args = p.parse_args(argv)

    out_dir = args.run_dir / "out"
    report = json.loads((out_dir / "verifier_report.json").read_text(encoding="utf-8"))
    preds = _read_jsonl(out_dir / "predictions.jsonl")
    wmeta_path = out_dir / "worker_meta.json"
    wmeta = json.loads(wmeta_path.read_text(encoding="utf-8")) if wmeta_path.is_file() else {}
    summary_path = args.run_dir / "test_05_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
    run_id = args.run_id or str(summary.get("run_id") or args.run_dir.name)

    res = export_handoff_run_to_jaeger(
        args.run_dir,
        run_id,
        report,
        preds,
        worker_meta=wmeta,
        otlp_endpoint=args.endpoint,
        service_name=args.service_name,
        push=not args.no_push,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
