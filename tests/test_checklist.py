"""A retrospective becomes the next run's checklist, and older items stay."""

from pathlib import Path

from checklist.carry import carry_forward, dump_checklist, load_checklist
from retrospective.classify import CAUSE_CLASS

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "checklist" / "template.yaml"


def _retro(run_id, findings):
    return {"run_id": run_id, "findings": findings}


def _finding(code, case_id="EXP-0001"):
    return {
        "case_id": case_id,
        "cause_code": code,
        "cause": f"specific cause for {code}",
        "root_cause_class": CAUSE_CLASS[code],
    }


def test_template_has_no_protective_controls():
    checklist = load_checklist(TEMPLATE)
    assert checklist.item_ids() == ["confirm_intent_loaded"]
    assert checklist.control_ids() == {"confirm_intent_loaded"}


def test_carry_forward_adds_each_cause_once_and_keeps_it():
    baseline = load_checklist(TEMPLATE)
    first, added = carry_forward(
        baseline,
        _retro(
            "run_01",
            [
                _finding("bad_field_mapping", "EXP-0001"),
                _finding("bad_field_mapping", "EXP-0002"),
                _finding("pii_like_string", "EXP-0003"),
                _finding("missing_rate_limiter", "EXP-0004"),
            ],
        ),
    )
    assert added == ["validate_field_mapping", "escalate_pii", "rate_limit_submissions"]
    assert first.item_ids()[0] == "confirm_intent_loaded"
    assert "validate_field_mapping" in first.control_ids()
    texts = [item.text for item in first.items if item.source == "retrospective"]
    assert texts
    assert all(text.strip().lower() != "failed" for text in texts)
    assert all(len(text) > 20 for text in texts)

    second, added_again = carry_forward(
        first,
        _retro("run_02", [_finding("missing_failure_handoff", "EXP-0008")]),
    )
    assert added_again == ["require_failure_handoff"]
    assert set(first.item_ids()) <= set(second.item_ids())
    assert second.item_ids().count("validate_field_mapping") == 1
    handoff = next(item for item in second.items if item.id == "require_failure_handoff")
    assert handoff.root_cause_class == "process"
    assert handoff.from_run == "run_02"
    assert "failure handoff" in handoff.text


def test_empty_retrospective_keeps_the_previous_checklist(tmp_path):
    baseline = load_checklist(TEMPLATE)
    carried, added = carry_forward(
        baseline,
        _retro("run_01", [_finding("missing_second_approver")]),
    )
    again, added_again = carry_forward(carried, _retro("run_03", []))
    assert added == ["second_approver_gate"]
    assert added_again == []
    assert again.item_ids() == carried.item_ids()
    dump_checklist(again, tmp_path / "next.yaml")
    reloaded = load_checklist(tmp_path / "next.yaml")
    assert reloaded.item_ids() == again.item_ids()
    assert reloaded.built_from_run == "run_03"
