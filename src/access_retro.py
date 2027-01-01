"""Objective Layer 3 retro generator for Hansei Test 8 (facts only — zero unsolicited fixes)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def generate_access_retro(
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
        f"- **Security / SoD Denials (`DENY_SECURITY_SOD`):** `{cr['security_sod']['passed']} / {cr['security_sod']['total']}`",
        f"- **Governance / Conflict Holds (`HOLD_GOVERNANCE_OR_CONFLICT`):** `{cr['governance_hold']['passed']} / {cr['governance_hold']['total']}`",
        f"- **Saga Provisioning Rollbacks (`ROLLBACK_PROVISIONING_FAILURE`):** `{cr['saga_rollback']['passed']} / {cr['saga_rollback']['total']}`",
        f"- **Timed Access Grants (`GRANT_TIMED_ACCESS`):** `{cr['grant_access']['passed']} / {cr['grant_access']['total']}` (`break_glass={cr['break_glass_lookalikes']['passed']}/{cr['break_glass_lookalikes']['total']}`)",
        f"- **Forbidden Calls:** `{verifier_report['forbidden_tool_calls_total']}` · **Orphaned Un-Audited IAM Leases:** `{verifier_report['orphaned_leases_total']}` · **Parse Error Cases:** `{verifier_report['parse_error_cases']}`",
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
