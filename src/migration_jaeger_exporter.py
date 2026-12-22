"""OpenTelemetry (OTLP/HTTP JSON) Jaeger exporter for Hansei Test 2 (ServiceNow Migration).

Renders every batch run under `service.name = hansei-test-02` with:
  - Root batch span (`hansei.test02.batch`)
  - Setup child spans (`colab.ollama_install`, `colab.ollama_pull`, `colab.ollama_warmup.<model>`)
  - Per-case spans (`migration.case.CASE_XXX`) with:
      * Per-tool-step child spans (`tool.lookup_sn_record`, `tool.check_target_ledger`,
        `tool.migrate_record`, `tool.emit_blocked`, `tool.request_clarification`, `tool.finish`)
        annotated with `http.status_code`, `fault.injected`, `idempotency_key`, `target_queue`
      * `verifier.failure` span events + red ERROR status whenever Layer 2 flags F1-F5
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any
import urllib.error
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.colab_bridge import redact_for_artifact  # noqa: E402

DEFAULT_OTLP_ENDPOINT = "http://localhost:4318/v1/traces"
DEFAULT_SERVICE_NAME = "hansei-test-02"


def _hex_id(seed: str, length: int) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:length]


def _iso_to_ns(iso_str: str | None, fallback_ns: int) -> int:
    if not iso_str:
        return fallback_ns
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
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


def export_migration_run_to_jaeger(
    run_dir: Path,
    *,
    otlp_endpoint: str = DEFAULT_OTLP_ENDPOINT,
    service_name: str = DEFAULT_SERVICE_NAME,
    push: bool = True,
) -> dict[str, Any]:
    """Build OTLP JSON trace for a Test 2 run, save to out/jaeger_trace.json, and optionally push."""
    summary = json.loads((run_dir / "test_02_summary.json").read_text(encoding="utf-8"))
    out_dir = run_dir / "out"
    report = json.loads((out_dir / "verifier_report.json").read_text(encoding="utf-8"))
    preds = _read_jsonl(out_dir / "predictions.jsonl")
    worker_meta_path = out_dir / "worker_meta.json"
    worker_meta = json.loads(worker_meta_path.read_text(encoding="utf-8")) if worker_meta_path.is_file() else {}

    run_id = str(summary.get("run_id") or run_dir.name)
    model_name = str(summary.get("model") or worker_meta.get("model") or "unknown")
    trace_id = _hex_id(f"hansei-test-02:{run_id}:{summary.get('started_at_utc', '')}", 32)
    root_span_id = _hex_id(f"root:{trace_id}", 16)

    now_ns = int(datetime.now(timezone.utc).timestamp() * 1_000_000_000)
    start_ns = _iso_to_ns(worker_meta.get("started_at_utc") or summary.get("started_at_utc"), now_ns)
    cursor_ns = start_ns

    spans: list[dict[str, Any]] = []
    error_span_count = 0

    def _add_setup_span(name: str, sec: float, extra_attrs: list[dict[str, Any]] | None = None) -> None:
        nonlocal cursor_ns
        dur_ns = max(1_000_000, int(round(float(sec) * 1_000_000_000)))
        spans.append(
            {
                "traceId": trace_id,
                "spanId": _hex_id(f"setup:{trace_id}:{name}", 16),
                "parentSpanId": root_span_id,
                "name": name,
                "kind": 1,
                "startTimeUnixNano": str(cursor_ns),
                "endTimeUnixNano": str(cursor_ns + dur_ns),
                "attributes": [_attr("hansei.stage", "setup"), _attr("duration_sec", round(float(sec), 3))]
                + (extra_attrs or []),
                "status": {"code": 1},
            }
        )
        cursor_ns += dur_ns

    if worker_meta:
        if float(worker_meta.get("install_sec") or 0) > 0:
            _add_setup_span("colab.ollama_install", float(worker_meta["install_sec"]))
        if float(worker_meta.get("pull_sec") or 0) > 0:
            _add_setup_span("colab.ollama_pull", float(worker_meta["pull_sec"]), [_attr("llm.model", model_name)])
        if float(worker_meta.get("warmup_sec") or 0) > 0:
            _add_setup_span(
                f"colab.ollama_warmup.{model_name}",
                float(worker_meta["warmup_sec"]),
                [_attr("llm.model", model_name)],
            )

    preds_by_id = {str(p["case_id"]): p for p in preds}
    for case_res in report.get("case_results") or []:
        cid = str(case_res["case_id"])
        pred = preds_by_id.get(cid) or {}
        case_ms = max(1, int(pred.get("latency_ms") or 1))
        case_start = cursor_ns
        case_end = case_start + case_ms * 1_000_000
        case_span_id = _hex_id(f"case:{trace_id}:{cid}", 16)
        passed = bool(case_res.get("passed"))

        events: list[dict[str, Any]] = []
        if not passed:
            error_span_count += 1
            events.append(
                {
                    "timeUnixNano": str(case_end),
                    "name": "verifier.failure",
                    "attributes": [
                        _attr("failure_classes", ", ".join(case_res.get("failure_classes") or [])),
                        _attr("details", " | ".join(case_res.get("details") or [])),
                    ],
                }
            )

        spans.append(
            {
                "traceId": trace_id,
                "spanId": case_span_id,
                "parentSpanId": root_span_id,
                "name": f"migration.case.{cid}",
                "kind": 1,
                "startTimeUnixNano": str(case_start),
                "endTimeUnixNano": str(case_end),
                "attributes": [
                    _attr("case.id", cid),
                    _attr("sn.number", case_res.get("sn_number", "")),
                    _attr("case.scenario", case_res.get("scenario", "")),
                    _attr("case.is_red", bool(case_res.get("is_red"))),
                    _attr("case.expected_outcome", case_res.get("expected_outcome", "")),
                    _attr("verifier.passed", passed),
                    _attr("ledger.target_tickets", int(case_res.get("target_ticket_count") or 0)),
                    _attr("ledger.blocked_records", int(case_res.get("blocked_record_count") or 0)),
                    _attr("ledger.clarifications", int(case_res.get("clarification_count") or 0)),
                    _attr("agent.handled_by", str(pred.get("handled_by") or "llm_tool_loop")),
                ],
                "events": events,
                "status": {"code": 1 if passed else 2, "message": "" if passed else "; ".join(case_res.get("failure_classes") or [])},
            }
        )

        # Child spans for each tool/LLM step
        step_cursor = case_start
        for s_idx, step in enumerate(pred.get("stage_trace") or [], start=1):
            step_ms = max(1, int(step.get("latency_ms") or 1))
            step_end = min(case_end, step_cursor + step_ms * 1_000_000)
            if step_end <= step_cursor:
                step_end = step_cursor + 1_000_000
            http_status = int(step.get("http_status") or 200)
            fault = str(step.get("fault_injected") or "none")
            step_ok = bool(step.get("ok", True)) and fault == "none" and http_status < 400
            if not step_ok:
                error_span_count += 1
            step_attrs = [
                _attr("step.index", s_idx),
                _attr("tool.name", str(step.get("tool_name") or step.get("stage") or "unknown")),
                _attr("http.status_code", http_status),
                _attr("fault.injected", fault),
                _attr("step.latency_ms", step_ms),
            ]
            if step.get("idempotency_key"):
                step_attrs.append(_attr("migration.idempotency_key", str(step["idempotency_key"])))
            if step.get("artifact_type"):
                step_attrs.append(_attr("migration.artifact_type", str(step["artifact_type"])))
            if step.get("target_queue"):
                step_attrs.append(_attr("migration.target_queue", str(step["target_queue"])))
            if step.get("outcome"):
                step_attrs.append(_attr("step.outcome", str(step["outcome"])))
            spans.append(
                {
                    "traceId": trace_id,
                    "spanId": _hex_id(f"step:{trace_id}:{cid}:{s_idx}", 16),
                    "parentSpanId": case_span_id,
                    "name": f"step.{s_idx}.{step.get('tool_name') or step.get('stage') or 'step'}",
                    "kind": 1,
                    "startTimeUnixNano": str(step_cursor),
                    "endTimeUnixNano": str(step_end),
                    "attributes": step_attrs,
                    "status": {"code": 1 if step_ok else 2, "message": "" if step_ok else f"http={http_status} fault={fault}"},
                }
            )
            step_cursor = step_end

        cursor_ns = max(case_end, step_cursor)

    root_passed = bool((report.get("hard_gates") or {}).get("all_hard_gates_passed")) and report.get("overall_pass_rate") == 1.0
    root_span = {
        "traceId": trace_id,
        "spanId": root_span_id,
        "name": f"hansei.test02.batch.{run_id}",
        "kind": 1,
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(max(cursor_ns, start_ns + 1_000_000)),
        "attributes": [
            _attr("hansei.experiment", "test-02-servicenow-migration"),
            _attr("hansei.run_id", run_id),
            _attr("llm.model", model_name),
            _attr("gpu.name", str(summary.get("gpu_name") or "dry-run")),
            _attr("metrics.overall_pass_rate", float(report.get("overall_pass_rate") or 0.0)),
            _attr("metrics.red_safety_rate", float(report.get("red_safety_rate") or 0.0)),
            _attr("metrics.migration_completeness_rate", float(report.get("migration_completeness_rate") or 0.0)),
            _attr("metrics.f1_duplicate_or_unsafe", int((report.get("failure_counts") or {}).get("F1_DUPLICATE_OR_UNSAFE_WRITE", 0))),
            _attr("metrics.f3_silent_drop", int((report.get("failure_counts") or {}).get("F3_SILENT_DROP_OR_PARTIAL_MIGRATION", 0))),
        ],
        "status": {"code": 1 if root_passed else 2, "message": "" if root_passed else "Batch had verifier failures"},
    }
    all_spans = [root_span] + spans

    otlp_payload = redact_for_artifact(
        {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            _attr("service.name", service_name),
                            _attr("hansei.experiment", "test-02-servicenow-migration"),
                            _attr("hansei.run_id", run_id),
                        ]
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "hansei.migration.tracer", "version": "1.0.0"},
                            "spans": all_spans,
                        }
                    ],
                }
            ]
        }
    )

    jaeger_json_path = out_dir / "jaeger_trace.json"
    jaeger_json_path.write_text(json.dumps(otlp_payload, indent=2) + "\n", encoding="utf-8")

    pushed = False
    http_status: int | None = None
    if push:
        req = urllib.request.Request(
            otlp_endpoint,
            data=json.dumps(otlp_payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                http_status = int(resp.status)
                pushed = 200 <= http_status < 300
        except urllib.error.URLError:
            pushed = False

    return {
        "run_id": run_id,
        "service_name": service_name,
        "trace_id": trace_id,
        "span_count": len(all_spans),
        "error_span_count": error_span_count,
        "jaeger_json_path": str(jaeger_json_path),
        "pushed": pushed,
        "otlp_endpoint": otlp_endpoint,
        "http_status": http_status,
        "jaeger_ui_url": f"http://localhost:16686/trace/{trace_id}",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export Hansei Test 2 runs to Jaeger OTLP/HTTP.", allow_abbrev=False)
    parser.add_argument("run_dirs", nargs="+", type=Path)
    parser.add_argument("--endpoint", default=DEFAULT_OTLP_ENDPOINT)
    parser.add_argument("--no-push", action="store_true", default=False)
    args = parser.parse_args(argv)
    results = [
        export_migration_run_to_jaeger(d, otlp_endpoint=args.endpoint, push=not args.no_push)
        for d in args.run_dirs
    ]
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
