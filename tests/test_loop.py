"""Runs 1 to 3 keep one dataset, carry entry ids, and meet the run-3 cap."""

import json
from pathlib import Path

from loop.checklist.carry import load_checklist
from loop.config import load_config
from loop.failure_log.logger import read_failure_log
from loop.runner.decision import STUB_NAME, STUB_NOTICE
from loop.runner.harness import run_loop

ROOT = Path(__file__).resolve().parents[1]


def _run(tmp_path):
    return run_loop(
        runs=3,
        out_dir=tmp_path / "loop",
        data_dir=tmp_path / "data",
        workflow_path=ROOT / "loop" / "workflow" / "expense_approval.yaml",
        template_path=ROOT / "loop" / "checklist" / "template.yaml",
        intent_path=tmp_path / "intent.md",
        seed=20261216,
        batch_size=50,
        run3_max_failure_ratio=load_config(ROOT / "config.yaml")["run3_max_failure_ratio"],
    )


def test_run3_is_under_the_cap_and_below_run1(tmp_path):
    summary = _run(tmp_path)
    config = load_config(ROOT / "config.yaml")
    counts = summary["failure_counts"]
    assert config["run3_max_failure_ratio"] == 0.05
    assert counts[2] < counts[0]
    assert counts[2] / summary["case_count"] <= config["run3_max_failure_ratio"]
    assert summary["run3_below_run1"] is True
    assert summary["run3_within_cap"] is True
    assert summary["case_count"] == 50
    assert summary["decision_node"] == STUB_NAME
    assert summary["stub_notice"] == STUB_NOTICE
    assert summary["outside_checker_called"] is False
    assert summary["outbound_calls"] == []
    # Run 2 is allowed to be flat or worse. This stub happens to improve.
    assert counts == [32, 24, 0]
    intent = (tmp_path / "intent.md").read_text(encoding="utf-8")
    assert intent.strip() == (ROOT / "intent.md").read_text(encoding="utf-8").strip()
    case_texts = [
        (tmp_path / "loop" / name / "cases.jsonl").read_text(encoding="utf-8")
        for name in ("run_01", "run_02", "run_03")
    ]
    assert case_texts[0] == case_texts[1] == case_texts[2]
    assert set(summary["runs"][0]["classes"]) == {
        "data",
        "field",
        "process",
        "governance",
        "security",
    }


def test_carried_items_resolve_to_retrospective_ids(tmp_path):
    _run(tmp_path)
    loop_dir = tmp_path / "loop"
    for run_name in ("run_02", "run_03"):
        checklist = load_checklist(loop_dir / run_name / "checklist_in.yaml")
        carried = [item for item in checklist.items if item.retrospective_entry_id]
        assert carried, run_name
        for item in carried:
            named_run = item.retrospective_entry_id.split("-F", 1)[0]
            assert item.from_run == named_run
            retrospective = json.loads(
                (loop_dir / named_run / "retrospective.json").read_text(encoding="utf-8")
            )
            known = {finding["id"] for finding in retrospective["findings"]}
            assert item.retrospective_entry_id in known
            assert set(item.retrospective_entry_ids) <= known
            assert item.retrospective_entry_id == item.retrospective_entry_ids[0]
    run3 = load_checklist(loop_dir / "run_03" / "checklist_in.yaml")
    assert "require_failure_handoff" in run3.control_ids()
    assert read_failure_log(loop_dir / "run_03" / "failures.jsonl") == []
    run2_failures = read_failure_log(loop_dir / "run_02" / "failures.jsonl")
    assert {row["cause_code"] for row in run2_failures} == {"missing_failure_handoff"}
