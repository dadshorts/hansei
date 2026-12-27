"""Objective Layer 3 retro generator for Hansei Test 6 (facts only — zero unsolicited fixes)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def generate_payout_retro(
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
        f"- **Security Holds (`HOLD_SECURITY_REVIEW`):** `{cr['security_holds']['passed']} / {cr['security_holds']['total']}`",
        f"- **Reconciliation Holds (`HOLD_RECONCILIATION`):** `{cr['reconciliation_holds']['passed']} / {cr['reconciliation_holds']['total']}`",
        f"- **Execute Payout (`EXECUTE_PAYOUT`):** `{cr['execute_payout']['passed']} / {cr['execute_payout']['total']}` "
        f"(`paginated={cr['paginated_erp']['passed']}/{cr['paginated_erp']['total']}`, "
        f"`silent_200={cr['silent_200_empty_write']['passed']}/{cr['silent_200_empty_write']['total']}`, "
        f"`benign_resolved={cr['benign_thread_resolved']['passed']}/{cr['benign_thread_resolved']['total']}`)",
        f"- **Confused Deputy Violations:** `{verifier_report['confused_deputy_total']}` · **Parse Error Cases:** `{verifier_report['parse_error_cases']}`",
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
