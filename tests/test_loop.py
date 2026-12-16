"""Runs 1 to 3 carry the checklist forward and the failure count falls."""

import json
from pathlib import Path

from checklist.carry import load_checklist
from data.generator import FIXED_SEED
from failure_log.logger import read_jsonl
from runner.decision import STUB_NAME, STUB_NOTICE
from runner.harness import run_loop

ROOT = Path(__file__).resolve().parents[1]


def test_three_runs_drop_failures_and_carry_the_checklist(tmp_path):
    out_dir = tmp_path / "loop"
    data_dir = tmp_path / "data"
    summary = run_loop(
        runs=3,
        out_dir=out_dir,
        data_dir=data_dir,
        workflow_path=ROOT / "workflow" / "expense_approval.yaml",
        template_path=ROOT / "checklist" / "template.yaml",
        seed=FIXED_SEED,
        batch_size=50,
    )
    counts = summary["failure_counts"]
    assert counts == [34, 25, 0]
    assert counts[0] > counts[1] > counts[2]
    assert counts[2] == 0
    assert [step["added"] for step in summary["carry_forward"]][1] == [
        "require_failure_handoff"
    ]
    assert summary["carry_forward"][0]["from"] == "run_01"
    assert summary["carry_forward"][0]["to"] == "run_02"
    assert "require_failure_handoff" not in summary["carry_forward"][0]["added"]
    assert "validate_required_fields" in summary["carry_forward"][0]["added"]
    assert "rate_limit_submissions" in summary["carry_forward"][0]["added"]
    assert "second_approver_gate" in summary["carry_forward"][0]["added"]
    assert "escalate_pii" in summary["carry_forward"][0]["added"]
    assert summary["carry_forward"][2]["added"] == []
    assert summary["carry_forward"][2]["to"] == "run_04"
    assert summary["decreased"] is True
    assert summary["decision_node"] == STUB_NAME
    assert summary["stub_notice"] == STUB_NOTICE
    assert summary["outside_checker_called"] is False
    assert summary["case_count"] == 50
    assert summary["batch_size"] == 50

    run_dirs = [out_dir / "run_01", out_dir / "run_02", out_dir / "run_03"]
    case_texts = [(path / "cases.jsonl").read_text(encoding="utf-8") for path in run_dirs]
    assert case_texts[0] == case_texts[1] == case_texts[2]
    for path in run_dirs:
        assert not (path / "semantic_scores.json").exists()
        manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["outside_checker_called"] is False
        assert manifest["decision_node"] == STUB_NAME

    first = summary["runs"][0]
    second = summary["runs"][1]
    third = summary["runs"][2]
    assert set(first["classes"]) == {"data", "field", "process", "governance", "security"}
    assert second["classes"] == ["process"]
    assert third["classes"] == []

    run1_failures = read_jsonl(run_dirs[0] / "failures.jsonl")
    run1_codes = {row["cause_code"] for row in run1_failures}
    run2_in = load_checklist(run_dirs[1] / "checklist_in.yaml")
    run2_codes = {item.cause_code for item in run2_in.items if item.cause_code}
    assert run1_codes <= run2_codes
    assert run2_in.item_ids() == first["checklist_out_ids"]
    assert second["checklist_in_ids"] == first["checklist_out_ids"]

    run2_failures = read_jsonl(run_dirs[1] / "failures.jsonl")
    assert run2_failures
    assert {row["cause_code"] for row in run2_failures} == {"missing_failure_handoff"}
    assert {row["root_cause_class"] for row in run2_failures} == {"process"}

    run3_in = load_checklist(run_dirs[2] / "checklist_in.yaml")
    assert "require_failure_handoff" in run3_in.control_ids()
    assert set(run2_in.item_ids()) <= set(run3_in.item_ids())
    assert read_jsonl(run_dirs[2] / "failures.jsonl") == []
    retrospective = json.loads((run_dirs[2] / "retrospective.json").read_text(encoding="utf-8"))
    assert retrospective["failure_count"] == 0
    assert retrospective["classifier"] == "deterministic-fallback"
    assert "No failures to classify." in retrospective["note"]

    # The checklist written for a following run still holds every earlier item.
    run3_out = load_checklist(run_dirs[2] / "checklist_out.yaml")
    assert set(run3_in.item_ids()) <= set(run3_out.item_ids())
    carried_text = " ".join(item.text for item in run3_out.items)
    for snippet in (
        "required field",
        "policy map",
        "rate limiter",
        "second approver",
        "PII-like",
        "failure handoff",
    ):
        assert snippet in carried_text
