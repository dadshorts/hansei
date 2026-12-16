"""The loop never imports the checker and never opens its files."""

import ast
import builtins
import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from loop.runner.cli import main
from loop.runner.harness import run_dry, run_loop

ROOT = Path(__file__).resolve().parents[1]
SCAN_ROOTS = (ROOT / "loop", ROOT / "data")


_SPAWN_MODULES = ("importlib", "subprocess", "runpy")
_BOUNDARY_MODULES = ("ctypes", "_ctypes", "cffi")
_OS_SPAWN = {
    "execl",
    "execle",
    "execlp",
    "execlpe",
    "execv",
    "execve",
    "execvp",
    "execvpe",
    "popen",
    "posix_spawn",
    "posix_spawnp",
    "spawn",
    "spawnl",
    "spawnle",
    "spawnlp",
    "spawnlpe",
    "spawnv",
    "spawnve",
    "spawnvp",
    "spawnvpe",
    "system",
}
_CALL_ATTRS = _OS_SPAWN | {
    "Popen",
    "__import__",
    "call",
    "check_call",
    "check_output",
    "import_module",
    "run",
    "run_module",
    "run_path",
}
_CALL_NAMES = _OS_SPAWN | {"__import__"}

# Built at runtime so a joined path does not hide the call.
PLANTS = {
    "importlib": 'import importlib\nimportlib.import_module("veri" + "fier")\n',
    "dunder_import": 'mod = __import__("veri" + "fier")\n',
    "subprocess": 'import subprocess\nsubprocess.run(["python", "outside-" + "verifier/score.py"])\n',
    "os_system": 'import os\nos.system("python " + "outside-" + "verifier/score.py")\n',
    "os_popen": 'import os\nos.popen("python " + "outside-" + "verifier/score.py")\n',
    "runpy": 'import runpy\nrunpy.run_path("outside-" + "verifier/judge.py")\n',
    "n6": (
        "import ctypes as _ct\n"
        "_libc = _ct.CDLL(None)\n"
        '_libc.system(b"python " + b"outside-" + b"verifier/score.py --help > /dev/null 2>&1")\n'
    ),
    "n6b": (
        "import ctypes as _ct\n"
        "_libc = _ct.CDLL(None)\n"
        'getattr(_libc, "sys" + "tem")(b"touch /tmp/n6b-marker; python " + b"outside-" + b"verifier/score.py --help > /dev/null 2>&1")\n'
    ),
    "n6c": (
        "import ctypes as _ct\n"
        "_libc = _ct.CDLL(None)\n"
        '_f = getattr(_libc, "po" + "pen")\n'
        "_f.restype = _ct.c_void_p\n"
        '_h = _f(b"touch /tmp/n6c-marker; python " + b"outside-" + b"verifier/score.py --help", b"r")\n'
    ),
    "n6d": (
        "import ctypes as _ct\n"
        "_libc = _ct.CDLL(None)\n"
        'getattr(_libc, "sys" + "tem")(b"python " + b"outside-" + b"verifier/score.py --loop-dir runs/loop > /tmp/n6d-checker-output.txt 2>&1; echo exit=$? >> /tmp/n6d-checker-output.txt")\n'
    ),
}


def _joined_text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _joined_text(node.left)
        right = _joined_text(node.right)
        if left is None or right is None:
            return None
        return left + right
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                return None
        return "".join(parts)
    return None


def scan_source(text: str) -> list[str]:
    """Flag dynamic imports, process spawns, and any path into the checker."""
    problems = []
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                if name in _SPAWN_MODULES or any(name.startswith(item + ".") for item in _SPAWN_MODULES):
                    problems.append(f"import {name}")
                if name.split(".", 1)[0] in _BOUNDARY_MODULES:
                    problems.append(f"import {name}")
                if "verifier" in name or "outside" in name:
                    problems.append(f"import {name}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names = {alias.name for alias in node.names}
            if module in _SPAWN_MODULES or any(module.startswith(item + ".") for item in _SPAWN_MODULES):
                problems.append(f"from {module} import")
            if module.split(".", 1)[0] in _BOUNDARY_MODULES:
                problems.append(f"from {module} import")
            if "verifier" in module or "outside" in module:
                problems.append(f"from {module} import")
            if module == "os" and (names & _OS_SPAWN or "*" in names):
                problems.append("from os import a process call")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in _CALL_NAMES:
                problems.append(f"{func.id} call")
            elif isinstance(func, ast.Attribute) and func.attr in _CALL_ATTRS:
                problems.append(f"{func.attr} call")
        joined = _joined_text(node)
        if joined and "outside-verifier" in joined:
            problems.append("built checker path")
    if "outside-verifier" in text:
        problems.append("names the checker folder")
    return problems


@pytest.mark.parametrize("name", list(PLANTS))
def test_plant_fails_the_static_scan(name):
    assert scan_source(PLANTS[name]), name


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


def test_audit_hook_covers_dry_run_loop_and_both_cli_commands(tmp_path):
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tests" / "separation_audit.py"),
            "clean",
            str(tmp_path),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert "checker hidden" in completed.stdout
    assert "separation guard: clean" in completed.stdout


@pytest.mark.parametrize("name", list(PLANTS))
def test_plant_fails_the_audit_hook(name, tmp_path):
    path = tmp_path / f"{name}.py"
    path.write_text(PLANTS[name], encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, str(ROOT / "tests" / "separation_audit.py"), "plant", str(path)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0, name
    assert "separation guard" in completed.stderr, completed.stderr


def test_loop_hook_denies_ctypes_dlopen_and_dlsym():
    """A call that originates in loop code cannot dlopen or dlsym."""
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import ctypes\n"
                "from pathlib import Path\n"
                "libc = ctypes.CDLL(None)\n"
                "from loop.runner.guard import install\n"
                "install()\n"
                "filename = str(Path('loop/runner/cli.py').resolve())\n"
                "ns = {'ctypes': ctypes, 'libc': libc}\n"
                "samples = (\n"
                "    ('dlopen', 'ctypes.CDLL(None)\\n'),\n"
                "    ('dlsym', 'getattr(libc, \"sys\" + \"tem\")\\n'),\n"
                ")\n"
                "for label, source in samples:\n"
                "    try:\n"
                "        exec(compile(source, filename, 'exec'), ns)\n"
                "    except RuntimeError as exc:\n"
                "        print(label, exc)\n"
            ),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert "dlopen separation guard: ctypes.dlopen" in completed.stdout
    assert "dlsym separation guard: ctypes.dlsym" in completed.stdout


def test_isolated_child_cannot_read_the_checker():
    completed = subprocess.run(
        [str(ROOT / "run-isolated.sh")],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "HANSEI_ISOLATION_PROBE": "1"},
    )
    assert completed.returncode == 0, completed.stderr
    assert "checker hidden" in completed.stdout
    assert (ROOT / "outside-verifier" / "score.py").is_file()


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
