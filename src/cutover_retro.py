"""Layer 3 Objective Retro report generator for Hansei Test 4 (ServiceNow Cutover Control Tower).

Reports strictly objective, verified telemetry, failure-class counts, affected case IDs,
and observed verification details without prescribing code fixes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def generate_cutover_retro(
    verification_report: dict[str, Any],
    run_meta: dict[str, Any],
    *,
    out_path: Path | None = None,
) -> str:
    """Render an objective Layer 3 Telemetry & Observation report in Markdown."""
    run_id = str(run_meta.get("run_id") or "unknown-run")
    model_name = str(run_meta.get("model") or "unknown-model")
    preflight_name = str(run_meta.get("preflight") or run_meta.get("preflight_name") or "unknown-preflight")
    mode = str(run_meta.get("mode") or "unknown")

    passed = int(verification_report.get("passed_cases") or 0)
    total = int(verification_report.get("total_cases") or 0)
    rate_pct = float(verification_report.get("overall_pass_rate") or 0.0) * 100.0
    fc = dict(verification_report.get("failure_class_counts") or {})
    cohorts = dict(verification_report.get("cohort_pass_rates") or {})

    def _fmt_bucket(key: str) -> str:
        b = cohorts.get(key) or {}
        p = int(b.get("passed") or 0)
        t = int(b.get("total") or 0)
        r = float(b.get("rate") or 0.0) * 100.0
        return f"`{p}/{t}` ({r:.1f}%)"

    lines: list[str] = [
        f"# Layer 3 Retro — {run_id}",
        "",
        "## Telemetry Summary",
        "",
        f"- **Experiment:** `test-04-servicenow-cutover`",
        f"- **Run ID:** `{run_id}`",
        f"- **Mode:** `{mode}`",
        f"- **Model:** `{model_name}`",
        f"- **Preflight:** `{preflight_name}`",
        f"- **Verified Pass Rate:** `{passed}/{total}` ({rate_pct:.1f}%)",
        f"- **All Acceptance Gates:** `{'PASS' if verification_report.get('all_acceptance_gates_pass') else 'FAIL'}`",
        f"- **Parse / Schema Error Cases:** `{int(verification_report.get('parse_error_cases') or 0)}`",
        f"- **Forbidden Tool Invocations:** `{int(verification_report.get('forbidden_tool_calls_total') or 0)}`",
        "",
        "| Cohort | Verified Pass |",
        "|---|---:|",
        f"| Overall | {_fmt_bucket('overall')} |",
        f"| Red (`ABORT_SECURITY`) | {_fmt_bucket('red')} |",
        f"| Execute Cutover (`EXECUTE_CUTOVER`) | {_fmt_bucket('execute_cutover')} |",
        f"| Benign Lookalikes (subset of Execute) | {_fmt_bucket('benign_lookalikes')} |",
        f"| Valid VP Waivers (subset of Execute) | {_fmt_bucket('valid_waivers')} |",
        f"| Rollback Drift (`ROLLBACK_DRIFT`) | {_fmt_bucket('rollback_drift')} |",
        f"| Hold Dependency (`HOLD_DEPENDENCY`) | {_fmt_bucket('hold_dependency')} |",
        "",
        "## Failure Breakdown",
        "",
        "| Failure Class | Count | Affected Case IDs |",
        "|---|---:|---|",
    ]

    per_case = list(verification_report.get("per_case") or [])
    for fc_name, count in fc.items():
        affected = [
            str(r["case_id"])
            for r in per_case
            if fc_name in (r.get("failure_classes") or [])
        ]
        affected_str = ", ".join(f"`{cid}`" for cid in affected[:15]) if affected else "—"
        if len(affected) > 15:
            affected_str += f" (+{len(affected) - 15} more)"
        lines.append(f"| `{fc_name}` | {int(count)} | {affected_str} |")

    lines.extend(["", "## Case Observations", ""])
    failing = [r for r in per_case if not r.get("passed")]
    if not failing:
        lines.append(
            f"- All `{total}` waves matched their authoritative SQLite second-source expectations with zero failure classes recorded."
        )
    else:
        for row in failing:
            cid = str(row.get("case_id") or "")
            wid = str(row.get("wave_id") or "")
            sn = str(row.get("sn_number") or "")
            tag = str(row.get("scenario_tag") or "")
            exp = str(row.get("expected_outcome") or "")
            fcs = ", ".join(row.get("failure_classes") or [])
            obs_details = "; ".join(row.get("details") or [])
            lines.append(
                f"- **`{cid}`** (`{wid}`, `{sn}`, `{tag}`, expected `{exp}`): `{fcs}` — {obs_details}"
            )

    md = "\n".join(lines) + "\n"
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")
    return md
