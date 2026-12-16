"""A retrospective becomes the next checklist, and each item keeps an entry id."""

from pathlib import Path

from loop.checklist.carry import carry_forward, dump_checklist, load_checklist
from loop.retrospective.classify import CAUSE_CLASS

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "loop" / "checklist" / "template.yaml"


def _retro(run_id, findings):
    return {"run_id": run_id, "findings": findings}


def _finding(code, case_id, entry_id):
    return {
        "id": entry_id,
        "case_id": case_id,
        "cause_code": code,
        "cause": f"specific cause for {code}",
        "root_cause_class": CAUSE_CLASS[code],
    }


def test_template_has_no_protective_controls():
    checklist = load_checklist(TEMPLATE)
    assert checklist.item_ids() == ["confirm_intent_loaded"]
    assert checklist.items[0].retrospective_entry_id is None


def test_carry_forward_keeps_the_retrospective_entry_id():
    baseline = load_checklist(TEMPLATE)
    first, added = carry_forward(
        baseline,
        _retro(
            "run_01",
            [
                _finding("bad_field_mapping", "EXP-0001", "run_01-F001"),
                _finding("bad_field_mapping", "EXP-0002", "run_01-F002"),
                _finding("pii_like_string", "EXP-0003", "run_01-F003"),
            ],
        ),
    )
    assert added == ["validate_field_mapping", "escalate_pii"]
    mapping = next(item for item in first.items if item.id == "validate_field_mapping")
    assert mapping.retrospective_entry_id == "run_01-F001"
    assert mapping.retrospective_entry_ids == ["run_01-F001", "run_01-F002"]
    assert mapping.from_run == "run_01"
    assert "policy map" in mapping.text

    second, added_again = carry_forward(
        first,
        _retro("run_02", [_finding("missing_failure_handoff", "EXP-0008", "run_02-F001")]),
    )
    assert added_again == ["require_failure_handoff"]
    assert [item.retrospective_entry_id for item in second.items if item.id == "validate_field_mapping"] == [
        "run_01-F001"
    ]
    handoff = next(item for item in second.items if item.id == "require_failure_handoff")
    assert handoff.retrospective_entry_id == "run_02-F001"
    assert handoff.from_run == "run_02"


def test_empty_retrospective_keeps_previous_ids(tmp_path):
    baseline = load_checklist(TEMPLATE)
    carried, _added = carry_forward(
        baseline,
        _retro("run_01", [_finding("missing_second_approver", "EXP-0004", "run_01-F004")]),
    )
    again, added_again = carry_forward(carried, _retro("run_03", []))
    assert added_again == []
    assert again.items[-1].retrospective_entry_id == "run_01-F004"
    dump_checklist(again, tmp_path / "next.yaml")
    reloaded = load_checklist(tmp_path / "next.yaml")
    assert reloaded.items[-1].retrospective_entry_id == "run_01-F004"
    assert reloaded.items[-1].retrospective_entry_ids == ["run_01-F004"]
