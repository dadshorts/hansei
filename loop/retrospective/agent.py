"""Read a failure log and write a retrospective using the offline classifier.

Each finding gets a stable id, `{run_id}-F003`, from its position in the log.
The prompt file is rendered into the run directory for a later model. This
module does not call a model and does not call the network.
"""

from __future__ import annotations

from pathlib import Path

from loop.failure_log.logger import read_failure_log, write_json
from loop.retrospective.classify import CLASSES, classify

PROMPT_PATH = Path(__file__).with_name("prompt.md")


def finding_id(run_id: str, index: int) -> str:
    """Stable id. Index is 1-based and follows the failure-log order."""
    return f"{run_id}-F{index:03d}"


def render_prompt(failure_log_path: Path) -> str:
    template = PROMPT_PATH.read_text(encoding="utf-8")
    return template.replace("{{failure_log_path}}", str(failure_log_path))


def build_retrospective(run_id: str, failure_log_path: Path) -> dict:
    rows = read_failure_log(failure_log_path)
    findings = []
    for index, row in enumerate(rows, start=1):
        root_class = classify(row["cause_code"], row["cause"])
        if root_class not in CLASSES:
            raise ValueError(f"classifier returned an unknown class: {root_class}")
        if row.get("root_cause_class") != root_class:
            raise ValueError(
                f"{row.get('case_id')}: log class {row.get('root_cause_class')!r} "
                f"disagrees with fallback class {root_class!r}"
            )
        findings.append(
            {
                "id": finding_id(run_id, index),
                "case_id": row["case_id"],
                "cause_code": row["cause_code"],
                "cause": row["cause"],
                "root_cause_class": root_class,
            }
        )
    return {
        "run_id": run_id,
        "classifier": "deterministic-fallback",
        "model": None,
        "failure_count": len(findings),
        "findings": findings,
        "classes_used": sorted({item["root_cause_class"] for item in findings}),
        "note": (
            "Classified by the deterministic offline fallback. No model was called."
            if findings
            else "No failures to classify."
        ),
    }


def write_retrospective(run_id: str, failure_log_path: Path, out_path: Path) -> dict:
    retrospective = build_retrospective(run_id, failure_log_path)
    write_json(out_path, retrospective)
    rendered = out_path.with_name("retrospective_prompt.md")
    rendered.write_text(render_prompt(failure_log_path), encoding="utf-8")
    return retrospective
