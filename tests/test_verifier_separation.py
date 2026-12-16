"""The loop must not import the outside checker or write into its folder."""

import ast
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOOP_DIRS = ("workflow", "data", "runner", "failure_log", "retrospective", "checklist")
CHECKER_PACKAGE = "veri" + "fier"


def _loop_python_files():
    for folder in LOOP_DIRS:
        yield from (ROOT / folder).rglob("*.py")


def _imports_checker(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == CHECKER_PACKAGE or alias.name.startswith(CHECKER_PACKAGE + "."):
                    return True
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module == CHECKER_PACKAGE or module.startswith(CHECKER_PACKAGE + "."):
                return True
    return False


def test_loop_sources_do_not_import_or_name_the_checker():
    offenders = []
    for path in _loop_python_files():
        text = path.read_text(encoding="utf-8")
        if CHECKER_PACKAGE in text.lower():
            offenders.append(str(path.relative_to(ROOT)))
            continue
        tree = ast.parse(text)
        if _imports_checker(tree):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_importing_the_loop_does_not_load_the_checker():
    script = """
import sys
import runner.cli
import runner.harness
import runner.decision
import runner.rules
import runner.preflight
import data.generator
import failure_log.logger
import retrospective.agent
import retrospective.classify
import checklist.carry
import workflow.load
banned = "veri" + "fier"
bad = [name for name in sys.modules if name == banned or name.startswith(banned + ".")]
sys.exit(1 if bad else 0)
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def _snapshot(folder: Path) -> dict[str, str]:
    found = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            found[str(path.relative_to(folder))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def test_loop_command_does_not_write_into_the_checker_folder(tmp_path):
    before = _snapshot(ROOT / CHECKER_PACKAGE)
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "runner.cli",
            "loop",
            "--out",
            str(tmp_path / "loop"),
            "--data-dir",
            str(tmp_path / "data"),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    after = _snapshot(ROOT / CHECKER_PACKAGE)
    assert after == before
    assert not list((tmp_path / "loop").rglob("semantic_scores.json"))


def test_runner_does_not_read_the_hidden_key_or_intent_signals():
    for path in (ROOT / "runner").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "answer_key" not in text
        assert "semantic_signals" not in text
