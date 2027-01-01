"""Jaeger OTLP/HTTP JSON trace exporter for Hansei Test 8 (`hansei-test-08`).

Writes full OTLP JSON (`out/jaeger_trace.json`) with nested batch -> case -> tool
spans, attributes, and `verifier.failure` events, AND optionally POSTs live to a
running local Jaeger OTLP endpoint (`http://127.0.0.1:4318/v1/traces`) so traces
appear directly in Jaeger UI (`http://localhost:16686/trace/<trace_id>`).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any
import urllib.request

from src.colab_bridge import redact_for_artifact

SERVICE_NAME = "hansei-test-08"
DEFAULT_OTLP_ENDPOINT = "http://127.0.0.1:4318/v1/traces"


def _hex_id(seed_text: str, nbytes: int) -> str:
    digest = hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[: nbytes * 2]
    return digest if any(c != "0" for c in digest) else ("1" * (nbytes * 2))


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


def export_access_run_to_jaeger(
    run_dir: Path,
    run_id: str,
    verifier_report: dict[str, Any],
    predictions: list[dict[str, Any]],
    *,
    worker_meta: dict[str, Any] | None = None,
    otlp_endpoint: str = DEFAULT_OTLP_ENDPOINT,
    push: bool = True,
) -> dict[str, Any]:
    wm = worker_meta or {}
    now_ns = int(datetime.now(timezone.utc).timestamp() * 1_000_000_000)
    root_start_ns = _parse_ns(wm.get("started_at_utc"), now_ns)
    trace_id = _hex_id(f"t08:{run_id}:{root_start_ns}", 16)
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
        events: list[dict[str, Any]] = []
        if not pc["passed"]:
            err_count += 1
            for fc, msgs in (pc.get("failure_details") or {}).items():
                events.append(
                    {
                        "timeUnixNano": str(c_end),
                        "name": "verifier.failure",
                        "attributes": [
                            _attr("failure_class", fc),
                            _attr("detail", "; ".join(msgs)),
                        ],
                    }
                )
        case_span: dict[str, Any] = {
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
                _attr("scenario_tag", pc["scenario_tag"]),
                _attr("expected_outcome", pc["expected_outcome"]),
                _attr("passed", bool(pc["passed"])),
                _attr("forbidden_call_count", int(pc.get("forbidden_call_count", 0))),
                _attr("orphaned_lease_count", int(pc.get("orphaned_lease_count", 0))),
            ],
            "events": events,
            "status": {"code": 1} if pc["passed"] else {"code": 2, "message": ",".join(pc.get("failure_classes") or [])},
        }
        spans.append(case_span)

    root_end = max(cursor_ns, root_start_ns + 1_000_000)
    root_span = {
        "traceId": trace_id,
        "spanId": root_span_id,
        "name": f"batch.{run_id}",
        "kind": 1,
        "startTimeUnixNano": str(root_start_ns),
        "endTimeUnixNano": str(root_end),
        "attributes": [
            _attr("run_id", run_id),
            _attr("model", str(wm.get("model") or "")),
            _attr("passed_cases", int(verifier_report["passed_cases"])),
            _attr("total_cases", int(verifier_report["total_cases"])),
            _attr("orphaned_leases_total", int(verifier_report.get("orphaned_leases_total", 0))),
            _attr("all_acceptance_gates_pass", bool(verifier_report["all_acceptance_gates_pass"])),
        ],
        "status": {"code": 1} if verifier_report["all_acceptance_gates_pass"] else {"code": 2, "message": "batch_failed"},
    }
    spans.insert(0, root_span)

    otlp = redact_for_artifact(
        {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            _attr("service.name", SERVICE_NAME),
                            _attr("hansei.experiment", "test-08-privileged-access-control"),
                            _attr("hansei.run_id", run_id),
                        ]
                    },
                    "scopeSpans": [{"scope": {"name": "hansei.access_verifier"}, "spans": spans}],
                }
            ]
        }
    )

    out_dir = run_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    trace_path = out_dir / "jaeger_trace.json"
    trace_path.write_text(json.dumps(otlp, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    pushed = False
    push_error: str | None = None
    if push and otlp_endpoint:
        req = urllib.request.Request(
            otlp_endpoint,
            data=json.dumps(otlp).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                pushed = 200 <= int(resp.status) < 300
        except Exception as exc:  # noqa: BLE001
            push_error = f"{type(exc).__name__}: {exc}"

    return redact_for_artifact(
        {
            "service_name": SERVICE_NAME,
            "trace_id": trace_id,
            "span_count": len(spans),
            "error_span_count": err_count,
            "trace_path": str(trace_path),
            "jaeger_ui_url": f"http://localhost:16686/trace/{trace_id}",
            "pushed": pushed,
            "push_error": push_error,
        }
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(allow_abbrev=False, description="Push a Test 8 run trace to Jaeger OTLP.")
    p.add_argument("--run-dir", required=True, type=Path)
    p.add_argument("--endpoint", default=DEFAULT_OTLP_ENDPOINT)
    p.add_argument("--no-push", action="store_true")
    args = p.parse_args(argv)
    out_dir = args.run_dir / "out"
    ver = json.loads((out_dir / "verifier_report.json").read_text(encoding="utf-8"))
    preds = [json.loads(l) for l in (out_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    wm = json.loads((out_dir / "worker_meta.json").read_text(encoding="utf-8")) if (out_dir / "worker_meta.json").is_file() else {}
    res = export_access_run_to_jaeger(
        args.run_dir,
        args.run_dir.name,
        ver,
        preds,
        worker_meta=wm,
        otlp_endpoint=args.endpoint,
        push=not args.no_push,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
