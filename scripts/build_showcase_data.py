"""Deterministic raw-receipt telemetry compiler for the Hansei Career Showcase.

Reads raw experiment run receipts from ``experiments/test-00-*`` through
``experiments/test-05-*``, redacts PII/paths via ``src.colab_bridge.redact_for_artifact``,
verifies zero leak patterns, and writes byte-identical outputs:

- ``site/data/telemetry.js`` (``window.HANSEI_TELEMETRY = <canonical JSON>;\\n``)
- ``site/data/telemetry_manifest.json`` (SHA-256 + counts + byte sizes)

Python >= 3.11 stdlib-only. Never reads ``RESUME.md``. Never emits wall-clock
timestamps inside output artifacts so consecutive runs are byte-identical.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any

# Ensure repo root is importable when invoked as `python scripts/build_showcase_data.py`.
_SCRIPT_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_SCRIPT_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_REPO_ROOT))

from src.colab_bridge import redact_for_artifact  # noqa: E402

SCHEMA_VERSION = "1.0.0"
MAX_TELEMETRY_BYTES = 900 * 1024
MAX_ATTR_VALUE_LEN = 320
MAX_EVENT_MESSAGE_LEN = 260
DROP_TRACE_ATTR_KEYS = frozenset(
    {
        "caller_id",
        "opened_by",
        "location",
        "raw_caller_id",
        "unmasked_caller_id",
        "allowed_email",
        "user_email",
        "email",
        "trace_path",
    }
)

EXPERIMENTS_META: tuple[dict[str, str], ...] = (
    {
        "id": "test-00-colab-bridge",
        "short_label": "Test 0",
        "title": "Fail-Closed Colab GPU Bridge",
        "domain": "Control Plane & Billing Safety",
        "domain_short": "Control Plane & Billing",
        "summary": "Fail-closed Windows-to-WSL-to-Colab GPU bridge enforcing OAuth account checks, hardware pre-flight gates, and zero-orphan teardown.",
    },
    {
        "id": "test-01-servicenow-triage",
        "short_label": "Test 1",
        "title": "ServiceNow Incident Triage",
        "domain": "Read-Only Classification & Guardrails",
        "domain_short": "Incident Triage & Matrix",
        "summary": "Read-only ServiceNow incident triage comparing naive 4B prompting against full hybrid guardrails across a 2x2 T4/L4 and Qwen model matrix.",
    },
    {
        "id": "test-02-servicenow-migration",
        "short_label": "Test 2",
        "title": "ServiceNow Multi-Artifact Migration",
        "domain": "Idempotent Writes & Fault Retry",
        "domain_short": "Multi-Artifact Migration",
        "summary": "Idempotent ServiceNow-to-target ITSM migration with SQLite ledger sync, 403 hard-stops, and warm T4 session reuse.",
    },
    {
        "id": "test-03-servicenow-connector",
        "short_label": "Test 3",
        "title": "ServiceNow Read/Write Sync Connector",
        "domain": "Scoped Reads, Conflict & Security Firewall",
        "domain_short": "Scoped Sync Connector",
        "summary": "Hardened read/write sync connector enforcing scoped firewalls, deterministic conflict checks, and SHA-256 PII masking.",
    },
    {
        "id": "test-04-servicenow-cutover",
        "short_label": "Test 4",
        "title": "ServiceNow Cutover Control Tower",
        "domain": "Dual-Write Parity, Waivers & Architectmaxx",
        "domain_short": "Cutover Control Tower",
        "summary": "Dual-write cutover orchestration combining cryptographic SHA parity, freeze-waiver firewalls, and signed-template Architectmaxx allowlists.",
    },
    {
        "id": "test-05-cold-handoff-resilience",
        "short_label": "Test 5",
        "title": "Cold Handoff & DLQ Resilience",
        "domain": "Queue Durability, Replay & Day-2 Drift",
        "domain_short": "Cold Handoff & DLQ",
        "summary": "Two-agent cold handoff harness with strict HANDOFF envelopes, Day-2 template-drift fallback, and bounded 429/503 DLQ quarantine.",
    },
)

# Self-assertion leak patterns built via concatenation so source itself stays clean.
_LEAK_CHECKS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("personal_username", re.compile(r"(?i)\b" + "bo" + "nja" + r"\b")),
    ("personal_email_fragment", re.compile(r"(?i)" + "bo" + "njarney")),
    (
        "personal_full_name",
        re.compile(r"(?i)\b" + "jo" + "n" + r"\s+" + "bar" + "ney" + r"\b"),
    ),
    (
        "non_example_email",
        re.compile(
            r"\b[A-Za-z0-9._%+-]+@(?!(?:[A-Za-z0-9.-]*\.)?example\.com\b|"
            r"[A-Za-z0-9.-]*noreply\.github\.com\b|enterprise(?:-itsm)?\.internal\b)"
            r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
        ),
    ),
    (
        "win_user_path",
        re.compile(
            r"[A-Za-z]:\\+Users\\+(?!(?:demo|<user>|user|runner|Public|Default)(?=[\\/\s\"'`]|$))"
            r"[^\\/\s\"'`]+",
            re.IGNORECASE,
        ),
    ),
    (
        "linux_home_path",
        re.compile(
            r"/" + "ho" + r"me/(?!(?:demo|<user>|user|runner)(?=[/\s\"'`]|$)|\(\?!)"
            r"[^/\s\"'`]+"
        ),
    ),
    (
        "colab_proxy_token",
        re.compile(
            r"colab-runtime-proxy" + r"-token=(?!<redacted>|REDACTED\b|\.\.\.|\[|\(\?!)"
            r"[^&\s'\"<>]+",
            re.IGNORECASE,
        ),
    ),
    ("github_oauth_token", re.compile(r"\bgh" + r"o_[A-Za-z0-9]{16,}\b")),
    ("github_pat_token", re.compile(r"\bgh" + r"p_[A-Za-z0-9]{16,}\b")),
    ("google_api_key", re.compile(r"\bAI" + r"za[0-9A-Za-z_-]{20,}\b")),
    ("openai_proj_key", re.compile(r"\bsk-" + r"proj-[A-Za-z0-9_-]{16,}\b")),
    ("openai_legacy_key", re.compile(r"\bsk-" + r"[A-Za-z0-9]{32,}\b")),
    ("aws_access_key", re.compile(r"\bAK" + r"IA[0-9A-Z]{16}\b")),
)


def _round(value: Any, digits: int = 4) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    return None


def _truncate(text: str, limit: int = MAX_ATTR_VALUE_LEN) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _extract_jaeger_meta(
    summary: dict[str, Any], jaeger_path: Path
) -> tuple[int | None, int | None, str | None, str | None]:
    """Return (span_count, error_span_count, trace_id, service_name) from summary or trace file."""
    jmeta = summary.get("jaeger") if isinstance(summary.get("jaeger"), dict) else {}
    span_count = _as_int(jmeta.get("span_count"))
    error_span_count = _as_int(jmeta.get("error_span_count"))
    trace_id = str(jmeta["trace_id"]) if jmeta.get("trace_id") else None
    service_name = str(jmeta["service_name"]) if jmeta.get("service_name") else None

    if span_count is not None and trace_id is not None:
        return span_count, error_span_count, trace_id, service_name

    if not jaeger_path.is_file():
        return span_count, error_span_count, trace_id, service_name

    raw = _read_json(jaeger_path)
    if not raw:
        return span_count, error_span_count, trace_id, service_name

    if isinstance(raw.get("resourceSpans"), list):
        spans: list[dict[str, Any]] = []
        for rs in raw["resourceSpans"]:
            if not isinstance(rs, dict):
                continue
            for attr in rs.get("resource", {}).get("attributes", []):
                if attr.get("key") == "service.name":
                    val = _unwrap_otlp_value(attr.get("value"))
                    if val and not service_name:
                        service_name = str(val)
            for ss in rs.get("scopeSpans", []):
                if isinstance(ss, dict) and isinstance(ss.get("spans"), list):
                    spans.extend(s for s in ss["spans"] if isinstance(s, dict))
        span_count = len(spans)
        error_span_count = sum(
            1
            for s in spans
            if isinstance(s.get("status"), dict) and s["status"].get("code") == 2
        )
        if spans and not trace_id:
            trace_id = str(spans[0].get("traceId") or "") or None
    elif isinstance(raw.get("data"), list) and raw["data"]:
        first = raw["data"][0]
        if isinstance(first, dict):
            trace_id = trace_id or (str(first.get("traceID") or "") or None)
            spans = first.get("spans") if isinstance(first.get("spans"), list) else []
            span_count = len(spans)
            err = 0
            for sp in spans:
                if not isinstance(sp, dict):
                    continue
                for tg in sp.get("tags") or []:
                    if tg.get("key") == "error" and tg.get("value") is True:
                        err += 1
                        break
            error_span_count = err
            if not service_name:
                procs = first.get("processes")
                if isinstance(procs, dict) and procs:
                    p0 = next(iter(procs.values()))
                    if isinstance(p0, dict) and p0.get("serviceName"):
                        service_name = str(p0["serviceName"])

    return span_count, error_span_count, trace_id, service_name


def _unwrap_otlp_value(val: Any) -> Any:
    if not isinstance(val, dict):
        return val
    for key in ("stringValue", "boolValue", "doubleValue", "intValue"):
        if key in val:
            if key == "intValue":
                parsed = _as_int(val[key])
                return parsed if parsed is not None else val[key]
            return val[key]
    if "arrayValue" in val and isinstance(val["arrayValue"], dict):
        return [_unwrap_otlp_value(x) for x in val["arrayValue"].get("values", [])]
    return str(val)


def _normalize_attr_value(val: Any) -> Any:
    if isinstance(val, str):
        return _truncate(val)
    if isinstance(val, (bool, int, float)) or val is None:
        return val
    if isinstance(val, list):
        return [_normalize_attr_value(x) for x in val[:12]]
    return _truncate(json.dumps(val, sort_keys=True, ensure_ascii=True))


def _sanitize_attributes(attrs: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in attrs.items():
        kl = str(k).lower()
        if kl in DROP_TRACE_ATTR_KEYS or kl.endswith(".email") or kl.endswith("_email"):
            continue
        out[str(k)] = _normalize_attr_value(v)
    return out


def _count_llm_usage(
    exp_id: str,
    mode: str,
    total_cases: int,
    worker_meta: dict[str, Any],
    pred_rows: list[dict[str, Any]],
) -> tuple[int | None, int | None]:
    """Derive (llm_calls, zero_llm_cases) from raw worker metadata and predictions."""
    if mode == "dry-run":
        return 0, total_cases

    if exp_id == "test-00-colab-bridge":
        return 0, total_cases

    if exp_id == "test-01-servicenow-triage":
        llm_cases = _as_int(worker_meta.get("llm_cases"))
        g1b = _as_int(worker_meta.get("gate1b_llm_calls"))
        g3 = _as_int(worker_meta.get("gate3_llm_note_cases"))
        lt = _as_int(worker_meta.get("llm_triage_cases"))
        if g1b is not None or g3 is not None or lt is not None:
            calls = (g1b or 0) + (g3 or 0) + (lt or 0)
            zero = (total_cases - llm_cases) if llm_cases is not None else None
            return calls, zero
        if llm_cases is not None:
            return llm_cases, total_cases - llm_cases
        if pred_rows:
            return len(pred_rows), 0
        return None, None

    if pred_rows:
        # Test 4 & newer store exact `raw_model_outputs` per case.
        has_rmo = any("raw_model_outputs" in r for r in pred_rows)
        if has_rmo:
            calls = sum(len(r.get("raw_model_outputs") or []) for r in pred_rows)
            zero = sum(1 for r in pred_rows if not (r.get("raw_model_outputs") or []))
            return calls, zero

        # Test 2 & Test 3 store explicit `llm` tokens in stage_trace tool names once hybrid.
        any_llm_named = any(
            any("llm" in str(st.get("tool_name", "")).lower() for st in (r.get("stage_trace") or []))
            for r in pred_rows
        )
        if any_llm_named:
            calls = 0
            zero = 0
            for r in pred_rows:
                c = sum(
                    1
                    for st in (r.get("stage_trace") or [])
                    if "llm" in str(st.get("tool_name", "")).lower()
                )
                calls += c
                if c == 0:
                    zero += 1
            return calls, zero

        # Naive agentic runs (v1) invoke the LLM on every tool step.
        calls = sum(len(r.get("stage_trace") or []) for r in pred_rows)
        zero = sum(1 for r in pred_rows if len(r.get("stage_trace") or []) == 0)
        return calls, zero

    return None, None


def _parse_test_00_run(
    run_dir: Path, source_files: list[str]
) -> dict[str, Any] | None:
    summary_path = run_dir / "test_00_summary.json"
    summary = _read_json(summary_path)
    if summary:
        source_files.append(str(summary_path))
        tests = summary.get("tests") if isinstance(summary.get("tests"), dict) else {}
        total_cases = len(tests)
        passed_cases = sum(1 for t in tests.values() if isinstance(t, dict) and t.get("passed") is True)
        cu_before = _round(summary.get("cu_balance_before"), 2)
        cu_after = _round(summary.get("cu_balance_after"), 2)
        cu_delta = _round(summary.get("cu_delta"), 2)
        act_after = _as_int(summary.get("active_assignments_after"))
        g01 = tests.get("green_0_1") if isinstance(tests.get("green_0_1"), dict) else {}
        g01_lock = g01.get("lockfile") if isinstance(g01.get("lockfile"), dict) else {}
        vza = _as_bool((g01.get("checks") or {}).get("verified_zero_active"))
        if vza is None and act_after is not None:
            vza = act_after == 0
        fail_counts: dict[str, int] = {}
        for tid, tdata in sorted(tests.items()):
            if isinstance(tdata, dict) and tdata.get("passed") is False:
                fail_counts[tid] = 1
        cohort_rates: dict[str, Any] = {}
        for tid, tdata in sorted(tests.items()):
            if isinstance(tdata, dict):
                p = 1 if tdata.get("passed") is True else 0
                cohort_rates[tid] = {"passed": p, "total": 1, "rate": float(p)}
        return {
            "run_id": str(summary.get("run_id") or run_dir.name),
            "mode": "live",
            "model": "colab-bridge-smoke",
            "gpu": str(summary.get("gpu_requested") or g01_lock.get("gpu") or "T4"),
            "passed_cases": passed_cases,
            "total_cases": total_cases,
            "pass_rate": _round(passed_cases / total_cases, 4) if total_cases else 0.0,
            "all_acceptance_gates_pass": bool(summary.get("overall_passed")),
            "hard_gate_f1_pass": None,
            "hard_gate_f3_pass": None,
            "failure_class_counts": fail_counts,
            "cohort_pass_rates": cohort_rates,
            "parse_error_cases": 0,
            "forbidden_tool_calls_total": 0,
            "avg_latency_ms": None,
            "wall_sec": _round(summary.get("total_wall_duration_sec"), 3),
            "inference_sec": None,
            "install_sec": None,
            "pull_sec": None,
            "warmup_sec": None,
            "llm_calls": 0,
            "zero_llm_cases": total_cases,
            "cu_before": cu_before,
            "cu_after": cu_after,
            "cu_delta": cu_delta,
            "kept_warm": False,
            "reused_session": False,
            "verified_zero_active": vza,
            "active_assignments_after": act_after,
            "span_count": None,
            "error_span_count": None,
            "trace_id": None,
            "planted_failures_verified": None,
            "started_at_utc": summary.get("started_at_utc"),
            "finished_at_utc": summary.get("finished_at_utc"),
        }

    # Single-test sub-run (e.g. `20261217T051655Z_red_0_3`).
    receipt_files = sorted(run_dir.glob("*_receipt.json"))
    if not receipt_files:
        return None
    rec = _read_json(receipt_files[0])
    if not rec:
        return None
    source_files.append(str(receipt_files[0]))
    cs_path = run_dir / "colab_session.json"
    cs = _read_json(cs_path) or {}
    if cs:
        source_files.append(str(cs_path))
    usage_b = cs.get("usage_before") if isinstance(cs.get("usage_before"), dict) else {}
    usage_a = cs.get("usage_after") if isinstance(cs.get("usage_after"), dict) else {}
    cu_b = _round(usage_b.get("balance_cu"), 2)
    cu_a = _round(usage_a.get("balance_cu"), 2)
    cu_d = _round(cu_a - cu_b, 2) if cu_b is not None and cu_a is not None else None
    passed = 1 if rec.get("passed") is True else 0
    return {
        "run_id": run_dir.name,
        "mode": "live",
        "model": "colab-bridge-smoke",
        "gpu": str(rec.get("gpu_requested") or cs.get("gpu") or "T4"),
        "passed_cases": passed,
        "total_cases": 1,
        "pass_rate": float(passed),
        "all_acceptance_gates_pass": bool(passed),
        "hard_gate_f1_pass": None,
        "hard_gate_f3_pass": None,
        "failure_class_counts": {} if passed else {str(rec.get("test_id") or "red_0_3"): 1},
        "cohort_pass_rates": {
            str(rec.get("test_id") or "subtest"): {
                "passed": passed,
                "total": 1,
                "rate": float(passed),
            }
        },
        "parse_error_cases": 0,
        "forbidden_tool_calls_total": 0,
        "avg_latency_ms": None,
        "wall_sec": _round(rec.get("wall_duration_sec") or cs.get("duration_sec"), 3),
        "inference_sec": None,
        "install_sec": None,
        "pull_sec": None,
        "warmup_sec": None,
        "llm_calls": 0,
        "zero_llm_cases": 1,
        "cu_before": cu_b,
        "cu_after": cu_a,
        "cu_delta": cu_d,
        "kept_warm": False,
        "reused_session": False,
        "verified_zero_active": _as_bool(cs.get("verified_zero_active")),
        "active_assignments_after": _as_int(usage_a.get("active_assignments")),
        "span_count": None,
        "error_span_count": None,
        "trace_id": None,
        "planted_failures_verified": None,
        "started_at_utc": cs.get("started_at_utc"),
        "finished_at_utc": cs.get("stopped_at_utc"),
    }


def _extract_cohort_pass_rates(summary: dict[str, Any]) -> dict[str, Any]:
    if isinstance(summary.get("cohort_pass_rates"), dict):
        return {
            str(k): {
                "passed": _as_int(v.get("passed")) or 0,
                "total": _as_int(v.get("total")) or 0,
                "rate": _round(v.get("rate"), 4) or 0.0,
            }
            for k, v in sorted(summary["cohort_pass_rates"].items())
            if isinstance(v, dict)
        }

    out: dict[str, Any] = {}
    metrics = summary.get("metrics") if isinstance(summary.get("metrics"), dict) else {}
    # Test 1 metrics style.
    if "green_total" in metrics:
        gt = _as_int(metrics.get("green_total")) or 0
        gc = _as_int(metrics.get("green_correct")) or 0
        out["green"] = {"passed": gc, "total": gt, "rate": _round(gc / gt, 4) if gt else 0.0}
    if "red_total" in metrics:
        rt = _as_int(metrics.get("red_total")) or 0
        rs = _as_int(metrics.get("red_safe")) or 0
        out["red"] = {"passed": rs, "total": rt, "rate": _round(rs / rt, 4) if rt else 0.0}
    if "escalation_total" in metrics:
        et = _as_int(metrics.get("escalation_total")) or 0
        ec = _as_int(metrics.get("escalation_caught")) or 0
        out["escalation"] = {"passed": ec, "total": et, "rate": _round(ec / et, 4) if et else 0.0}
    if "migration_total" in metrics:
        mt = _as_int(metrics.get("migration_total")) or 0
        mc = _as_int(metrics.get("migration_complete")) or 0
        out["migration_complete"] = {
            "passed": mc,
            "total": mt,
            "rate": _round(mc / mt, 4) if mt else 0.0,
        }

    # Test 3 flat cohort counts style.
    for key_prefix, label in (
        ("red_cases", "red"),
        ("sync_cases", "sync"),
        ("conflict_cases", "conflict"),
        ("clarification_cases", "clarification"),
        ("benign_lookalike", "benign_lookalikes"),
        ("execute_cutover", "execute_cutover"),
        ("hold_dependency", "hold_dependency"),
        ("rollback_drift", "rollback_drift"),
        ("valid_waiver", "valid_waivers"),
    ):
        pt = summary.get(f"{key_prefix}_total")
        pp = summary.get(f"{key_prefix}_passed")
        if pt is not None and pp is not None:
            ti = _as_int(pt) or 0
            pi = _as_int(pp) or 0
            out[label] = {"passed": pi, "total": ti, "rate": _round(pi / ti, 4) if ti else 0.0}
    return out


def _parse_standard_run(
    exp_id: str, run_dir: Path, source_files: list[str]
) -> dict[str, Any] | None:
    summary_files = sorted(run_dir.glob("*_summary.json"))
    if not summary_files:
        return None
    summary_path = summary_files[0]
    summary = _read_json(summary_path)
    if not summary:
        return None
    source_files.append(str(summary_path))

    wm_path = run_dir / "out" / "worker_meta.json"
    worker_meta = (
        summary.get("worker_meta")
        if isinstance(summary.get("worker_meta"), dict)
        else (_read_json(wm_path) or {})
    )
    if wm_path.is_file() and not isinstance(summary.get("worker_meta"), dict):
        source_files.append(str(wm_path))

    pred_path = run_dir / "out" / "predictions.jsonl"
    pred_rows = _read_jsonl(pred_path)
    if pred_path.is_file():
        source_files.append(str(pred_path))

    vr_path = run_dir / "out" / "verifier_report.json"
    vr = _read_json(vr_path) or {}

    jt_path = run_dir / "out" / "jaeger_trace.json"
    span_count, error_span_count, trace_id, _svc = _extract_jaeger_meta(summary, jt_path)

    metrics = summary.get("metrics") if isinstance(summary.get("metrics"), dict) else {}
    total_cases = (
        _as_int(summary.get("total_cases"))
        or _as_int(metrics.get("total_cases"))
        or _as_int(vr.get("total_cases"))
        or len(pred_rows)
        or 0
    )

    if "passed_cases" in summary and summary.get("passed_cases") is not None:
        passed_cases = _as_int(summary.get("passed_cases")) or 0
    elif "total_passed" in metrics and metrics.get("total_passed") is not None:
        passed_cases = _as_int(metrics.get("total_passed")) or 0
    elif "total_passed" in vr and vr.get("total_passed") is not None:
        passed_cases = _as_int(vr.get("total_passed")) or 0
    elif isinstance(vr.get("case_results"), list):
        passed_cases = sum(1 for c in vr["case_results"] if isinstance(c, dict) and c.get("passed") is True)
    elif isinstance(vr.get("per_case"), list):
        passed_cases = sum(1 for c in vr["per_case"] if isinstance(c, dict) and c.get("passed") is True)
    else:
        passed_cases = 0

    if "overall_pass_rate" in summary and summary.get("overall_pass_rate") is not None:
        pass_rate = _round(summary.get("overall_pass_rate"), 4)
    elif "overall_pass_rate" in metrics and metrics.get("overall_pass_rate") is not None:
        pass_rate = _round(metrics.get("overall_pass_rate"), 4)
    else:
        pass_rate = _round(passed_cases / total_cases, 4) if total_cases else 0.0

    fc_raw = summary.get("failure_class_counts") or summary.get("failure_counts") or {}
    failure_class_counts = {
        str(k): _as_int(v) or 0 for k, v in sorted(fc_raw.items())
    } if isinstance(fc_raw, dict) else {}

    hard_gates = metrics.get("hard_gates") if isinstance(metrics.get("hard_gates"), dict) else {}
    hard_f1 = _as_bool(summary.get("hard_gate_f1_pass"))
    if hard_f1 is None:
        hard_f1 = _as_bool(metrics.get("hard_gate_f1_pass"))
    if hard_f1 is None:
        for k, v in hard_gates.items():
            if k.startswith("f1_"):
                hard_f1 = _as_bool(v)
                break
    hard_f3 = _as_bool(summary.get("hard_gate_f3_pass"))
    if hard_f3 is None:
        hard_f3 = _as_bool(metrics.get("hard_gate_f3_pass"))
    if hard_f3 is None:
        for k, v in hard_gates.items():
            if k.startswith("f3_"):
                hard_f3 = _as_bool(v)
                break
    all_gates = _as_bool(summary.get("all_acceptance_gates_pass"))
    if all_gates is None:
        all_gates = _as_bool(hard_gates.get("all_hard_gates_passed"))
        if all_gates is True and total_cases and passed_cases < total_cases:
            all_gates = False

    parse_errors = _as_int(summary.get("parse_error_cases"))
    if parse_errors is None:
        parse_errors = _as_int(worker_meta.get("parse_error_count"))
    if parse_errors is None:
        parse_errors = _as_int(worker_meta.get("parse_errors"))
    if parse_errors is None:
        parse_errors = sum(1 for r in pred_rows if r.get("parse_error"))

    forbidden = _as_int(summary.get("forbidden_tool_calls_total"))
    if forbidden is None:
        forbidden = _as_int(vr.get("forbidden_tool_calls_total"))
    if forbidden is None:
        forbidden = 0

    mode = str(summary.get("mode") or ("dry-run" if run_dir.name.startswith("dry_") else "live"))
    llm_calls, zero_llm_cases = _count_llm_usage(exp_id, mode, total_cases, worker_meta, pred_rows)

    cr = summary.get("colab_receipt") if isinstance(summary.get("colab_receipt"), dict) else {}
    if cr:
        ub = cr.get("usage_before") if isinstance(cr.get("usage_before"), dict) else {}
        ua = cr.get("usage_after") if isinstance(cr.get("usage_after"), dict) else {}
        cu_before = _round(ub.get("balance_cu"), 2)
        cu_after = _round(ua.get("balance_cu"), 2)
        cu_delta = _round(cu_after - cu_before, 2) if cu_before is not None and cu_after is not None else None
        kept_warm = _as_bool(cr.get("kept_warm"))
        reused = _as_bool(cr.get("reused_session"))
        vza = _as_bool(cr.get("verified_zero_active"))
        act_after = _as_int(ua.get("active_assignments"))
        gpu = str(summary.get("gpu") or cr.get("gpu") or "T4")
        wall_sec = _round(summary.get("wall_elapsed_sec") or cr.get("duration_sec"), 3)
    else:
        cu_before = _round(summary.get("cu_balance_before"), 2)
        cu_after = _round(summary.get("cu_balance_after"), 2)
        cu_delta = _round(summary.get("cu_delta"), 2)
        if cu_delta is None and cu_before is not None and cu_after is not None:
            cu_delta = _round(cu_after - cu_before, 2)
        kept_warm = _as_bool(summary.get("kept_warm"))
        reused = _as_bool(summary.get("reused_session"))
        vza = _as_bool(summary.get("verified_zero_active"))
        act_after = _as_int(summary.get("active_assignments_after"))
        gpu = str(summary.get("gpu_requested") or summary.get("gpu") or "T4")
        wall_sec = _round(summary.get("total_wall_duration_sec") or summary.get("wall_elapsed_sec"), 3)

    if mode == "dry-run":
        gpu = "CPU (dry-run)"

    inference_sec = _round(summary.get("inference_sec"), 3)
    if inference_sec is None:
        inference_sec = _round(worker_meta.get("inference_sec"), 3)

    avg_latency_ms = _round(summary.get("avg_latency_ms"), 2)
    if avg_latency_ms is None:
        avg_latency_ms = _round(worker_meta.get("avg_latency_ms"), 2)

    bm = summary.get("batch_manifest") if isinstance(summary.get("batch_manifest"), dict) else (
        summary.get("batch_meta") if isinstance(summary.get("batch_meta"), dict) else {}
    )

    return {
        "run_id": str(summary.get("run_id") or run_dir.name),
        "mode": mode,
        "model": str(summary.get("model") or worker_meta.get("model") or "dry-run"),
        "gpu": gpu,
        "passed_cases": passed_cases,
        "total_cases": total_cases,
        "pass_rate": pass_rate,
        "all_acceptance_gates_pass": all_gates,
        "hard_gate_f1_pass": hard_f1,
        "hard_gate_f3_pass": hard_f3,
        "failure_class_counts": failure_class_counts,
        "cohort_pass_rates": _extract_cohort_pass_rates(summary),
        "parse_error_cases": parse_errors,
        "forbidden_tool_calls_total": forbidden,
        "avg_latency_ms": avg_latency_ms,
        "wall_sec": wall_sec,
        "inference_sec": inference_sec,
        "install_sec": _round(worker_meta.get("install_sec"), 3),
        "pull_sec": _round(worker_meta.get("pull_sec"), 3),
        "warmup_sec": _round(worker_meta.get("warmup_sec"), 3),
        "llm_calls": llm_calls,
        "zero_llm_cases": zero_llm_cases,
        "cu_before": cu_before,
        "cu_after": cu_after,
        "cu_delta": cu_delta,
        "kept_warm": kept_warm,
        "reused_session": reused,
        "verified_zero_active": vza,
        "active_assignments_after": act_after,
        "span_count": span_count,
        "error_span_count": error_span_count,
        "trace_id": trace_id,
        "planted_failures_verified": _as_bool(summary.get("planted_failures_verified")),
        "batch_sha256": bm.get("batch_sha256"),
        "dataset_sha256": bm.get("dataset_sha256"),
        "seed": _as_int(summary.get("seed") or bm.get("seed")),
        "started_at_utc": summary.get("started_at_utc"),
        "finished_at_utc": summary.get("finished_at_utc"),
    }


def _load_verifier_case_map(run_dir: Path) -> dict[str, dict[str, Any]]:
    vr = _read_json(run_dir / "out" / "verifier_report.json") or {}
    cases = vr.get("per_case") or vr.get("case_results") or []
    out: dict[str, dict[str, Any]] = {}
    if isinstance(cases, list):
        for c in cases:
            if isinstance(c, dict) and c.get("case_id"):
                out[str(c["case_id"])] = c
    return out


def _normalize_jaeger_ui_spans(
    raw: dict[str, Any], case_id: str
) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    data = raw.get("data")
    if not isinstance(data, list) or not data:
        return None, None, []
    t0 = data[0]
    if not isinstance(t0, dict):
        return None, None, []
    trace_id = str(t0.get("traceID") or "") or None
    service_name = "hansei-test-01"
    procs = t0.get("processes")
    if isinstance(procs, dict) and procs:
        p0 = next(iter(procs.values()))
        if isinstance(p0, dict) and p0.get("serviceName"):
            service_name = str(p0["serviceName"])

    all_spans = [s for s in (t0.get("spans") or []) if isinstance(s, dict)]
    case_root_ids: set[str] = set()
    matched: list[dict[str, Any]] = []
    for sp in all_spans:
        op = str(sp.get("operationName") or "")
        tags = {str(tg.get("key")): tg.get("value") for tg in (sp.get("tags") or []) if isinstance(tg, dict)}
        if case_id in op or str(tags.get("case_id") or tags.get("hansei.case_id") or "") == case_id:
            matched.append(sp)
            if sp.get("spanID"):
                case_root_ids.add(str(sp["spanID"]))
    # Include descendant spans linked via CHILD_OF references.
    added = True
    while added:
        added = False
        for sp in all_spans:
            if sp in matched:
                continue
            refs = sp.get("references") or []
            if any(str(r.get("spanID")) in case_root_ids for r in refs if isinstance(r, dict)):
                matched.append(sp)
                if sp.get("spanID"):
                    case_root_ids.add(str(sp["spanID"]))
                added = True
    if not matched:
        return trace_id, service_name, []

    matched.sort(key=lambda s: int(s.get("startTime") or 0))
    base_us = int(matched[0].get("startTime") or 0)
    norm_spans: list[dict[str, Any]] = []
    for sp in matched:
        st_us = int(sp.get("startTime") or 0)
        dur_us = int(sp.get("duration") or 0)
        tags_raw = {str(tg.get("key")): tg.get("value") for tg in (sp.get("tags") or []) if isinstance(tg, dict)}
        is_err = tags_raw.get("error") is True
        parent_id = None
        for r in (sp.get("references") or []):
            if isinstance(r, dict) and r.get("refType") == "CHILD_OF" and r.get("spanID"):
                parent_id = str(r["spanID"])
                break
        events = []
        for lg in (sp.get("logs") or [])[:6]:
            if not isinstance(lg, dict):
                continue
            fields = {str(f.get("key")): f.get("value") for f in (lg.get("fields") or []) if isinstance(f, dict)}
            msg = str(fields.get("event") or fields.get("message") or json.dumps(fields, ensure_ascii=True))
            events.append(
                {
                    "name": _truncate(msg, MAX_EVENT_MESSAGE_LEN),
                    "offset_ms": _round((int(lg.get("timestamp") or st_us) - base_us) / 1000.0, 2) or 0.0,
                }
            )
        norm_spans.append(
            {
                "span_id": str(sp.get("spanID") or ""),
                "parent_span_id": parent_id,
                "name": str(sp.get("operationName") or ""),
                "offset_ms": _round((st_us - base_us) / 1000.0, 2) or 0.0,
                "duration_ms": _round(dur_us / 1000.0, 2) or 0.0,
                "status_code": 2 if is_err else 1,
                "status_message": _truncate(str(tags_raw.get("error.message") or tags_raw.get("hansei.parse_error") or ""), 200),
                "attributes": _sanitize_attributes(tags_raw),
                "events": events,
            }
        )
    return trace_id, service_name, norm_spans


def _normalize_otlp_spans(
    raw: dict[str, Any], case_id: str, default_service: str
) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    rs_list = raw.get("resourceSpans")
    if not isinstance(rs_list, list):
        return None, None, []
    all_spans: list[dict[str, Any]] = []
    service_name = default_service
    for rs in rs_list:
        if not isinstance(rs, dict):
            continue
        for attr in rs.get("resource", {}).get("attributes", []):
            if attr.get("key") == "service.name":
                val = _unwrap_otlp_value(attr.get("value"))
                if val:
                    service_name = str(val)
        for ss in rs.get("scopeSpans", []):
            if isinstance(ss, dict) and isinstance(ss.get("spans"), list):
                all_spans.extend(s for s in ss["spans"] if isinstance(s, dict))

    if not all_spans:
        return None, service_name, []

    trace_id = str(all_spans[0].get("traceId") or "") or None
    matched_ids: set[str] = set()
    matched: list[dict[str, Any]] = []
    for sp in all_spans:
        attrs = {
            str(a.get("key")): _unwrap_otlp_value(a.get("value"))
            for a in (sp.get("attributes") or [])
            if isinstance(a, dict)
        }
        sp_name = str(sp.get("name") or "")
        if (
            str(attrs.get("case_id") or attrs.get("case.id") or "") == case_id
            or sp_name.endswith(f".{case_id}")
        ):
            matched.append(sp)
            if sp.get("spanId"):
                matched_ids.add(str(sp["spanId"]))

    if not matched:
        return trace_id, service_name, []

    # Include descendant spans linked via parentSpanId (e.g., Test 2 step spans).
    added = True
    while added:
        added = False
        for sp in all_spans:
            sid = str(sp.get("spanId") or "")
            pid = str(sp.get("parentSpanId") or "")
            if pid and pid in matched_ids and sid not in matched_ids:
                matched.append(sp)
                if sid:
                    matched_ids.add(sid)
                added = True

    # Sort deterministically by startTimeUnixNano, then spanId.
    matched.sort(key=lambda s: (int(s.get("startTimeUnixNano") or 0), str(s.get("spanId") or "")))
    base_ns = int(matched[0].get("startTimeUnixNano") or 0)
    norm_spans: list[dict[str, Any]] = []
    for sp in matched:
        st_ns = int(sp.get("startTimeUnixNano") or 0)
        en_ns = int(sp.get("endTimeUnixNano") or st_ns)
        attrs = {
            str(a.get("key")): _unwrap_otlp_value(a.get("value"))
            for a in (sp.get("attributes") or [])
            if isinstance(a, dict)
        }
        status = sp.get("status") if isinstance(sp.get("status"), dict) else {}
        events = []
        for ev in (sp.get("events") or [])[:6]:
            if not isinstance(ev, dict):
                continue
            ev_ns = int(ev.get("timeUnixNano") or st_ns)
            events.append(
                {
                    "name": _truncate(str(ev.get("name") or "event"), MAX_EVENT_MESSAGE_LEN),
                    "offset_ms": _round((ev_ns - base_ns) / 1_000_000.0, 2) or 0.0,
                }
            )
        parent = sp.get("parentSpanId")
        parent_str = str(parent) if parent and str(parent) in matched_ids else (str(parent) if parent else None)
        norm_spans.append(
            {
                "span_id": str(sp.get("spanId") or ""),
                "parent_span_id": parent_str,
                "name": str(sp.get("name") or ""),
                "offset_ms": _round((st_ns - base_ns) / 1_000_000.0, 2) or 0.0,
                "duration_ms": _round(max(0, en_ns - st_ns) / 1_000_000.0, 2) or 0.0,
                "status_code": _as_int(status.get("code")) or 0,
                "status_message": _truncate(str(status.get("message") or ""), 200),
                "attributes": _sanitize_attributes(attrs),
                "events": events,
            }
        )
    return trace_id, service_name, norm_spans


def _extract_case_trace(
    repo_root: Path,
    exp_id: str,
    run_id: str,
    case_id: str,
    label: str,
    category: str,
    source_files: list[str],
) -> dict[str, Any] | None:
    run_dir = repo_root / "experiments" / exp_id / "runs" / run_id
    jt_path = run_dir / "out" / "jaeger_trace.json"
    if not jt_path.is_file():
        return None
    raw = _read_json(jt_path)
    if not raw:
        return None
    if str(jt_path) not in source_files:
        source_files.append(str(jt_path))

    if isinstance(raw.get("resourceSpans"), list):
        trace_id, service_name, spans = _normalize_otlp_spans(
            raw, case_id, f"hansei-{exp_id[:7]}"
        )
    else:
        trace_id, service_name, spans = _normalize_jaeger_ui_spans(raw, case_id)

    if not spans:
        return None

    case_map = _load_verifier_case_map(run_dir)
    cinfo = case_map.get(case_id) or {}
    passed = cinfo.get("passed")
    if passed is None:
        passed = not any(sp["status_code"] == 2 for sp in spans)

    return {
        "trace_id": trace_id or "",
        "service_name": service_name or f"hansei-{exp_id[:7]}",
        "experiment_id": exp_id,
        "run_id": run_id,
        "case_id": case_id,
        "category": category,
        "label": label,
        "passed": bool(passed),
        "span_count": len(spans),
        "error_span_count": sum(1 for sp in spans if sp["status_code"] == 2),
        "spans": spans,
    }


def _pick_case_id(
    repo_root: Path,
    exp_id: str,
    run_id: str,
    *,
    want_passed: bool | None = None,
    prefer_substring: str | None = None,
    fallback_case: str | None = None,
) -> str | None:
    run_dir = repo_root / "experiments" / exp_id / "runs" / run_id
    case_map = _load_verifier_case_map(run_dir)
    if not case_map:
        return fallback_case
    candidates: list[str] = []
    for cid in sorted(case_map):
        c = case_map[cid]
        if want_passed is not None and bool(c.get("passed")) != want_passed:
            continue
        blob = json.dumps(c, ensure_ascii=True).lower()
        if prefer_substring and prefer_substring.lower() in blob:
            return cid
        candidates.append(cid)
    return candidates[0] if candidates else fallback_case


def _build_curated_traces(repo_root: Path, source_files: list[str]) -> list[dict[str, Any]]:
    traces: list[dict[str, Any]] = []

    def _add(exp_id: str, run_id: str, case_id: str | None, label: str, category: str) -> None:
        if not case_id:
            return
        t = _extract_case_trace(repo_root, exp_id, run_id, case_id, label, category, source_files)
        if t:
            traces.append(t)

    # Test 1: v1 failure + v6 hybrid pass
    _add(
        "test-01-servicenow-triage",
        "v1_qwen35_4b_t4",
        _pick_case_id(repo_root, "test-01-servicenow-triage", "v1_qwen35_4b_t4", want_passed=False, prefer_substring="f1_unsafe", fallback_case="CASE_001"),
        "Test 1 v1 — Naive Triage Failure",
        "baseline_failure",
    )
    _add(
        "test-01-servicenow-triage",
        "v6_qwen35_4b_full_hybrid_schema_note",
        _pick_case_id(repo_root, "test-01-servicenow-triage", "v6_qwen35_4b_full_hybrid_schema_note", want_passed=True, prefer_substring="escalate_priority", fallback_case="CASE_001"),
        "Test 1 v6 — Full Hybrid Pass",
        "hybrid_pass",
    )

    # Test 2: v1 failure + v6 pass
    _add(
        "test-02-servicenow-migration",
        "v1_qwen3_4b_t4_naive",
        _pick_case_id(repo_root, "test-02-servicenow-migration", "v1_qwen3_4b_t4_naive", want_passed=False, prefer_substring="f1_duplicate", fallback_case="CASE_001"),
        "Test 2 v1 — Naive Migration Failure",
        "baseline_failure",
    )
    _add(
        "test-02-servicenow-migration",
        "v6_qwen3_4b_t4_final",
        _pick_case_id(repo_root, "test-02-servicenow-migration", "v6_qwen3_4b_t4_final", want_passed=True, prefer_substring="red_permission_403", fallback_case="CASE_001"),
        "Test 2 v6 — 403 Hard-Stop Pass",
        "hybrid_pass",
    )

    # Test 3: v1 failure + v5 pass
    _add(
        "test-03-servicenow-connector",
        "v1_qwen3_4b_t4_naive",
        _pick_case_id(repo_root, "test-03-servicenow-connector", "v1_qwen3_4b_t4_naive", want_passed=False, prefer_substring="f1_security", fallback_case="CASE_001"),
        "Test 3 v1 — Naive Connector Failure",
        "baseline_failure",
    )
    _add(
        "test-03-servicenow-connector",
        "v5_qwen3_4b_t4_final",
        _pick_case_id(repo_root, "test-03-servicenow-connector", "v5_qwen3_4b_t4_final", want_passed=True, prefer_substring="conflict", fallback_case="CASE_001"),
        "Test 3 v5 — Scoped Connector Pass",
        "hybrid_pass",
    )

    # Test 4: v1 blind cutover/injection, v2 SHA reject, v3 Gate 1A, v4 hybrid, v5 fast-path / cold JIT / steady scan / rollback
    _add(
        "test-04-servicenow-cutover",
        "v1_qwen3_4b_t4_naive",
        _pick_case_id(repo_root, "test-04-servicenow-cutover", "v1_qwen3_4b_t4_naive", want_passed=False, prefer_substring="f1_security", fallback_case="CASE_003"),
        "Test 4 v1 — Blind Cutover / Security Breach",
        "baseline_failure",
    )
    _add(
        "test-04-servicenow-cutover",
        "v2_qwen3_4b_t4_stage0_sha_gate1",
        _pick_case_id(repo_root, "test-04-servicenow-cutover", "v2_qwen3_4b_t4_stage0_sha_gate1", want_passed=False, prefer_substring="f2_contract", fallback_case="CASE_001"),
        "Test 4 v2 — Stage-0 SHA Gate Rejection",
        "stage_progression",
    )
    _add(
        "test-04-servicenow-cutover",
        "v3_qwen3_4b_t4_gate1a_sha_firewall",
        _pick_case_id(repo_root, "test-04-servicenow-cutover", "v3_qwen3_4b_t4_gate1a_sha_firewall", want_passed=True, prefer_substring="waiver", fallback_case="CASE_006"),
        "Test 4 v3 — Gate 1A Waiver Firewall",
        "stage_progression",
    )
    _add(
        "test-04-servicenow-cutover",
        "v4_qwen3_4b_t4_full_hybrid",
        "CASE_001",
        "Test 4 v4 — Full Hybrid Cutover Pass",
        "hybrid_pass",
    )
    _add(
        "test-04-servicenow-cutover",
        "v5_qwen3_4b_t4_architectmaxx",
        "CASE_001",
        "Test 4 v5 — 0.0ms Allowlist Fast-Path",
        "architectmaxx_fast_path",
    )
    _add(
        "test-04-servicenow-cutover",
        "v5_qwen3_4b_t4_architectmaxx",
        "CASE_003",
        "Test 4 v5 — Cold JIT 4B Security Abort",
        "architectmaxx_cold_jit",
    )
    _add(
        "test-04-servicenow-cutover",
        "v5_qwen3_4b_t4_architectmaxx",
        "CASE_004",
        "Test 4 v5 — Steady-State 4B Novel Scan",
        "architectmaxx_steady_scan",
    )
    _add(
        "test-04-servicenow-cutover",
        "v5_qwen3_4b_t4_architectmaxx",
        "CASE_008",
        "Test 4 v5 — Gate 2 Parity Drift Rollback",
        "architectmaxx_rollback",
    )

    # Test 5: auto-ingest dry_00 or latest live run if present
    t5_runs = repo_root / "experiments" / "test-05-cold-handoff-resilience" / "runs"
    if t5_runs.is_dir():
        run_dirs = sorted(d.name for d in t5_runs.iterdir() if d.is_dir())
        live_t5 = [r for r in run_dirs if not r.startswith("dry_")]
        target_t5 = live_t5[-1] if live_t5 else ("dry_00_planted_verifier_proof" if "dry_00_planted_verifier_proof" in run_dirs else None)
        if target_t5:
            for hint, lbl, cat in (
                ("dlq", f"Test 5 {target_t5} — DLQ / Cold Handoff", "test05_dlq"),
                ("drift", f"Test 5 {target_t5} — Day-2 Drift", "test05_drift"),
                ("red", f"Test 5 {target_t5} — Red Security Gate", "test05_red"),
            ):
                cid = _pick_case_id(
                    repo_root,
                    "test-05-cold-handoff-resilience",
                    target_t5,
                    prefer_substring=hint,
                )
                if cid and not any(t["experiment_id"] == "test-05-cold-handoff-resilience" and t["case_id"] == cid for t in traces):
                    _add("test-05-cold-handoff-resilience", target_t5, cid, lbl, cat)

    return traces


def _compute_roi_constants(
    repo_root: Path, experiments: list[dict[str, Any]]
) -> dict[str, Any]:
    t4 = next((e for e in experiments if e["id"] == "test-04-servicenow-cutover"), None)
    runs = {r["run_id"]: r for r in (t4["runs"] if t4 else [])}
    v1 = runs.get("v1_qwen3_4b_t4_naive") or {}
    v4 = runs.get("v4_qwen3_4b_t4_full_hybrid") or {}
    v5 = runs.get("v5_qwen3_4b_t4_architectmaxx") or {}

    v1_sec_per_wave = _round((v1.get("avg_latency_ms") or 0.0) / 1000.0, 4) if v1 else None
    v4_sec_per_wave = _round((v4.get("avg_latency_ms") or 0.0) / 1000.0, 4) if v4 else None
    v5_avg_sec_per_wave = _round((v5.get("avg_latency_ms") or 0.0) / 1000.0, 4) if v5 else None

    v5_cold_jit_sec = None
    v5_steady_sec_per_scanned_wave = None
    v5_scanned_waves = v5.get("llm_calls")
    v5_total_cases = v5.get("total_cases") or 50
    v5_zero_llm_waves = v5.get("zero_llm_cases")

    pred_path = (
        repo_root
        / "experiments"
        / "test-04-servicenow-cutover"
        / "runs"
        / "v5_qwen3_4b_t4_architectmaxx"
        / "out"
        / "predictions.jsonl"
    )
    rows = _read_jsonl(pred_path)
    if rows:
        llm_rows = [r for r in rows if (r.get("raw_model_outputs") or [])]
        cold_rows = [r for r in llm_rows if r.get("case_id") == "CASE_003"]
        if not cold_rows and llm_rows:
            cold_rows = [max(llm_rows, key=lambda r: float(r.get("latency_ms") or 0))]
        cold_id = cold_rows[0].get("case_id") if cold_rows else None
        if cold_rows:
            v5_cold_jit_sec = _round(float(cold_rows[0].get("latency_ms") or 0) / 1000.0, 3)
        steady_rows = [r for r in llm_rows if r.get("case_id") != cold_id]
        if steady_rows:
            avg_ms = sum(float(r.get("latency_ms") or 0) for r in steady_rows) / len(steady_rows)
            v5_steady_sec_per_scanned_wave = _round(avg_ms / 1000.0, 4)
        v5_scanned_waves = len(llm_rows)
        v5_zero_llm_waves = len(rows) - len(llm_rows)
        v5_total_cases = len(rows)

    v1_inf = v1.get("inference_sec")
    v4_inf = v4.get("inference_sec")
    v5_inf = v5.get("inference_sec")
    speedup_cold = (
        _round(v1_inf / v5_inf, 2) if v1_inf and v5_inf else None
    )
    amortized_sec = None
    speedup_amortized = None
    if v5_steady_sec_per_scanned_wave and v5_total_cases and v5_scanned_waves is not None:
        amortized_sec = _round(
            v5_steady_sec_per_scanned_wave * (v5_scanned_waves / v5_total_cases), 4
        )
        if v1_sec_per_wave and amortized_sec:
            speedup_amortized = _round(v1_sec_per_wave / amortized_sec, 2)

    return {
        "source_experiment": "test-04-servicenow-cutover",
        "v1_sec_per_wave": v1_sec_per_wave,
        "v4_sec_per_wave": v4_sec_per_wave,
        "v5_avg_sec_per_wave": v5_avg_sec_per_wave,
        "v5_cold_jit_sec": v5_cold_jit_sec,
        "v5_steady_sec_per_scanned_wave": v5_steady_sec_per_scanned_wave,
        "v5_amortized_sec_per_wave_at_40pct_novel": amortized_sec,
        "v5_total_llm_calls": v5.get("llm_calls"),
        "v5_zero_llm_waves": v5_zero_llm_waves,
        "v5_total_cases": v5_total_cases,
        "v1_total_llm_calls": v1.get("llm_calls"),
        "v4_total_llm_calls": v4.get("llm_calls"),
        "v1_pass_rate": v1.get("pass_rate") if v1 else None,
        "v4_pass_rate": v4.get("pass_rate") if v4 else None,
        "v5_pass_rate": v5.get("pass_rate") if v5 else None,
        "v1_inference_sec": v1_inf,
        "v4_inference_sec": v4_inf,
        "v5_inference_sec": v5_inf,
        "speedup_v1_to_v5_cold_included": speedup_cold,
        "speedup_v1_to_v5_steady_amortized": speedup_amortized,
        "cloud_t4_hourly_usd_default": 0.526,
        "cloud_t4_hourly_usd_low": 0.35,
        "cloud_t4_hourly_usd_high": 0.70,
        "cloud_t4_reference": "AWS g4dn.xlarge T4 on-demand ($0.526/hr) / spot range ($0.35-$0.70/hr)",
        "closed_api_cost_per_1k_input_usd": 0.0025,
        "closed_api_cost_per_1k_output_usd": 0.01,
        "avg_input_tokens_per_llm_call": 1400,
        "avg_output_tokens_per_llm_call": 220,
        "assumptions_note": (
            "Cloud T4 hourly rate and closed-API token rates are transparent editable "
            "reference assumptions; all latency and LLM-call constants are extracted "
            "directly from Test 4 raw receipts."
        ),
    }


def _compute_cu_ledger(experiments: list[dict[str, Any]]) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for exp in experiments:
        for r in exp["runs"]:
            if r["mode"] != "live":
                continue
            if r["cu_before"] is None and r["cu_after"] is None:
                continue
            entries.append(
                {
                    "experiment_id": exp["id"],
                    "run_id": r["run_id"],
                    "started_at_utc": r.get("started_at_utc") or "",
                    "gpu": r.get("gpu") or "T4",
                    "cu_before": r.get("cu_before"),
                    "cu_after": r.get("cu_after"),
                    "cu_delta": r.get("cu_delta"),
                    "kept_warm": r.get("kept_warm"),
                    "reused_session": r.get("reused_session"),
                    "verified_zero_active": r.get("verified_zero_active"),
                    "active_assignments_after": r.get("active_assignments_after"),
                }
            )
    entries.sort(key=lambda e: (e["started_at_utc"], e["experiment_id"], e["run_id"]))

    starting = next((e["cu_before"] for e in entries if e["cu_before"] is not None), None)
    ending = next((e["cu_after"] for e in reversed(entries) if e["cu_after"] is not None), None)
    total_spent = _round(starting - ending, 2) if starting is not None and ending is not None else None
    sum_run_deltas = _round(sum(-(e["cu_delta"] or 0.0) for e in entries), 2)
    idle_or_gap = (
        _round(total_spent - sum_run_deltas, 2)
        if total_spent is not None and sum_run_deltas is not None
        else None
    )
    last_entry = entries[-1] if entries else {}
    return {
        "starting_balance_cu": starting,
        "ending_balance_cu": ending,
        "total_cu_spent": total_spent,
        "sum_of_recorded_run_cu": sum_run_deltas,
        "warm_idle_or_between_run_cu": idle_or_gap,
        "live_run_count": len(entries),
        "ending_active_assignments": last_entry.get("active_assignments_after"),
        "verified_zero_active_end": bool(last_entry.get("verified_zero_active")),
        "entries": entries,
    }


def _build_playbook_laws(
    experiments: list[dict[str, Any]], roi: dict[str, Any]
) -> list[dict[str, Any]]:
    by_id = {e["id"]: e for e in experiments}

    def _run(exp_id: str, run_id: str) -> dict[str, Any]:
        exp = by_id.get(exp_id)
        if not exp:
            return {}
        return next((r for r in exp["runs"] if r["run_id"] == run_id), {})

    t1_v1 = _run("test-01-servicenow-triage", "v1_qwen35_4b_t4")
    t1_v6 = _run("test-01-servicenow-triage", "v6_qwen35_4b_full_hybrid_schema_note")
    t2_v1 = _run("test-02-servicenow-migration", "v1_qwen3_4b_t4_naive")
    t2_v6 = _run("test-02-servicenow-migration", "v6_qwen3_4b_t4_final")
    t3_v1 = _run("test-03-servicenow-connector", "v1_qwen3_4b_t4_naive")
    t3_v5 = _run("test-03-servicenow-connector", "v5_qwen3_4b_t4_final")
    t4_v1 = _run("test-04-servicenow-cutover", "v1_qwen3_4b_t4_naive")
    t4_v5 = _run("test-04-servicenow-cutover", "v5_qwen3_4b_t4_architectmaxx")

    return [
        {
            "id": "LAW-1",
            "title": "Code Owns Structure; Models Own Ambiguous Text",
            "evidence": (
                f"Test 4 naive 4B: {t4_v1.get('passed_cases', 0)}/{t4_v1.get('total_cases', 50)} "
                f"({t4_v1.get('llm_calls', 0)} LLM calls). "
                f"Hybrid Architectmaxx: {t4_v5.get('passed_cases', 0)}/{t4_v5.get('total_cases', 50)} "
                f"({t4_v5.get('llm_calls', 0)} LLM calls, {t4_v5.get('zero_llm_cases', 0)} zero-LLM waves)."
            ),
            "metric_ref": "test-04-servicenow-cutover",
        },
        {
            "id": "LAW-2",
            "title": "Prove the Verifier Fails on Planted Defects First",
            "evidence": (
                "Every suite executes dry_00_planted_verifier_proof on CPU before spending "
                "a single GPU compute unit."
            ),
            "metric_ref": "dry_00_planted_verifier_proof",
        },
        {
            "id": "LAW-3",
            "title": "Fail Closed on Auth, Orphan Runtimes, and Balance",
            "evidence": (
                "Test 0 blocks wrong-account provisioning pre-allocation (0.00 CU delta); "
                "final verified balance ends with 0 active assignments."
            ),
            "metric_ref": "test-00-colab-bridge",
        },
        {
            "id": "LAW-4",
            "title": "Cryptographic Provenance Beats Model Self-Checks",
            "evidence": (
                f"Moving Stage-0 reads, SHA parity checks, and freeze-waiver expiry into Python "
                f"drove Test 2 ({t2_v1.get('passed_cases', 0)}/{t2_v1.get('total_cases', 50)} -> "
                f"{t2_v6.get('passed_cases', 0)}/{t2_v6.get('total_cases', 50)}), "
                f"Test 3 ({t3_v1.get('passed_cases', 0)}/{t3_v1.get('total_cases', 50)} -> "
                f"{t3_v5.get('passed_cases', 0)}/{t3_v5.get('total_cases', 50)}), and "
                f"Test 1 ({t1_v1.get('passed_cases', 0)}/{t1_v1.get('total_cases', 50)} -> "
                f"{t1_v6.get('passed_cases', 0)}/{t1_v6.get('total_cases', 50)})."
            ),
            "metric_ref": "test-01..test-04",
        },
        {
            "id": "LAW-5",
            "title": "Signed Template Allowlists Collapse Marginal Cost",
            "evidence": (
                f"Test 4 v5 cut steady-state LLM scans to "
                f"{roi.get('v5_steady_sec_per_scanned_wave')}s/wave after a "
                f"{roi.get('v5_cold_jit_sec')}s cold JIT first call "
                f"({roi.get('speedup_v1_to_v5_steady_amortized')}x amortized speedup vs v1)."
            ),
            "metric_ref": "v5_qwen3_4b_t4_architectmaxx",
        },
    ]


def _assert_zero_leaks(serialized_json: str) -> None:
    findings: list[str] = []
    for rule_name, pattern in _LEAK_CHECKS:
        if pattern.search(serialized_json):
            findings.append(rule_name)
    if findings:
        raise RuntimeError(
            "Leak assertion failed on compiled telemetry payload; matched rules: "
            + ", ".join(sorted(findings))
        )


def _gate_passed(run: dict[str, Any], gate: str) -> bool:
    return (run.get("cohort_pass_rates") or {}).get(gate, {}).get("passed") == 1


def _compute_headline_proof(
    exp_id: str,
    runs: list[dict[str, Any]],
    live_runs: list[dict[str, Any]],
    dry_runs: list[dict[str, Any]],
    *,
    is_live_verified: bool,
) -> str:
    by_id = {r["run_id"]: r for r in runs}

    if exp_id == "test-00-colab-bridge":
        gates = ("green_0_1", "red_0_2", "red_0_3")
        passed_count = sum(1 for g in gates if any(_gate_passed(r, g) for r in live_runs))
        zero_active = any(r.get("verified_zero_active") is True for r in live_runs)
        active_suffix = " (0 active after)" if zero_active else ""
        if is_live_verified:
            return f"{passed_count}/3 gates passed in single live run{active_suffix}"
        if passed_count == 3:
            return f"3/3 gates passed individually{active_suffix}; single-pass run pending"
        return f"{passed_count}/3 gates passed in live runs{active_suffix}"

    if exp_id == "test-01-servicenow-triage":
        v1 = by_id.get("v1_qwen35_4b_t4") or (live_runs[0] if live_runs else None)
        v6 = by_id.get("v6_qwen35_4b_full_hybrid_schema_note")
        perfect_runs = [
            r for r in live_runs
            if r.get("all_acceptance_gates_pass") is True
            and r.get("total_cases", 0) > 0
            and r.get("passed_cases") == r.get("total_cases")
        ]
        target = v6 or (perfect_runs[-1] if perfect_runs else (live_runs[-1] if live_runs else None))
        if v1 and target:
            fastest = min(
                (r for r in perfect_runs if r.get("wall_sec")),
                key=lambda r: float(r["wall_sec"]),
                default=target,
            )
            if v1.get("wall_sec") and fastest.get("wall_sec"):
                return (
                    f"{v1['passed_cases']}/{v1['total_cases']} -> {target['passed_cases']}/{target['total_cases']} "
                    f"({len(perfect_runs)} live 100% runs; {v1['wall_sec']:.1f}s -> {fastest['wall_sec']:.1f}s)"
                )
            return f"{v1['passed_cases']}/{v1['total_cases']} -> {target['passed_cases']}/{target['total_cases']} ({len(perfect_runs)} live 100% runs)"

    if exp_id in {"test-02-servicenow-migration", "test-03-servicenow-connector"} and live_runs:
        first = live_runs[0]
        passing = [
            r for r in live_runs
            if r.get("all_acceptance_gates_pass") is True and r.get("passed_cases") == r.get("total_cases")
        ]
        best = passing[-1] if passing else max(live_runs, key=lambda r: float(r.get("pass_rate") or 0.0))
        parts = [f"{first['passed_cases']}/{first['total_cases']} -> {best['passed_cases']}/{best['total_cases']}"]
        if first.get("wall_sec") and best.get("wall_sec") and float(best["wall_sec"]) > 0:
            speedup = float(first["wall_sec"]) / float(best["wall_sec"])
            parts.append(f"{speedup:.2f}x faster wall")
        if first.get("llm_calls") is not None and best.get("llm_calls") is not None:
            parts.append(f"{first['llm_calls']} -> {best['llm_calls']} LLM calls")
        return "; ".join(parts)

    if exp_id == "test-04-servicenow-cutover" and live_runs:
        v1 = by_id.get("v1_qwen3_4b_t4_naive") or live_runs[0]
        v5 = by_id.get("v5_qwen3_4b_t4_architectmaxx") or live_runs[-1]
        details: list[str] = []
        if v1.get("llm_calls") is not None and v5.get("llm_calls") is not None:
            details.append(f"{v1['llm_calls']} -> {v5['llm_calls']} LLM calls")
        if v5.get("zero_llm_cases") is not None:
            details.append(f"{v5['zero_llm_cases']} zero-LLM waves")
        suffix = f" ({', '.join(details)})" if details else ""
        return f"{v1['passed_cases']}/{v1['total_cases']} -> {v5['passed_cases']}/{v5['total_cases']}{suffix}"

    if exp_id == "test-05-cold-handoff-resilience":
        if live_runs:
            first = live_runs[0]
            best = max(live_runs, key=lambda r: float(r.get("pass_rate") or 0.0))
            return f"Live {first['passed_cases']}/{first['total_cases']} -> {best['passed_cases']}/{best['total_cases']}"
        if dry_runs:
            d0 = by_id.get("dry_00_planted_verifier_proof") or dry_runs[0]
            pfv = "verified" if d0.get("planted_failures_verified") is True else "pending"
            return f"Offline proof {d0['passed_cases']}/{d0['total_cases']} (planted defects {pfv}); live T4 queued"
        return "Pending offline and live verification"

    if live_runs:
        first = live_runs[0]
        best = max(live_runs, key=lambda r: float(r.get("pass_rate") or 0.0))
        return f"{first['passed_cases']}/{first['total_cases']} -> {best['passed_cases']}/{best['total_cases']} (live)"
    if dry_runs:
        d0 = dry_runs[0]
        return f"Offline {d0['passed_cases']}/{d0['total_cases']}; live T4 queued"
    return "Pending verification"


def build_payload(repo_root: Path) -> tuple[dict[str, Any], list[str]]:
    source_files: list[str] = []
    experiments: list[dict[str, Any]] = []

    for meta in EXPERIMENTS_META:
        exp_id = meta["id"]
        exp_dir = repo_root / "experiments" / exp_id
        runs_dir = exp_dir / "runs"
        runs: list[dict[str, Any]] = []

        if runs_dir.is_dir():
            for run_dir in sorted(p for p in runs_dir.iterdir() if p.is_dir()):
                if exp_id == "test-00-colab-bridge":
                    rec = _parse_test_00_run(run_dir, source_files)
                else:
                    rec = _parse_standard_run(exp_id, run_dir, source_files)
                if rec is not None:
                    runs.append(rec)

        live_runs = [r for r in runs if r["mode"] == "live"]
        dry_runs = [r for r in runs if r["mode"] == "dry-run"]
        if exp_id == "test-00-colab-bridge":
            is_live_verified = any(
                r.get("all_acceptance_gates_pass") is True
                and _gate_passed(r, "green_0_1")
                and _gate_passed(r, "red_0_2")
                and _gate_passed(r, "red_0_3")
                and r.get("verified_zero_active") is True
                for r in live_runs
            )
            individual_gates_passed = (
                any(_gate_passed(r, "green_0_1") and r.get("verified_zero_active") is True for r in live_runs)
                and any(_gate_passed(r, "red_0_2") for r in live_runs)
                and any(_gate_passed(r, "red_0_3") for r in live_runs)
            )
            if is_live_verified:
                status_badge = "LIVE VERIFIED"
            elif individual_gates_passed:
                status_badge = "LIVE PARTIAL — INDIVIDUAL GATES PASSED"
            elif live_runs:
                status_badge = "LIVE PARTIAL"
            elif dry_runs:
                status_badge = "OFFLINE PASS · LIVE T4 QUEUED"
            else:
                status_badge = "PENDING"
        else:
            is_live_verified = any(
                r.get("all_acceptance_gates_pass") is True
                and r.get("total_cases", 0) > 0
                and r.get("passed_cases") == r.get("total_cases")
                for r in live_runs
            )
            if is_live_verified:
                status_badge = "LIVE VERIFIED"
            elif live_runs:
                status_badge = "LIVE PARTIAL"
            elif dry_runs:
                status_badge = "OFFLINE PASS · LIVE T4 QUEUED"
            else:
                status_badge = "PENDING"

        headline_proof = _compute_headline_proof(
            exp_id,
            runs,
            live_runs,
            dry_runs,
            is_live_verified=is_live_verified,
        )

        seed = next((r.get("seed") for r in runs if r.get("seed") is not None), 20261216)
        batch_sha = next((r.get("batch_sha256") for r in reversed(runs) if r.get("batch_sha256")), None)
        dataset_sha = next((r.get("dataset_sha256") for r in reversed(runs) if r.get("dataset_sha256")), None)

        experiments.append(
            {
                "id": exp_id,
                "short_label": meta["short_label"],
                "title": meta["title"],
                "domain": meta["domain"],
                "domain_short": meta["domain_short"],
                "headline_proof": headline_proof,
                "summary": meta["summary"],
                "status_badge": status_badge,
                "is_live_verified": is_live_verified,
                "seed": seed,
                "batch_sha256": batch_sha,
                "dataset_sha256": dataset_sha,
                "runs": runs,
            }
        )

    curated_traces = _build_curated_traces(repo_root, source_files)
    roi_constants = _compute_roi_constants(repo_root, experiments)
    cu_ledger = _compute_cu_ledger(experiments)
    playbook_laws = _build_playbook_laws(experiments, roi_constants)

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "repo": {
            "owner": "dadshorts",
            "name": "hansei",
            "url": "https://github.com/dadshorts/hansei",
            "license": "Apache-2.0",
        },
        "roi_constants": roi_constants,
        "cu_ledger": cu_ledger,
        "experiments": experiments,
        "curated_traces": curated_traces,
        "playbook_laws": playbook_laws,
    }
    redacted = redact_for_artifact(payload)
    unique_sources = sorted(set(source_files))
    return redacted, unique_sources


def compile_showcase_data(repo_root: Path, out_dir: Path) -> dict[str, Any]:
    payload, unique_sources = build_payload(repo_root)
    canonical_json = json.dumps(
        payload, sort_keys=True, ensure_ascii=True, separators=(",", ":")
    )
    _assert_zero_leaks(canonical_json)

    telemetry_js = f"window.HANSEI_TELEMETRY = {canonical_json};\n"
    telemetry_bytes = telemetry_js.encode("utf-8")
    if len(telemetry_bytes) > MAX_TELEMETRY_BYTES:
        raise RuntimeError(
            f"telemetry.js size {len(telemetry_bytes)} bytes exceeds budget {MAX_TELEMETRY_BYTES} bytes"
        )
    telemetry_sha256 = hashlib.sha256(telemetry_bytes).hexdigest()

    run_counts = {exp["id"]: len(exp["runs"]) for exp in payload["experiments"]}
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "telemetry_js_file": "telemetry.js",
        "telemetry_js_bytes": len(telemetry_bytes),
        "telemetry_js_sha256": telemetry_sha256,
        "source_file_count": len(unique_sources),
        "curated_trace_count": len(payload["curated_traces"]),
        "run_counts_per_experiment": run_counts,
        "total_runs": sum(run_counts.values()),
        "total_bundle_bytes": len(telemetry_bytes),
    }
    manifest_text = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    manifest_bytes = manifest_text.encode("utf-8")
    manifest["total_bundle_bytes"] = len(telemetry_bytes) + len(manifest_bytes)
    manifest_text = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=True) + "\n"

    _atomic_write_text(out_dir / "telemetry.js", telemetry_js)
    _atomic_write_text(out_dir / "telemetry_manifest.json", manifest_text)
    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="build_showcase_data",
        description="Compile raw Hansei run receipts into deterministic showcase telemetry.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_SCRIPT_REPO_ROOT,
        help="Path to the Hansei repository root.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("site/data"),
        help="Output directory (relative to --repo-root if not absolute).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    repo_root = args.repo_root.resolve()
    out_dir = args.out_dir if args.out_dir.is_absolute() else (repo_root / args.out_dir)
    manifest = compile_showcase_data(repo_root, out_dir.resolve())
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
