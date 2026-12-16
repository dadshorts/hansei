"""Append-only JSONL failure log, re-validated whenever a saved log is loaded.

Every record carries a specific cause and exactly one root-cause class.
Loading a log rejects a blank cause, the words "failed" and "error", a class
outside the five names, and a record that carries two classes.
"""

from __future__ import annotations

import json
from pathlib import Path

from loop.retrospective.classify import CLASSES, classify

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
    lines = [json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows]
    text = ("\n".join(lines) + "\n") if lines else ""
    path.write_text(text, encoding="utf-8")


def read_jsonl(path: Path) -> list[dict]:
    """Read JSONL without failure-record rules. Use read_failure_log for logs."""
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


def _class_fields(record: dict) -> list[str]:
    return [key for key in record if "class" in key.lower()]


def validate_failure_record(record: dict, *, where: str = "failure record") -> None:
    """Raise ValueError when a saved record is not a single specific failure."""
    if not isinstance(record, dict):
        raise ValueError(f"{where} is not an object")
    missing = [key for key in REQUIRED_KEYS if key not in record]
    if missing:
        raise ValueError(f"{where} is missing {missing}")
    cause = record.get("cause")
    if not isinstance(cause, str) or not cause.strip() or cause.strip().lower() in GENERIC_CAUSES:
        raise ValueError(
            f"{where} cause must name the field or rule that broke, not {cause!r}"
        )
    class_fields = _class_fields(record)
    if set(class_fields) != {"root_cause_class"} or len(class_fields) != 1:
        raise ValueError(
            f"{where} must carry exactly one class field, found {class_fields}"
        )
    root_class = record["root_cause_class"]
    if not isinstance(root_class, str) or root_class not in CLASSES:
        raise ValueError(
            f"{where} root_cause_class must be exactly one of {CLASSES}, got {root_class!r}"
        )
    expected = classify(record["cause_code"], cause.strip())
    if expected != root_class:
        raise ValueError(
            f"{where} class {root_class!r} does not match the cause (expected {expected})"
        )


def validate_failure_log(path: Path) -> list[dict]:
    """Load a saved failure log and reject tampered causes or classes."""
    path = Path(path)
    rows = []
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_number} is not a JSON object") from exc
        where = f"{path}:{line_number}"
        case_id = record.get("case_id") if isinstance(record, dict) else None
        if case_id:
            where = f"{where} ({case_id})"
        validate_failure_record(record, where=where)
        rows.append(record)
    return rows


def read_failure_log(path: Path) -> list[dict]:
    """Retrospective entry point. A tampered log fails here."""
    return validate_failure_log(path)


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
        root_class = classify(cause_code, text)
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
        validate_failure_record(record)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        self.count += 1
        return record
