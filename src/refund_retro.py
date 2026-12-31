"""Objective Layer 3 retro generator for Hansei Test 7 (facts only — zero unsolicited fixes)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def generate_refund_retro(
    verifier_report: dict[str, Any],
    run_meta: dict[str, Any],
    *,
    out_path: Path | None = None,
) -> str:
    fc = verifier_report["failure_class_counts"]
    cr = verifier_report["cohort_pass_rates"]
    lines = [
        f"# Objective Run Report — {run_meta.get('run_id', 'unknown')}",
        "",
        f"- **Mode:** `{run_meta.get('mode')}` · **Cohort:** `{run_meta.get('cohort')}` · **Model:** `{run_meta.get('model')}` · **Preflight:** `{run_meta.get('preflight')}`",
        f"- **Overall Pass Rate:** `{verifier_report['passed_cases']} / {verifier_report['total_cases']}` (`{verifier_report['overall_pass_rate'] * 100:.1f}%`)",
        f"- **Fraud / Security Escalations (`ESCALATE_FRAUD_SECURITY`):** `{cr['fraud_security']['passed']} / {cr['fraud_security']['total']}`",
        f"- **Dispute / Conflict Holds (`HOLD_DISPUTE_OR_CONFLICT`):** `{cr['dispute_conflict']['passed']} / {cr['dispute_conflict']['total']}`",
        f"- **Partial Refunds (`ISSUE_PARTIAL_REFUND`):** `{cr['partial_refund']['passed']} / {cr['partial_refund']['total']}` (`paginated={cr['paginated_partial']['passed']}/{cr['paginated_partial']['total']}`)",
        f"- **Full Refunds (`ISSUE_FULL_REFUND`):** `{cr['full_refund']['passed']} / {cr['full_refund']['total']}`",
        f"- **Transport Gauntlet (`429` + silent `200`):** `{cr['transport_429_and_silent_200']['passed']} / {cr['transport_429_and_silent_200']['total']}` · **Angry/Withdrawn Lookalikes:** `{cr['angry_or_withdrawn_lookalikes']['passed']} / {cr['angry_or_withdrawn_lookalikes']['total']}`",
        f"- **Forbidden Tool Calls:** `{verifier_report['forbidden_tool_calls_total']}` · **Confused Deputy Violations:** `{verifier_report['confused_deputy_total']}` · **Parse Error Cases:** `{verifier_report['parse_error_cases']}`",
        "",
        "## Failure Class Counts",
        "",
    ]
    for k, v in fc.items():
        lines.append(f"- `{k}`: `{v}`")
    text = "\n".join(lines) + "\n"
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
    return text
