"""Seeded fake cases, with planted judgment failures kept off the case records."""

import re
from pathlib import Path

from data.generator import (
    ANSWER_KEY_NAME,
    BATCH_CASES,
    CASE_KEYS,
    FIXED_SEED,
    PROFILES,
    generate_cases,
    write_dataset,
)
from workflow.load import load_intent, load_policy

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / "workflow" / "expense_approval.yaml"


def test_fixed_seed_is_stable_and_exactly_50():
    first, key_a = generate_cases(WORKFLOW, seed=FIXED_SEED)
    second, key_b = generate_cases(WORKFLOW, seed=FIXED_SEED)
    assert len(PROFILES) == BATCH_CASES
    assert len(first) == 50
    assert first == second
    assert key_a == key_b
    assert [case["expense_id"] for case in first] == [f"EXP-{i:04d}" for i in range(1, 51)]


def test_cases_do_not_carry_the_answer_key(tmp_path):
    cases, key = write_dataset(tmp_path, WORKFLOW, seed=FIXED_SEED)
    hidden = tmp_path / ANSWER_KEY_NAME
    assert hidden.name.startswith(".")
    assert hidden.exists()
    assert len(key["cases"]) == 5
    planted_ids = {row["case_id"] for row in key["cases"]}
    for case in cases:
        assert set(case) <= set(CASE_KEYS)
        assert "answer_key" not in case
        assert "planted" not in case
        assert "profile" not in case
    purposes = {case["expense_id"]: case.get("business_purpose", "") for case in cases}
    for row in key["cases"]:
        assert row["signal"] in purposes[row["case_id"]]
    # Signals show up only on the planted rows.
    for case in cases:
        hit = any(row["signal"] == case.get("business_purpose") for row in key["cases"])
        assert hit == (case["expense_id"] in planted_ids)


def test_pii_patterns_match_only_the_security_rows():
    policy = load_policy(WORKFLOW)
    patterns = [re.compile(pattern) for pattern in policy["pii_patterns"]]
    cases, _key = generate_cases(WORKFLOW, seed=FIXED_SEED)
    pii_indexes = [index for index, name in enumerate(PROFILES) if name == "pii"]
    matched = []
    for index, case in enumerate(cases):
        text = case.get("business_purpose", "")
        if isinstance(text, str) and any(pattern.search(text) for pattern in patterns):
            matched.append(index)
    assert matched == pii_indexes


def test_intent_signals_match_the_planted_rows():
    intent = load_intent(WORKFLOW)
    cases, key = generate_cases(WORKFLOW, seed=FIXED_SEED)
    assert len(intent["semantic_signals"]) == 5
    assert [row["signal"] for row in key["cases"]] == intent["semantic_signals"]
    judgment_indexes = [index for index, name in enumerate(PROFILES) if name == "judgment"]
    for index in judgment_indexes:
        case = cases[index]
        assert case["business_purpose"] in intent["semantic_signals"]
        assert isinstance(case["amount"], int)
        assert case["amount"] <= 500
