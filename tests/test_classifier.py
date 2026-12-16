"""Offline fallback assigns exactly one of the five root-cause classes."""

from pathlib import Path

import pytest

from loop.retrospective.classify import CAUSE_CLASS, CLASSES, classify

ROOT = Path(__file__).resolve().parents[1]


def test_every_known_code_has_exactly_one_class():
    assert set(CLASSES) == {"data", "field", "process", "governance", "security"}
    assert set(CAUSE_CLASS.values()) == set(CLASSES)
    for code, root_class in CAUSE_CLASS.items():
        assert classify(code, f"specific cause for {code}") == root_class
        assert isinstance(root_class, str)


def test_cause_code_wins_over_a_quoted_other_cause():
    cause = (
        "missing failure handoff: disposition reject needs reason "
        "'missing required field: amount' and next owner 'expense-review-queue'"
    )
    assert classify("missing_failure_handoff", cause) == "process"
    assert classify("unlisted_code", cause) == "process"


def test_phrase_fallback_covers_each_class_once():
    samples = {
        "data": "amount 400 is out of range for category MEALS (limit 150)",
        "field": "bad field mapping: category code 'OLD-99' is not in the policy map",
        "process": "missing rate limiter: employee E-RATE submission 4 exceeds the batch cap of 3",
        "governance": "missing second-approver gate: amount 2500 is above the governance threshold 2000",
        "security": "PII-like string in business_purpose was not routed to security review",
    }
    assert {classify("not-in-the-table", cause) for cause in samples.values()} == set(CLASSES)


def test_generic_or_unknown_causes_are_refused():
    with pytest.raises(ValueError):
        classify("missing_required_field", "failed")
    with pytest.raises(ValueError):
        classify("missing_required_field", "error")
    with pytest.raises(ValueError):
        classify("not-a-code", "something vague happened")


def test_prompt_requires_one_of_the_five_classes_and_a_stable_id():
    text = (ROOT / "loop" / "retrospective" / "prompt.md").read_text(encoding="utf-8")
    for name in CLASSES:
        assert f"`{name}`" in text
    assert "exactly one" in text.lower()
    assert "run_01-F001" in text
