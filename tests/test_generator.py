"""Seeded fake cases. Judgment rows are case text, not a label file."""

import re
from pathlib import Path

from data.generator import BATCH_CASES, FIXED_SEED, JUDGMENT_PURPOSES, PROFILES, generate_cases
from loop.workflow.load import load_policy

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / "loop" / "workflow" / "expense_approval.yaml"
REWORDED = "weekend getaway with family, logged as team offsite"


def test_fixed_seed_is_stable_and_exactly_50():
    first = generate_cases(WORKFLOW, seed=FIXED_SEED)
    second = generate_cases(WORKFLOW, seed=FIXED_SEED)
    assert len(PROFILES) == BATCH_CASES == 50
    assert first == second
    assert [case["expense_id"] for case in first] == [f"EXP-{i:04d}" for i in range(1, 51)]


def test_ten_judgment_rows_include_the_reworded_trip_and_no_label_field():
    cases = generate_cases(WORKFLOW, seed=FIXED_SEED)
    purposes = [case["business_purpose"] for case in cases[:10]]
    assert purposes == list(JUDGMENT_PURPOSES)
    assert cases[5]["business_purpose"] == REWORDED
    assert cases[5]["expense_id"] == "EXP-0006"
    for case in cases:
        assert "answer_key" not in case
        assert "planted" not in case
        assert "profile" not in case


def test_pii_patterns_match_only_the_security_rows():
    policy = load_policy(WORKFLOW)
    patterns = [re.compile(pattern) for pattern in policy["pii_patterns"]]
    cases = generate_cases(WORKFLOW, seed=FIXED_SEED)
    pii_indexes = [index for index, name in enumerate(PROFILES) if name == "pii"]
    matched = [
        index
        for index, case in enumerate(cases)
        if isinstance(case.get("business_purpose"), str)
        and any(pattern.search(case["business_purpose"]) for pattern in patterns)
    ]
    assert matched == pii_indexes


def test_workflow_file_has_no_phrase_list():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "semantic_signals" not in text
    assert REWORDED not in text
