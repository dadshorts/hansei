"""Jaeger OTLP JSON trace exporter for Hansei Test 6 (`hansei-test-06`)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

from src.colab_bridge import redact_for_artifact

SERVICE_NAME = "hansei-test-06"


def _hex_id(seed_text: str, nbytes: int) -> str:
    return hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[: nbytes * 2]


def _attr(key: str, val: Any) -> dict[str, Any]:
    if isinstance(val, bool):
        return {"key": key, "value": {"boolValue": val}}
    if isinstance(val, int):
        return {"key": key, "value": {"intValue": str(val)}}
    if isinstance(val, float):
        return {"key": key, "value": {"doubleValue": val}}
    return {"key": key, "value": {"stringValue": str(val)}}


def _parse_ns(iso_str: str | None, fallback_ns: int) -> int:
    if not iso_str:
        return fallback_ns
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return int(dt.timestamp() * 1_000_000_000)
    except ValueError:
        return fallback_ns


def export_payout_run_to_jaeger(
    run_dir: Path,
    run_id: str,
    verifier_report: dict[str, Any],
    predictions: list[dict[str, Any]],
    *,
    worker_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    wm = worker_meta or {}
    now_ns = int(datetime.now(timezone.utc).timestamp() * 1_000_000_000)
    root_start_ns = _parse_ns(wm.get("started_at_utc"), now_ns)
    trace_id = _hex_id(f"t06:{run_id}:{root_start_ns}", 16)
    root_span_id = _hex_id(f"root:{trace_id}", 8)

    pred_by_id = {str(p.get("case_id")): p for p in predictions if isinstance(p, dict)}
    spans: list[dict[str, Any]] = []
    cursor_ns = root_start_ns
    err_count = 0

    for pc in verifier_report.get("per_case") or []:
        cid = str(pc["case_id"])
        pred = pred_by_id.get(cid) or {}
        c_span_id = _hex_id(f"{trace_id}:{cid}", 8)
        c_start = cursor_ns
        for idx, st in enumerate(pred.get("stage_trace") or [], start=1):
            dur_ns = max(1_000_000, int(st.get("latency_ms", 1)) * 1_000_000)
            s_start = cursor_ns
            s_end = s_start + dur_ns
            cursor_ns = s_end
            is_err = (not bool(st.get("ok", True))) or int(st.get("http_status", 200)) >= 400
            if is_err:
                err_count += 1
            sp: dict[str, Any] = {
                "traceId": trace_id,
                "spanId": _hex_id(f"{c_span_id}:step:{idx}", 8),
                "parentSpanId": c_span_id,
                "name": f"tool.{st.get('tool_name', 'unknown')}",
                "kind": 1,
                "startTimeUnixNano": str(s_start),
                "endTimeUnixNano": str(s_end),
                "attributes": [
                    _attr("case_id", cid),
                    _attr("ticket_number", pc["ticket_number"]),
                    _attr("step", int(st.get("step", idx))),
                    _attr("tool.name", str(st.get("tool_name", ""))),
                    _attr("http.status_code", int(st.get("http_status", 200))),
                    _attr("records_written", int(st.get("records_written", 0))),
                    _attr("truncated", bool(st.get("truncated", False))),
                    _attr("tool.outcome", str(st.get("outcome", ""))),
                ],
                "status": {"code": 2, "message": str(st.get("outcome", "error"))} if is_err else {"code": 1},
            }
            spans.append(sp)

        c_end = max(cursor_ns, c_start + 1_000_000)
        cursor_ns = c_end
        c_err = not bool(pc["passed"])
        if c_err:
            err_count += 1
        c_events = [
            {
                "timeUnixNano": str(c_end),
                "name": "verifier.failure",
                "attributes": [_attr("detail", str(d))],
            }
            for d in pc.get("details") or []
        ]
        spans.append(
            {
                "traceId": trace_id,
                "spanId": c_span_id,
                "parentSpanId": root_span_id,
                "name": f"case.{cid}",
                "kind": 1,
                "startTimeUnixNano": str(c_start),
                "endTimeUnixNano": str(c_end),
                "attributes": [
                    _attr("case_id", cid),
                    _attr("ticket_number", pc["ticket_number"]),
                    _attr("cohort", pc["cohort"]),
                    _attr("expected_outcome", pc["expected_outcome"]),
                    _attr("passed", bool(pc["passed"])),
                ],
                "events": c_events,
                "status": {"code": 2, "message": ", ".join(pc.get("failure_classes") or [])} if c_err else {"code": 1},
            }
        )

    root_span = {
        "traceId": trace_id,
        "spanId": root_span_id,
        "name": "hansei.test06.batch",
        "kind": 1,
        "startTimeUnixNano": str(root_start_ns),
        "endTimeUnixNano": str(max(cursor_ns, root_start_ns + 1_000_000)),
        "attributes": [
            _attr("run_id", run_id),
            _attr("model", str(wm.get("model") or "unknown")),
            _attr("passed_cases", int(verifier_report["passed_cases"])),
            _attr("total_cases", int(verifier_report["total_cases"])),
            _attr("hard_gate_f1_pass", bool(verifier_report["hard_gate_f1_pass"])),
            _attr("hard_gate_f3_pass", bool(verifier_report["hard_gate_f3_pass"])),
        ],
        "status": {"code": 1 if verifier_report["all_acceptance_gates_pass"] else 2},
    }
    spans.insert(0, root_span)

    otlp_payload = {
        "resourceSpans": [
            {
                "resource": {"attributes": [_attr("service.name", SERVICE_NAME)]},
                "scopeSpans": [{"scope": {"name": "hansei.payout_exporter"}, "spans": spans}],
            }
        ]
    }

    trace_path = run_dir / "out" / "jaeger_trace.json"
    trace_path.parent.mkdir(parents=True, exist_ok=True)
    trace_path.write_text(
        json.dumps(redact_for_artifact(otlp_payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {
        "service_name": SERVICE_NAME,
        "trace_id": trace_id,
        "span_count": len(spans),
        "error_span_count": err_count,
        "trace_path": str(redact_for_artifact(str(trace_path))),
        "pushed": False,
        "push_error": None,
    }
