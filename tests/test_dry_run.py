"""The documented dry run is one seeded batch of exactly 50 stub decisions."""

import json
import subprocess
import sys
from pathlib import Path

from data.generator import ANSWER_KEY_NAME, BATCH_CASES, FIXED_SEED
from failure_log.logger import GENERIC_CAUSES, REQUIRED_KEYS, read_jsonl
from retrospective.classify import CLASSES
from runner.decision import STUB_NAME, STUB_NOTICE
from runner.harness import run_dry

ROOT = Path(__file__).resolve().parents[1]


def test_dry_run_batch_of_50_logs_specific_causes(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "dry"
    summary = run_dry(
        out_dir=out_dir,
        data_dir=data_dir,
        workflow_path=ROOT / "workflow" / "expense_approval.yaml",
        template_path=ROOT / "checklist" / "template.yaml",
        seed=FIXED_SEED,
        batch_size=BATCH_CASES,
    )
    assert summary["case_count"] == 50
    assert summary["batch_size"] == 50
    assert summary["seed"] == FIXED_SEED
    assert summary["manifest"]["batch_count"] == 1
    assert summary["manifest"]["decision_node"] == STUB_NAME
    assert summary["manifest"]["stub_notice"] == STUB_NOTICE
    assert summary["manifest"]["outside_checker_called"] is False

    results = read_jsonl(out_dir / "results.jsonl")
    traces = read_jsonl(out_dir / "decision_trace.jsonl")
    failures = read_jsonl(out_dir / "failures.jsonl")
    assert len(results) == 50
    assert len(traces) == 50
    assert len(failures) == summary["failure_count"]
    assert failures
    assert {row["case_id"] for row in failures} == {
        row["case_id"] for row in results if not row["mechanical_pass"]
    }
    classes = set()
    for row in failures:
        assert set(REQUIRED_KEYS) <= set(row)
        assert row["cause"].strip().lower() not in GENERIC_CAUSES
        assert row["cause"] != "failed"
        assert row["root_cause_class"] in CLASSES
        assert isinstance(row["root_cause_class"], str)
        assert row["decision_node"] == STUB_NAME
        assert row["batch_size"] == 50
        classes.add(row["root_cause_class"])
    assert classes == set(CLASSES)

    for trace in traces:
        assert trace["decision_node"] == STUB_NAME
        assert trace["decision_node_kind"] == "stub"
        assert trace["stub_notice"] == STUB_NOTICE
        assert isinstance(trace["steps"], list) and trace["steps"]

    answer_key = json.loads((data_dir / ANSWER_KEY_NAME).read_text(encoding="utf-8"))
    by_id = {row["case_id"]: row for row in results}
    assert answer_key["cases"]
    for planted in answer_key["cases"]:
        outcome = by_id[planted["case_id"]]
        assert outcome["mechanical_pass"] is True
        assert outcome["disposition"] == "approve"
    assert not (out_dir / ANSWER_KEY_NAME).exists()
    assert not (out_dir / "semantic_scores.json").exists()


def test_dry_run_command_labels_the_stub(tmp_path):
    out_dir = tmp_path / "dry"
    data_dir = tmp_path / "data"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "runner.cli",
            "dry-run",
            "--out",
            str(out_dir),
            "--data-dir",
            str(data_dir),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert STUB_NOTICE in completed.stdout
    assert "50 cases" in completed.stdout
    assert STUB_NAME in completed.stdout
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["case_count"] == 50
    assert manifest["seed"] == FIXED_SEED
    assert manifest["batch_size"] == 50
    assert manifest["decision_node_kind"] == "stub"
