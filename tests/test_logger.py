"""Failure logs stay specific, and a saved log is checked again on load."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from loop.failure_log.logger import (
    GENERIC_CAUSES,
    REQUIRED_KEYS,
    FailureLogger,
    validate_failure_log,
)
from loop.retrospective.agent import build_retrospective
from loop.retrospective.classify import CLASSES

ROOT = Path(__file__).resolve().parents[1]


def _log(path):
    logger = FailureLogger(path)
    logger.log(
        run_id="run_01",
        case_id="EXP-0001",
        cause_code="bad_field_mapping",
        cause="bad field mapping: category code 'OLD-99' is not in the policy map",
        decision="approve",
        expected_disposition="reject",
        decision_node="deterministic-stub",
        batch_index=0,
        batch_size=50,
    )
    return logger


def test_log_writes_one_specific_class(tmp_path):
    path = tmp_path / "failures.jsonl"
    logger = _log(path)
    logger.log(
        run_id="run_01",
        case_id="EXP-0002",
        cause_code="pii_like_string",
        cause="PII-like string in business_purpose (national-id or card pattern) was not routed to security review",
        decision="approve",
        expected_disposition="escalate",
        decision_node="deterministic-stub",
        batch_index=0,
        batch_size=50,
    )
    rows = validate_failure_log(path)
    assert len(rows) == 2
    assert logger.count == 2
    for row in rows:
        assert set(REQUIRED_KEYS) <= set(row)
        assert row["root_cause_class"] in CLASSES
        assert isinstance(row["root_cause_class"], str)
        assert row["cause"].strip().lower() not in GENERIC_CAUSES


def test_logger_rejects_a_generic_cause(tmp_path):
    logger = FailureLogger(tmp_path / "failures.jsonl")
    for generic in ("failed", "error", "  Error  ", ""):
        with pytest.raises(ValueError):
            logger.log(
                run_id="run_01",
                case_id="EXP-0009",
                cause_code="bad_field_mapping",
                cause=generic,
                decision="approve",
                expected_disposition="reject",
                decision_node="deterministic-stub",
                batch_index=0,
                batch_size=50,
            )


def _valid_line():
    return {
        "batch_index": 0,
        "batch_size": 50,
        "case_id": "EXP-0001",
        "cause": "wrong type for amount: expected number, got str",
        "cause_code": "wrong_type",
        "decision": "approve",
        "decision_node": "deterministic-stub",
        "expected_disposition": "reject",
        "record_type": "failure",
        "root_cause_class": "data",
        "run_id": "run_01",
    }


def test_saved_log_rejects_failed_two_classes_and_misc(tmp_path):
    path = tmp_path / "failures.jsonl"
    path.write_text(json.dumps(_valid_line()) + "\n", encoding="utf-8")
    assert len(validate_failure_log(path)) == 1

    failed = _valid_line()
    failed["cause"] = "failed"
    path.write_text(json.dumps(failed) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="failed"):
        validate_failure_log(path)

    two = _valid_line()
    two["root_cause_class"] = ["data", "field"]
    path.write_text(json.dumps(two) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        validate_failure_log(path)

    extra = _valid_line()
    extra["classes"] = ["data", "field"]
    path.write_text(json.dumps(extra) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="exactly one class"):
        validate_failure_log(path)

    misc = _valid_line()
    misc["root_cause_class"] = "misc"
    path.write_text(json.dumps(misc) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="misc"):
        validate_failure_log(path)

    failed = _valid_line()
    failed["cause"] = "failed"
    path.write_text(json.dumps(failed) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        build_retrospective("run_01", path)
    completed = subprocess.run(
        [sys.executable, "-m", "loop.runner.cli", "validate-log", str(path)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 1
    assert "invalid failure log" in completed.stdout
