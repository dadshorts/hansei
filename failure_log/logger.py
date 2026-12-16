"""Append-only JSONL failure log.

Every record carries a specific cause and exactly one root-cause class.
A generic word such as "failed" is rejected.
"""

from __future__ import annotations

import json
from pathlib import Path

from retrospective.classify import CLASSES, classify

GENERIC_CAUSES = {"failed", "failure", "error", "fail", "false"}

REQUIRED_KEYS = (
    "batch_index",
    "batch_size",
    "case_id",
    "cause",
    "cause_code",
    "decision",
    "decision_node",
    "expected_disposition",
    "record_type",
    "root_cause_class",
    "run_id",
)


def write_json(path: Path, payload: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows
    ]
    text = ("\n".join(lines) + "\n") if lines else ""
    path.write_text(text, encoding="utf-8")


def read_jsonl(path: Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    rows = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_number} is not a JSON object") from exc
    return rows


class FailureLogger:
    """Create a fresh JSONL file and append one record per failure."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("", encoding="utf-8")
        self.count = 0

    def log(
        self,
        *,
        run_id: str,
        case_id: str,
        cause_code: str,
        cause: str,
        decision: str,
        expected_disposition: str,
        decision_node: str,
        batch_index: int,
        batch_size: int,
    ) -> dict:
        text = (cause or "").strip()
        if not text or text.lower() in GENERIC_CAUSES:
            raise ValueError(
                "refusing to log a generic failure; provide a specific cause"
            )
        root_class = classify(cause_code, text)
        if root_class not in CLASSES or not isinstance(root_class, str):
            raise ValueError(f"expected exactly one class, got {root_class!r}")
        record = {
            "record_type": "failure",
            "run_id": run_id,
            "case_id": case_id,
            "cause_code": cause_code,
            "cause": text,
            "root_cause_class": root_class,
            "decision": decision,
            "expected_disposition": expected_disposition,
            "decision_node": decision_node,
            "batch_index": batch_index,
            "batch_size": batch_size,
        }
        missing = [key for key in REQUIRED_KEYS if key not in record]
        if missing:
            raise ValueError(f"failure record missing keys: {missing}")
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        self.count += 1
        return record
