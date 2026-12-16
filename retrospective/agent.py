"""Read a failure log and write a retrospective using the offline classifier.

The prompt file is rendered into the run directory for a later model. This
module does not call a model and does not call the network.
"""

from __future__ import annotations

from pathlib import Path

from failure_log.logger import read_jsonl, write_json
from retrospective.classify import CLASSES, classify

PROMPT_PATH = Path(__file__).with_name("prompt.md")


def render_prompt(failure_log_path: Path) -> str:
    template = PROMPT_PATH.read_text(encoding="utf-8")
    return template.replace("{{failure_log_path}}", str(failure_log_path))


def build_retrospective(run_id: str, failure_log_path: Path) -> dict:
    rows = read_jsonl(failure_log_path)
    findings = []
    for row in rows:
        root_class = classify(row["cause_code"], row["cause"])
        if root_class not in CLASSES:
            raise ValueError(f"classifier returned an unknown class: {root_class}")
        logged = row.get("root_cause_class")
        if logged is not None and logged != root_class:
            raise ValueError(
                f"{row.get('case_id')}: log class {logged!r} disagrees with "
                f"fallback class {root_class!r}"
            )
        findings.append(
            {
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
            "Classified by the deterministic offline fallback. "
            "No model was called."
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
