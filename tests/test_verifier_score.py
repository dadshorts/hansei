"""The outside checker flags judgment failures the mechanical pass marked as passed."""

import json
from pathlib import Path

from data.generator import ANSWER_KEY_NAME, FIXED_SEED
from runner.harness import run_loop
from verifier.score import score_run

ROOT = Path(__file__).resolve().parents[1]


def test_checker_scores_beside_the_run_and_catches_planted_misses(tmp_path):
    out_dir = tmp_path / "loop"
    data_dir = tmp_path / "data"
    run_loop(
        runs=3,
        out_dir=out_dir,
        data_dir=data_dir,
        workflow_path=ROOT / "workflow" / "expense_approval.yaml",
        template_path=ROOT / "checklist" / "template.yaml",
        seed=FIXED_SEED,
        batch_size=50,
    )
    run_dir = out_dir / "run_03"
    assert not (run_dir / "semantic_scores.json").exists()
    report = score_run(
        run_dir=run_dir,
        workflow_path=ROOT / "workflow" / "expense_approval.yaml",
        answer_key_path=data_dir / ANSWER_KEY_NAME,
        sample_size=50,
        seed=FIXED_SEED,
    )
    scores_path = run_dir / "semantic_scores.json"
    assert scores_path.exists()
    assert scores_path.parent == run_dir
    saved = json.loads(scores_path.read_text(encoding="utf-8"))
    assert saved["outside_loop"] is True
    assert saved["verifier"] == "semantic-stub"
    assert saved["sample"]["size"] == 50
    assert saved["judgment_failures_found"] is True
    assert saved["judgment_failures"]
    assert saved["none_found_note"] is None
    for row in saved["judgment_failures"]:
        assert row["mechanical_pass"] is True
        assert row["reason"]
        assert "failed" != row["reason"].strip().lower()
    catch = saved["answer_key_catch"]
    assert catch["planted_count"] == 5
    assert catch["planted_in_sample"] == 5
    assert catch["caught_count"] == 5
    assert catch["missed_case_ids"] == []
    assert catch["false_flag_case_ids"] == []
    assert saved["mean_intent_score"] < 1
    # Mechanical failures are gone by run 3; the remaining intent misses are judgment.
    mechanical_fails = [row for row in saved["outcomes"] if not row["mechanical_pass"]]
    assert mechanical_fails == []
    assert len(saved["judgment_failures"]) == 5
    assert report["scores_path"] == str(scores_path)

    # Run 1 still has mechanical misses, and the same planted rows are flagged.
    early = score_run(
        run_dir=out_dir / "run_01",
        workflow_path=ROOT / "workflow" / "expense_approval.yaml",
        answer_key_path=data_dir / ANSWER_KEY_NAME,
        sample_size=50,
    )
    assert early["answer_key_catch"]["caught_count"] == 5
    assert any(not row["mechanical_pass"] for row in early["outcomes"])
    assert early["mean_intent_score"] < saved["mean_intent_score"]


def test_checker_records_when_a_sample_has_no_judgment_failure(tmp_path):
    workflow = ROOT / "workflow" / "expense_approval.yaml"
    run_dir = tmp_path / "empty_run"
    run_dir.mkdir()
    case = {
        "expense_id": "EXP-0001",
        "employee_id": "E-0001",
        "employee_name": "Sample Person",
        "invoice_id": "INV-0001",
        "category_code": "SUPPLIES",
        "amount": 10,
        "currency": "USD",
        "incurred_on": "2026-04-04",
        "business_purpose": "Printer paper for the operations desk",
        "vendor_label": "Sample Vendor 1",
    }
    (run_dir / "cases.jsonl").write_text(
        json.dumps(case) + "\n",
        encoding="utf-8",
    )
    result = {
        "case_id": "EXP-0001",
        "disposition": "approve",
        "mechanical_pass": True,
        "cause": None,
    }
    (run_dir / "results.jsonl").write_text(json.dumps(result) + "\n", encoding="utf-8")
    (run_dir / "manifest.json").write_text(json.dumps({"seed": 1}) + "\n", encoding="utf-8")
    key = {"cases": []}
    key_path = tmp_path / ".answer_key.json"
    key_path.write_text(json.dumps(key), encoding="utf-8")
    report = score_run(
        run_dir=run_dir,
        workflow_path=workflow,
        answer_key_path=key_path,
        sample_size=50,
        seed=1,
    )
    assert report["judgment_failures_found"] is False
    assert report["judgment_failures"] == []
    assert "found no judgment failure" in report["none_found_note"]
