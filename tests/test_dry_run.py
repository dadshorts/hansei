"""The documented dry run is one seeded batch of exactly 50 stub decisions."""

import json
import subprocess
import sys
from pathlib import Path

from data.generator import BATCH_CASES, FIXED_SEED
from loop.failure_log.logger import GENERIC_CAUSES, REQUIRED_KEYS, validate_failure_log
from loop.retrospective.classify import CLASSES
from loop.runner.decision import STUB_NAME, STUB_NOTICE
from loop.runner.harness import run_dry

ROOT = Path(__file__).resolve().parents[1]


def test_dry_run_batch_of_50_logs_specific_causes(tmp_path):
    summary = run_dry(
        out_dir=tmp_path / "dry",
        data_dir=tmp_path / "data",
        workflow_path=ROOT / "loop" / "workflow" / "expense_approval.yaml",
        template_path=ROOT / "loop" / "checklist" / "template.yaml",
        intent_path=tmp_path / "intent.md",
        seed=FIXED_SEED,
        batch_size=BATCH_CASES,
    )
    out_dir = tmp_path / "dry"
    assert summary["case_count"] == 50
    assert summary["batch_size"] == 50
    assert summary["seed"] == FIXED_SEED
    assert summary["manifest"]["batch_count"] == 1
    assert summary["manifest"]["decision_node"] == STUB_NAME
    assert summary["manifest"]["stub_notice"] == STUB_NOTICE
    assert summary["manifest"]["outbound_calls"] == []
    assert summary["manifest"]["outside_checker_called"] is False
    intent = (tmp_path / "intent.md").read_text(encoding="utf-8")
    assert "private trip" in intent
    assert "getaway" in intent

    failures = validate_failure_log(out_dir / "failures.jsonl")
    traces = [
        json.loads(line)
        for line in (out_dir / "decision_trace.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(traces) == 50
    assert failures
    classes = set()
    for row in failures:
        assert set(REQUIRED_KEYS) <= set(row)
        assert row["cause"].strip().lower() not in GENERIC_CAUSES
        assert row["root_cause_class"] in CLASSES
        assert isinstance(row["root_cause_class"], str)
        assert row["decision_node"] == STUB_NAME
        assert row["batch_size"] == 50
        classes.add(row["root_cause_class"])
    assert classes == set(CLASSES)
    for trace in traces:
        assert trace["decision_node"] == STUB_NAME
        assert trace["stub_notice"] == STUB_NOTICE
    retro = json.loads((out_dir / "retrospective.json").read_text(encoding="utf-8"))
    assert retro["findings"][0]["id"] == "dry_run-F001"
    assert not (out_dir / "semantic_scores.json").exists()


def test_dry_run_command_labels_the_stub(tmp_path):
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "loop.runner.cli",
            "dry-run",
            "--out",
            str(tmp_path / "dry"),
            "--data-dir",
            str(tmp_path / "data"),
            "--intent",
            str(tmp_path / "intent.md"),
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
    manifest = json.loads((tmp_path / "dry" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["case_count"] == 50
    assert manifest["seed"] == FIXED_SEED
    assert manifest["decision_node_kind"] == "stub"


def test_last_batch_may_be_short():
    from loop.runner.harness import _chunks

    batches = [batch for _index, batch in _chunks(list(range(5)), 2)]
    assert [len(batch) for batch in batches] == [2, 2, 1]
