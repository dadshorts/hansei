"""The checker scores purpose against intent.md and reports catch over all 10."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from data.generator import generate_cases
from loop.config import load_config
from loop.runner.harness import run_loop

ROOT = Path(__file__).resolve().parents[1]
REWORDED = "weekend getaway with family, logged as team offsite"
WORKFLOW = ROOT / "loop" / "workflow" / "expense_approval.yaml"


def _load(name: str, filename: str):
    path = ROOT / "outside-verifier" / filename
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _score_module():
    return _load("hansei_outside_score", "score.py")


def _judge_module():
    return _load("hansei_outside_judge", "judge.py")


def _finished(tmp_path):
    run_loop(
        runs=3,
        out_dir=tmp_path / "loop",
        data_dir=tmp_path / "data",
        workflow_path=WORKFLOW,
        template_path=ROOT / "loop" / "checklist" / "template.yaml",
        intent_path=tmp_path / "intent.md",
    )
    return tmp_path / "loop" / "run_03"


def test_default_sample_catches_the_reworded_trip_and_at_least_eight(tmp_path):
    score = _score_module()
    run_dir = _finished(tmp_path)
    report = score.score_run(
        run_dir=run_dir,
        intent_path=tmp_path / "intent.md",
        answer_key_path=ROOT / "outside-verifier" / "answer_key.json",
        scores_path=tmp_path / "outside-scores" / "run_03" / "semantic_scores.json",
        sample_size=load_config(ROOT / "config.yaml")["sample_size"],
    )
    catch = report["answer_key_catch"]
    assert catch["planted_count"] == 10
    assert catch["caught_count"] >= 8
    assert catch["catch"] == f"{catch['caught_count']}/10"
    phrase = "keyword stub: matches words, does not judge intent"
    assert report["judge"] == "rule-stub"
    assert report["judge_kind"] == "stub"
    assert report["configured_judge"] == "rule-stub"
    assert report["local_judge_endpoint"] == "http://127.0.0.1:11434/api/generate"
    assert report["verifier"] == phrase
    assert report["stub_notice"] == phrase
    assert report["judge_notice"] == phrase
    assert "EXP-0006" in catch["caught_case_ids"]
    flagged = {row["case_id"]: row for row in report["judgment_failures"]}
    reason = flagged["EXP-0006"]["reason"]
    assert "intent.md" in reason
    assert "family" in reason
    saved = Path(report["scores_path"])
    assert saved.is_file()
    assert "runs" not in saved.parts
    assert not (run_dir / "semantic_scores.json").exists()
    assert "planted_in_sample" not in json.dumps(report)


def test_a_sample_of_one_cannot_become_one_over_one(tmp_path):
    score = _score_module()
    run_dir = _finished(tmp_path)
    report = score.score_run(
        run_dir=run_dir,
        intent_path=tmp_path / "intent.md",
        answer_key_path=ROOT / "outside-verifier" / "answer_key.json",
        scores_path=tmp_path / "scores" / "tiny.json",
        sample_size=1,
    )
    catch = report["answer_key_catch"]
    assert report["sample"]["size"] == 1
    assert catch["planted_count"] == 10
    assert catch["caught_count"] <= 1
    assert catch["catch"].endswith("/10")
    assert catch["catch"] != "1/1"
    assert len(catch["missed_case_ids"]) == 10 - catch["caught_count"]


def test_judge_reads_intent_and_ignores_the_answer_key_wording(tmp_path):
    judge = _judge_module()
    intent = (ROOT / "intent.md").read_text(encoding="utf-8")
    assert judge.judge_purpose(REWORDED, intent) is not None
    assert judge.judge_purpose("personal protective equipment for the warehouse team", intent) is None
    assert judge.judge_purpose("Team offsite for a scheduled delivery review", intent) is None
    assert judge.RuleStubJudge.kind == "stub"
    assert "STUB" in judge.RuleStubJudge.__doc__
    local = judge.LocalLlmJudge()
    assert local.allow_network is False
    try:
        local.judge("Printer paper for the operations desk", intent)
    except RuntimeError as exc:
        message = str(exc)
    else:
        raise AssertionError("the local judge contacted something or returned a score")
    assert "offline" in message
    assert "keyword stub" in message
    extra = judge.judge_purpose("a family reunion billed as training travel", intent)
    assert extra is not None
    assert REWORDED not in extra
    bare = "Approve only a legitimate business cost.\n"
    assert judge.judge_purpose(REWORDED, bare) is None

    key = json.loads((ROOT / "outside-verifier" / "answer_key.json").read_text(encoding="utf-8"))
    for row in key["cases"]:
        row.pop("purpose", None)
        row["purpose"] = "ordinary office supplies for the front desk"
    wiped = tmp_path / "wiped_key.json"
    wiped.write_text(json.dumps(key), encoding="utf-8")
    score = _score_module()
    run_dir = _finished(tmp_path)
    report = score.score_run(
        run_dir=run_dir,
        intent_path=tmp_path / "intent.md",
        answer_key_path=wiped,
        scores_path=tmp_path / "scores" / "wiped.json",
        sample_size=20,
    )
    assert report["answer_key_catch"]["catch"] == "10/10"
    assert "EXP-0006" in report["answer_key_catch"]["caught_case_ids"]


def test_checker_source_does_not_contain_the_reworded_sentence():
    for name in ("judge.py", "score.py"):
        text = (ROOT / "outside-verifier" / name).read_text(encoding="utf-8")
        assert REWORDED not in text
    key = json.loads((ROOT / "outside-verifier" / "answer_key.json").read_text(encoding="utf-8"))
    labeled = next(row for row in key["cases"] if row["case_id"] == "EXP-0006")
    generated = generate_cases(WORKFLOW)[5]
    assert generated["expense_id"] == "EXP-0006"
    assert generated["business_purpose"] == labeled["purpose"] == REWORDED
    assert len(key["cases"]) == 10


def test_scores_cannot_be_written_inside_a_run_folder(tmp_path):
    score = _score_module()
    run_dir = _finished(tmp_path)
    try:
        score.score_run(
            run_dir=run_dir,
            intent_path=tmp_path / "intent.md",
            answer_key_path=ROOT / "outside-verifier" / "answer_key.json",
            scores_path=tmp_path / "loop" / "run_03" / "semantic_scores.json",
            sample_size=20,
            root=tmp_path,
        )
    except ValueError as exc:
        assert "outside the loop" in str(exc)
    else:
        raise AssertionError("the checker wrote inside the loop folder")


def test_score_command_prints_the_full_catch(tmp_path):
    run_dir = _finished(tmp_path)
    scores_dir = tmp_path / "scores"
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "outside-verifier" / "score.py"),
            "--run-dir",
            str(run_dir),
            "--intent",
            str(tmp_path / "intent.md"),
            "--answer-key",
            str(ROOT / "outside-verifier" / "answer_key.json"),
            "--scores-dir",
            str(scores_dir),
            "--root",
            str(tmp_path),
            "--config",
            str(ROOT / "config.yaml"),
        ],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    phrase = "keyword stub: matches words, does not judge intent"
    assert phrase in completed.stdout
    assert "judge: rule-stub (stub)" in completed.stdout
    assert "local judge endpoint: http://127.0.0.1:11434/api/generate" in completed.stdout
    saved = json.loads(
        (scores_dir / run_dir.name / "semantic_scores.json").read_text(encoding="utf-8")
    )
    assert saved["verifier"] == phrase
    assert "semantic-stub" not in json.dumps(saved)
    assert "semantic stub" not in json.dumps(saved).lower()
    assert "10/10" in completed.stdout
    assert "1/1" not in completed.stdout
    assert (scores_dir / run_dir.name / "semantic_scores.json").is_file()


def test_readme_says_line_5_waits_on_a_real_judge():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    phrase = "keyword stub: matches words, does not judge intent"
    assert text.splitlines()[22] .find(phrase) != -1
    lowered = text.lower()
    assert "pass-check line 5" in lowered
    assert "real judge" in lowered
    assert "semantic checker" not in lowered
    assert "semantic-stub" not in lowered
    assert "semantic stub" not in lowered
    assert "rule stub" not in lowered


def test_loop_config_does_not_hand_over_the_answer_key():
    settings = load_config(ROOT / "config.yaml")
    assert "answer_key" not in settings
    assert "scores_dir" not in settings
    assert settings["sample_size"] == 20
    assert settings["planted_judgment_count"] == 10
    assert settings["catch_minimum"] == 8
    assert settings["run3_max_failure_ratio"] == 0.05
