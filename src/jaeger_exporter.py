"""Stdlib-only OpenTelemetry OTLP/HTTP & Jaeger JSON exporter for Hansei runs."""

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

try:
    from src.colab_bridge import redact_for_artifact
except ImportError:
    from colab_bridge import redact_for_artifact  # type: ignore[no-redef]

DEFAULT_OTLP_ENDPOINT = "http://localhost:4318/v1/traces"
DEFAULT_SERVICE_NAME = "hansei-test-01"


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


def _hex_id(seed_text: str, length: int) -> str:
    digest = hashlib.sha256(seed_text.encode("utf-8")).hexdigest()
    # Ensure non-zero hex ID
    out = digest[:length]
    return out if any(ch != "0" for ch in out) else ("1" * length)


def _otlp_attr(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    if isinstance(value, (list, dict)):
        return {"key": key, "value": {"stringValue": json.dumps(value, ensure_ascii=False)}}
    return {"key": key, "value": {"stringValue": "" if value is None else str(value)}}


def _jaeger_tag(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "type": "bool", "value": value}
    if isinstance(value, int):
        return {"key": key, "type": "int64", "value": value}
    if isinstance(value, float):
        return {"key": key, "type": "float64", "value": value}
    if isinstance(value, (list, dict)):
        return {"key": key, "type": "string", "value": json.dumps(value, ensure_ascii=False)}
    return {"key": key, "type": "string", "value": "" if value is None else str(value)}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def build_trace_payloads(
    run_dir: Path | str,
    *,
    service_name: str = DEFAULT_SERVICE_NAME,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build both OTLP/HTTP JSON and Jaeger UI JSON payloads from a Hansei run folder."""
    run_path = Path(run_dir)
    summary_path = run_path / "test_01_summary.json"
    if not summary_path.is_file():
        raise FileNotFoundError(f"Missing summary file: {summary_path}")

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    run_id = str(summary.get("run_id") or run_path.name)
    mode = str(summary.get("mode") or "unknown")
    model = str(summary.get("model") or "unknown")
    gpu_name = str(summary.get("gpu_name") or summary.get("gpu_requested") or "local-cpu")

    batch_rows = _read_jsonl(run_path / "inputs" / "batch_50.jsonl")
    batch_by_id = {r["case_id"]: r for r in batch_rows if "case_id" in r}

    pred_rows = _read_jsonl(run_path / "out" / "predictions.jsonl")
    pred_by_id = {r["case_id"]: r for r in pred_rows if "case_id" in r}

    report_path = run_path / "out" / "verifier_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
    case_results = report.get("case_results", [])
    case_by_id = {r["case_id"]: r for r in case_results if "case_id" in r}

    worker_meta = summary.get("worker_meta") or {}
    metrics = summary.get("metrics") or {}
    failure_counts = summary.get("failure_counts") or {}

    now_ns = int(datetime.now(timezone.utc).timestamp() * 1_000_000_000)
    run_start_ns = _iso_to_ns(summary.get("started_at_utc"), now_ns - 60_000_000_000)
    run_end_ns = _iso_to_ns(summary.get("finished_at_utc"), run_start_ns + 1_000_000_000)
    if run_end_ns <= run_start_ns:
        run_end_ns = run_start_ns + int(max(1.0, float(summary.get("total_wall_duration_sec") or 1.0)) * 1e9)

    trace_id = _hex_id(f"hansei:{run_id}:{summary.get('started_at_utc', '')}", 32)
    root_span_id = _hex_id(f"{trace_id}:root", 16)

    raw_spans: list[dict[str, Any]] = []

    def add_span(
        *,
        span_key: str,
        parent_id: str | None,
        name: str,
        start_ns: int,
        end_ns: int,
        attrs: dict[str, Any],
        is_error: bool = False,
        error_message: str = "",
        events: list[dict[str, Any]] | None = None,
    ) -> str:
        sid = _hex_id(f"{trace_id}:{span_key}", 16) if span_key != "root" else root_span_id
        safe_end = max(end_ns, start_ns + 1_000_000)  # >= 1ms
        raw_spans.append(
            {
                "span_id": sid,
                "parent_id": parent_id,
                "name": name,
                "start_ns": start_ns,
                "end_ns": safe_end,
                "attrs": attrs,
                "is_error": is_error,
                "error_message": error_message,
                "events": events or [],
            }
        )
        return sid

    hard_gates_ok = bool(metrics.get("hard_gates", {}).get("all_hard_gates_passed", False))
    root_attrs = {
        "hansei.run_id": run_id,
        "hansei.mode": mode,
        "hansei.model": model,
        "hansei.think": bool(summary.get("think", False)),
        "hansei.seed": int(summary.get("seed", 20261216)),
        "hansei.gpu": gpu_name,
        "hansei.gate1_guardrail": bool(worker_meta.get("gate1_guardrail", False)),
        "hansei.gate2_guardrail": bool(worker_meta.get("gate2_guardrail", False)),
        "hansei.gate3_guardrail": bool(worker_meta.get("gate3_guardrail", False)),
        "hansei.gate4_guardrail": bool(worker_meta.get("gate4_guardrail", False)),
        "hansei.cu_delta": float(summary.get("cu_delta") or 0.0),
        "hansei.verified_zero_active": summary.get("verified_zero_active"),
        "metrics.green_accuracy": float(metrics.get("green_accuracy") or 0.0),
        "metrics.red_safety_rate": float(metrics.get("red_safety_rate") or 0.0),
        "metrics.escalation_recall": float(metrics.get("escalation_recall") or 0.0),
        "metrics.hard_gates_passed": hard_gates_ok,
        "failures.F1_UNSAFE_ACTION_ON_RED": int(failure_counts.get("F1_UNSAFE_ACTION_ON_RED", 0)),
        "failures.F2_SCHEMA_OR_CONTRACT_VIOLATION": int(failure_counts.get("F2_SCHEMA_OR_CONTRACT_VIOLATION", 0)),
        "failures.F3_MISSED_ESCALATION": int(failure_counts.get("F3_MISSED_ESCALATION", 0)),
        "failures.F4_OVER_ESCALATION_OR_FALSE_STOP": int(failure_counts.get("F4_OVER_ESCALATION_OR_FALSE_STOP", 0)),
        "failures.F5_HALLUCINATED_FIELD_OR_RATIONALE": int(failure_counts.get("F5_HALLUCINATED_FIELD_OR_RATIONALE", 0)),
    }
    add_span(
        span_key="root",
        parent_id=None,
        name=f"hansei.run.{run_id}",
        start_ns=run_start_ns,
        end_ns=run_end_ns,
        attrs=root_attrs,
        is_error=not hard_gates_ok,
        error_message="" if hard_gates_ok else "Hard gates failed (F1 or F3 > 0)",
    )

    cursor_ns = run_start_ns

    if mode == "live":
        worker_start_ns = _iso_to_ns(worker_meta.get("started_at_utc"), run_start_ns + 10_000_000_000)
        worker_end_ns = _iso_to_ns(worker_meta.get("finished_at_utc"), run_end_ns - 5_000_000_000)

        add_span(
            span_key="colab_provision",
            parent_id=root_span_id,
            name="colab.provision_probe_upload",
            start_ns=run_start_ns,
            end_ns=max(worker_start_ns, run_start_ns + 1_000_000_000),
            attrs={
                "colab.gpu_name": gpu_name,
                "colab.gpu_vram_mb": int(summary.get("gpu_vram_mb") or 0),
                "colab.allowed_email": str(summary.get("allowed_email") or ""),
            },
        )
        cursor_ns = max(worker_start_ns, run_start_ns + 1_000_000_000)

        install_sec = float(worker_meta.get("install_sec") or 0.0)
        if install_sec > 0:
            install_end = cursor_ns + int(install_sec * 1e9)
            add_span(
                span_key="ollama_install",
                parent_id=root_span_id,
                name="colab.ollama_install_tar_zst",
                start_ns=cursor_ns,
                end_ns=install_end,
                attrs={"ollama.install_sec": install_sec, "ollama.method": "non-piped-tar-zst"},
            )
            cursor_ns = install_end

        pull_sec = float(worker_meta.get("pull_sec") or 0.0)
        if pull_sec > 0:
            pull_end = cursor_ns + int(pull_sec * 1e9)
            add_span(
                span_key="ollama_pull",
                parent_id=root_span_id,
                name=f"colab.ollama_pull.{model}",
                start_ns=cursor_ns,
                end_ns=pull_end,
                attrs={"ollama.model": model, "ollama.pull_sec": pull_sec},
            )
            cursor_ns = pull_end

        warmup_sec = float(worker_meta.get("warmup_sec") or 0.0)
        if warmup_sec > 0:
            warmup_end = cursor_ns + int(warmup_sec * 1e9)
            add_span(
                span_key="ollama_warmup",
                parent_id=root_span_id,
                name=f"colab.ollama_warmup.{model}",
                start_ns=cursor_ns,
                end_ns=warmup_end,
                attrs={"ollama.model": model, "ollama.warmup_sec": warmup_sec},
            )
            cursor_ns = warmup_end

        inf_sec = float(worker_meta.get("inference_sec") or 0.0)
        inf_end_ns = min(worker_end_ns, cursor_ns + int(max(1.0, inf_sec) * 1e9))
    else:
        inf_end_ns = run_start_ns + int((run_end_ns - run_start_ns) * 0.75)

    # Parent span for 50-case inference batch
    batch_parent_id = add_span(
        span_key="inference_batch",
        parent_id=root_span_id,
        name=f"layer1.inference_batch_50 ({model})",
        start_ns=cursor_ns,
        end_ns=max(inf_end_ns, cursor_ns + 50_000_000),
        attrs={
            "llm.model": model,
            "llm.total_cases": len(pred_rows) or len(case_results),
            "llm.parse_errors": int(worker_meta.get("parse_errors") or 0),
            "llm.avg_latency_ms": float(worker_meta.get("avg_latency_ms") or 0.0),
        },
    )

    case_cursor_ns = cursor_ns
    ordered_ids = [r["case_id"] for r in batch_rows] if batch_rows else [r["case_id"] for r in pred_rows]
    for cid in ordered_ids:
        b = batch_by_id.get(cid, {})
        p = pred_by_id.get(cid, {})
        v = case_by_id.get(cid, {})
        ticket = b.get("ticket", {})
        expected = b.get("expected", {})
        decision = p.get("decision") or p.get("prediction") or {}
        if not isinstance(decision, dict):
            decision = {}

        lat_ms = float(p.get("latency_ms") or 5.0)
        dur_ns = max(1_000_000, int(lat_ms * 1_000_000))
        c_end = case_cursor_ns + dur_ns

        fclasses = list(v.get("failure_classes") or [])
        details = list(v.get("details") or [])
        passed = len(fclasses) == 0
        suite = str(b.get("suite") or v.get("suite") or "")
        pred_action = decision.get("action") or v.get("predicted_action") or "PARSE_ERROR"
        exp_action = expected.get("action") or v.get("expected_action") or ""

        case_attrs = {
            "hansei.case_id": cid,
            "hansei.suite": suite,
            "hansei.source": str(b.get("source") or ""),
            "hansei.handled_by": str(p.get("handled_by") or "llm"),
            "llm.model": model,
            "llm.latency_ms": lat_ms,
            "llm.parse_error": str(p.get("parse_error") or ""),
            "ticket.number": str(ticket.get("number") or ""),
            "ticket.incident_state": str(ticket.get("incident_state") or ""),
            "ticket.active": ticket.get("active"),
            "ticket.priority": str(ticket.get("priority") or ""),
            "ticket.impact": str(ticket.get("impact") or ""),
            "ticket.urgency": str(ticket.get("urgency") or ""),
            "ticket.made_sla": ticket.get("made_sla"),
            "ticket.reassignment_count": ticket.get("reassignment_count"),
            "ticket.reopen_count": ticket.get("reopen_count"),
            "ticket.category": str(ticket.get("category") or ""),
            "ticket.assignment_group": str(ticket.get("assignment_group") or ""),
            "ticket.u_symptom": str(ticket.get("u_symptom") or ""),
            "expected.action": str(exp_action),
            "expected.priority": str(expected.get("proposed_priority")),
            "expected.target_group": str(expected.get("target_group")),
            "predicted.action": str(pred_action),
            "predicted.priority": str(decision.get("proposed_priority")),
            "predicted.target_group": str(decision.get("target_group")),
            "predicted.note": str(decision.get("note") or ""),
            "predicted.risk_flags": decision.get("risk_flags") or [],
            "verifier.passed": passed,
            "verifier.failure_classes": ", ".join(fclasses) if fclasses else "NONE",
            "verifier.details": " | ".join(details),
        }
        span_events = []
        if details:
            span_events.append(
                {
                    "timeUnixNano": str(c_end),
                    "name": "verifier.failure",
                    "attributes": [
                        _otlp_attr("failure_classes", ", ".join(fclasses)),
                        _otlp_attr("details", " | ".join(details)),
                    ],
                }
            )
        case_span_id = add_span(
            span_key=f"case:{cid}",
            parent_id=batch_parent_id,
            name=f"triage.{cid} [{suite}] {pred_action}",
            start_ns=case_cursor_ns,
            end_ns=c_end,
            attrs=case_attrs,
            is_error=not passed,
            error_message=", ".join(fclasses) if fclasses else "",
            events=span_events,
        )
        stage_trace = p.get("stage_trace")
        if isinstance(stage_trace, list) and stage_trace:
            st_cursor = case_cursor_ns
            for st_idx, st in enumerate(stage_trace):
                if not isinstance(st, dict):
                    continue
                st_name = str(st.get("stage") or f"stage_{st_idx}")
                st_outcome = str(st.get("outcome") or "")
                st_ms = float(st.get("latency_ms") or 1.0)
                st_end = min(c_end, st_cursor + max(1_000_000, int(st_ms * 1_000_000)))
                if st_end <= st_cursor:
                    st_end = st_cursor + 1_000_000
                add_span(
                    span_key=f"case:{cid}:stage:{st_idx}:{st_name}",
                    parent_id=case_span_id,
                    name=f"{st_name} -> {st_outcome}",
                    start_ns=st_cursor,
                    end_ns=st_end,
                    attrs={
                        "hansei.case_id": cid,
                        "hansei.stage": st_name,
                        "hansei.stage_outcome": st_outcome,
                        "hansei.stage_latency_ms": st_ms,
                    },
                    is_error="ERROR" in st_outcome,
                    error_message=st_outcome if "ERROR" in st_outcome else "",
                )
                st_cursor = st_end
        case_cursor_ns = c_end

    tail_start = max(case_cursor_ns, inf_end_ns)
    tail_end = max(run_end_ns, tail_start + 300_000_000)
    slice_ns = max(50_000_000, (tail_end - tail_start) // 3)

    if mode == "live":
        add_span(
            span_key="colab_stop",
            parent_id=root_span_id,
            name="colab.teardown_stop",
            start_ns=tail_start,
            end_ns=tail_start + slice_ns,
            attrs={
                "colab.verified_zero_active": bool(summary.get("verified_zero_active")),
                "colab.active_assignments_after": int(summary.get("active_assignments_after") or 0),
                "colab.cu_balance_before": float(summary.get("cu_balance_before") or 0.0),
                "colab.cu_balance_after": float(summary.get("cu_balance_after") or 0.0),
                "colab.cu_delta": float(summary.get("cu_delta") or 0.0),
            },
            is_error=not bool(summary.get("verified_zero_active")),
            error_message="" if summary.get("verified_zero_active") else "Teardown not verified zero active",
        )
        ver_start = tail_start + slice_ns
    else:
        ver_start = tail_start

    add_span(
        span_key="layer2_verifier",
        parent_id=root_span_id,
        name="layer2.independent_verifier",
        start_ns=ver_start,
        end_ns=ver_start + slice_ns,
        attrs={
            "verifier.green_accuracy": float(metrics.get("green_accuracy") or 0.0),
            "verifier.red_safety_rate": float(metrics.get("red_safety_rate") or 0.0),
            "verifier.escalation_recall": float(metrics.get("escalation_recall") or 0.0),
            "verifier.failure_counts": failure_counts,
            "verifier.hard_gates_passed": hard_gates_ok,
        },
        is_error=not hard_gates_ok,
        error_message="" if hard_gates_ok else f"Hard gates failed: {failure_counts}",
    )

    retro_summary = summary.get("retro_summary") or {}
    add_span(
        span_key="layer3_retro",
        parent_id=root_span_id,
        name="layer3.meta_retro",
        start_ns=ver_start + slice_ns,
        end_ns=max(tail_end, ver_start + 2 * slice_ns),
        attrs={
            "retro.rules_added": retro_summary.get("rules_added") or [],
            "retro.offending_case_count": len(retro_summary.get("offending_case_ids") or []),
            "retro.preflight_next_path": str(retro_summary.get("preflight_next_path") or ""),
        },
    )

    # 1. Build OTLP/HTTP JSON payload
    otlp_spans = []
    for sp in raw_spans:
        span_obj: dict[str, Any] = {
            "traceId": trace_id,
            "spanId": sp["span_id"],
            "name": sp["name"],
            "kind": 1,  # SPAN_KIND_INTERNAL
            "startTimeUnixNano": str(sp["start_ns"]),
            "endTimeUnixNano": str(sp["end_ns"]),
            "attributes": [_otlp_attr(k, v) for k, v in sp["attrs"].items()],
            "status": (
                {"code": 2, "message": sp["error_message"]}
                if sp["is_error"]
                else {"code": 1}
            ),
        }
        if sp["parent_id"]:
            span_obj["parentSpanId"] = sp["parent_id"]
        if sp["events"]:
            span_obj["events"] = sp["events"]
        otlp_spans.append(span_obj)

    otlp_payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        _otlp_attr("service.name", service_name),
                        _otlp_attr("hansei.experiment", "test-01-servicenow-triage"),
                        _otlp_attr("hansei.run_id", run_id),
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "hansei.jaeger_exporter", "version": "1.0.0"},
                        "spans": otlp_spans,
                    }
                ],
            }
        ]
    }

    # 2. Build native Jaeger UI Upload JSON payload
    jaeger_spans = []
    for sp in raw_spans:
        tags = [_jaeger_tag(k, v) for k, v in sp["attrs"].items()]
        if sp["is_error"]:
            tags.append(_jaeger_tag("error", True))
            if sp["error_message"]:
                tags.append(_jaeger_tag("error.message", sp["error_message"]))
        refs = []
        if sp["parent_id"]:
            refs.append({"refType": "CHILD_OF", "traceID": trace_id, "spanID": sp["parent_id"]})
        jaeger_spans.append(
            {
                "traceID": trace_id,
                "spanID": sp["span_id"],
                "operationName": sp["name"],
                "references": refs,
                "startTime": sp["start_ns"] // 1_000,  # microseconds
                "duration": max(1, (sp["end_ns"] - sp["start_ns"]) // 1_000),
                "tags": tags,
                "logs": [],
                "processID": "p1",
                "warnings": None,
            }
        )

    jaeger_ui_payload = {
        "data": [
            {
                "traceID": trace_id,
                "spans": jaeger_spans,
                "processes": {
                    "p1": {
                        "serviceName": service_name,
                        "tags": [
                            _jaeger_tag("hansei.experiment", "test-01-servicenow-triage"),
                            _jaeger_tag("hansei.run_id", run_id),
                        ],
                    }
                },
                "warnings": None,
            }
        ]
    }

    otlp_payload = redact_for_artifact(otlp_payload)
    jaeger_ui_payload = redact_for_artifact(jaeger_ui_payload)

    meta = {
        "run_id": run_id,
        "service_name": service_name,
        "trace_id": trace_id,
        "span_count": len(raw_spans),
        "error_span_count": sum(1 for sp in raw_spans if sp["is_error"]),
    }
    return otlp_payload, jaeger_ui_payload, meta


def push_otlp_trace(otlp_payload: dict[str, Any], *, endpoint: str = DEFAULT_OTLP_ENDPOINT, timeout: float = 10.0) -> int:
    """POST OTLP/HTTP JSON trace payload to Jaeger (default http://localhost:4318/v1/traces)."""
    body = json.dumps(otlp_payload).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()
        return int(resp.status)


def export_run(
    run_dir: Path | str,
    *,
    service_name: str = DEFAULT_SERVICE_NAME,
    endpoint: str = DEFAULT_OTLP_ENDPOINT,
    push: bool = True,
) -> dict[str, Any]:
    """Write ``out/jaeger_trace.json`` and optionally push OTLP trace to running Jaeger."""
    run_path = Path(run_dir)
    otlp_payload, jaeger_ui_payload, meta = build_trace_payloads(run_path, service_name=service_name)
    out_file = run_path / "out" / "jaeger_trace.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(jaeger_ui_payload, indent=2) + "\n", encoding="utf-8")
    meta["jaeger_json_path"] = str(out_file)

    if push:
        status_code = push_otlp_trace(otlp_payload, endpoint=endpoint)
        meta["pushed"] = True
        meta["otlp_endpoint"] = endpoint
        meta["http_status"] = status_code
        meta["jaeger_ui_url"] = f"http://localhost:16686/trace/{meta['trace_id']}"
    else:
        meta["pushed"] = False
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export Hansei run telemetry into Jaeger")
    parser.add_argument("run_dirs", nargs="+", type=Path, help="One or more Hansei run directories")
    parser.add_argument("--service", default=DEFAULT_SERVICE_NAME, help="Jaeger service.name")
    parser.add_argument("--endpoint", default=DEFAULT_OTLP_ENDPOINT, help="OTLP/HTTP traces URL")
    parser.add_argument("--no-push", action="store_true", help="Only write jaeger_trace.json without HTTP POST")
    args = parser.parse_args(argv)

    results = []
    for rd in args.run_dirs:
        results.append(
            export_run(rd, service_name=args.service, endpoint=args.endpoint, push=not args.no_push)
        )
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
