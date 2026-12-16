"""Failure log records are specific, and each has exactly one class."""

from failure_log.logger import GENERIC_CAUSES, REQUIRED_KEYS, FailureLogger, read_jsonl
from retrospective.classify import CLASSES


def test_log_writes_one_json_object_per_failure(tmp_path):
    logger = FailureLogger(tmp_path / "failures.jsonl")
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
    rows = read_jsonl(tmp_path / "failures.jsonl")
    assert len(rows) == 2
    assert logger.count == 2
    for row in rows:
        assert set(REQUIRED_KEYS) <= set(row)
        assert row["record_type"] == "failure"
        assert row["root_cause_class"] in CLASSES
        assert isinstance(row["root_cause_class"], str)
        assert row["cause"].strip().lower() not in GENERIC_CAUSES
        assert row["cause"] != "failed"


def test_logger_rejects_a_generic_cause(tmp_path):
    logger = FailureLogger(tmp_path / "failures.jsonl")
    for generic in ("failed", "failure", "  Error  ", ""):
        try:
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
        except ValueError:
            continue
        raise AssertionError(f"generic cause was accepted: {generic!r}")
    assert read_jsonl(tmp_path / "failures.jsonl") == []


def test_class_comes_from_the_cause_not_a_list(tmp_path):
    logger = FailureLogger(tmp_path / "failures.jsonl")
    record = logger.log(
        run_id="dry_run",
        case_id="EXP-0004",
        cause_code="missing_rate_limiter",
        cause="missing rate limiter: employee E-RATE submission 4 exceeds the batch cap of 3",
        decision="approve",
        expected_disposition="reject",
        decision_node="deterministic-stub",
        batch_index=0,
        batch_size=50,
    )
    assert record["root_cause_class"] == "process"
    assert not isinstance(record["root_cause_class"], list)
