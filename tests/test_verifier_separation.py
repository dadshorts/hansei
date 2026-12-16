"""The loop never imports the checker and never opens its files."""

import ast
import builtins
import hashlib
import os
import subprocess
import sys
from pathlib import Path

from loop.runner.cli import main
from loop.runner.harness import run_dry, run_loop

ROOT = Path(__file__).resolve().parents[1]
SCAN_ROOTS = (ROOT / "loop", ROOT / "data")


def scan_source(text: str) -> list[str]:
    """Flag dynamic imports and any call into the checker folder."""
    problems = []
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                if name == "importlib" or name.startswith("importlib."):
                    problems.append(f"import {name}")
                if name == "subprocess" or name.startswith("subprocess."):
                    problems.append(f"import {name}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module == "importlib" or module.startswith("importlib."):
                problems.append(f"from {module} import")
            if module == "subprocess" or module.startswith("subprocess."):
                problems.append(f"from {module} import")
            if "verifier" in module or "outside" in module:
                problems.append(f"from {module} import")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "__import__":
                problems.append("__import__ call")
            elif isinstance(func, ast.Attribute) and func.attr in {"import_module", "__import__"}:
                problems.append(f"{func.attr} call")
    if "outside-verifier" in text:
        problems.append("names the checker folder")
    return problems


def test_importlib_plant_fails_the_scan():
    plant = 'import importlib\nimportlib.import_module("veri" + "fier")\n'
    assert scan_source(plant)
    subprocess_plant = 'import subprocess\nsubprocess.run(["python", "outside-verifier/score.py"])\n'
    assert scan_source(subprocess_plant)
    assert scan_source('mod = __import__("verifier")\n')


def test_loop_sources_have_no_dynamic_import_and_no_checker_path():
    problems = []
    for root in SCAN_ROOTS:
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for problem in scan_source(text):
                problems.append(f"{path.relative_to(ROOT)}: {problem}")
            for banned in ("answer_key", "semantic_signals", "outside-verifier"):
                if banned in text:
                    problems.append(f"{path.relative_to(ROOT)} contains {banned}")
    assert problems == []


def test_importing_the_loop_does_not_load_the_checker():
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys\n"
                "import data.generator\n"
                "import loop.runner.cli\n"
                "import loop.runner.harness\n"
                "import loop.retrospective.agent\n"
                "bad = []\n"
                "for name, mod in sys.modules.items():\n"
                "    path = getattr(mod, '__file__', '') or ''\n"
                "    if 'outside-verifier' in path:\n"
                "        bad.append(name)\n"
                "print('\\n'.join(bad))\n"
            ),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == ""


def _snapshot(folder: Path) -> dict[str, str]:
    hashes = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            hashes[str(path.relative_to(folder))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def test_loop_opens_neither_the_answer_key_nor_the_checker_folder(tmp_path, monkeypatch):
    opened = []
    real_open = builtins.open

    def spy_open(file, *args, **kwargs):
        opened.append(os.fspath(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy_open)
    before = _snapshot(ROOT / "outside-verifier")
    common = dict(
        data_dir=tmp_path / "data",
        workflow_path=ROOT / "loop" / "workflow" / "expense_approval.yaml",
        template_path=ROOT / "loop" / "checklist" / "template.yaml",
        intent_path=tmp_path / "intent.md",
    )
    run_dry(out_dir=tmp_path / "dry", **common)
    run_loop(out_dir=tmp_path / "loop", runs=3, **common)
    assert main(
        [
            "dry-run",
            "--out",
            str(tmp_path / "cli-dry"),
            "--data-dir",
            str(tmp_path / "cli-data"),
            "--intent",
            str(tmp_path / "cli-intent.md"),
        ]
    ) == 0
    assert main(
        [
            "loop",
            "--out",
            str(tmp_path / "cli-loop"),
            "--data-dir",
            str(tmp_path / "cli-data-2"),
            "--intent",
            str(tmp_path / "cli-intent-2.md"),
        ]
    ) == 0
    assert _snapshot(ROOT / "outside-verifier") == before
    assert (ROOT / "outside-verifier" / "answer_key.json").is_file()
    for raw in opened:
        path = raw.replace("\\", "/")
        assert "outside-verifier" not in path, path
        assert not path.endswith("answer_key.json"), path
        assert "semantic_signals" not in path, path


def test_folder_layout_matches_the_spec():
    for relative in (
        "loop/workflow",
        "loop/runner",
        "loop/failure_log",
        "loop/retrospective",
        "loop/checklist",
        "data",
        "runs",
        "outside-verifier",
    ):
        assert (ROOT / relative).is_dir(), relative
    assert (ROOT / "intent.md").is_file()
    assert (ROOT / "config.yaml").is_file()
    assert not (ROOT / "verifier").exists()
    assert not (ROOT / "runner").exists()
