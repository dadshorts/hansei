"""Run the loop under a sys.addaudit hook.

This process is the guard. It fails if the loop opens or executes anything
under outside-verifier/, or if a process-spawning event fires at all.
open, exec, and compile are watched for the checker path. os.system,
os.posix_spawn, subprocess.Popen, and runpy events fail on their own.
os.popen shows up as subprocess.Popen. runpy.run_path shows up as open,
exec, or compile of the checker file, because that module has no audit event.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from loop.runner.guard import blocked_ctypes

CHECKER = "outside-verifier"
SPAWN_EVENTS = {
    "os.system",
    "os.posix_spawn",
    "os.posix_spawnp",
    "subprocess.Popen",
    "pty.spawn",
}
IMPORT_MARKERS = ("outside-verifier", "outside_verifier", "verifier")
FORBIDDEN_IMPORTS = {"ctypes", "_ctypes", "cffi"}


def _texts(value, found: list[str]) -> None:
    if value is None or isinstance(value, (int, float, bool)):
        return
    if isinstance(value, (bytes, bytearray)):
        found.append(value.decode("utf-8", "replace"))
        return
    if isinstance(value, str):
        found.append(value)
        return
    if isinstance(value, os.PathLike):
        found.append(os.fspath(value))
        return
    filename = getattr(value, "co_filename", None)
    if isinstance(filename, str):
        found.append(filename)
    if isinstance(value, (list, tuple)):
        for item in value:
            _texts(item, found)


def _mentions_checker(value) -> bool:
    found: list[str] = []
    _texts(value, found)
    for text in found:
        if CHECKER in text.replace("\\", "/"):
            return True
    return False


def _is_spawn(event: str) -> bool:
    if event in SPAWN_EVENTS or event.startswith("runpy."):
        return True
    if event.startswith("os.spawn") or event.startswith("os.exec") or event.startswith("os.posix_spawn"):
        return True
    return False


def _bad_import(module: object) -> bool:
    name = str(module or "").replace("\\", "/")
    return any(marker in name for marker in IMPORT_MARKERS)


# Plant snippets are not loop files. Deny every ctypes use while one runs.
DENY_ALL_CTYPES = False


def _ctypes_message(event: str, args) -> str | None:
    module = str(args[0] if args else "")
    if event == "import" and module.split(".", 1)[0] in FORBIDDEN_IMPORTS:
        return f"separation guard: import {module}"
    if event.startswith("ctypes."):
        return f"separation guard: {event}"
    return None


def guard(event: str, args) -> None:
    """Abort the audited operation when the loop reaches the checker or a process."""
    if DENY_ALL_CTYPES:
        message = _ctypes_message(event, args)
        if message:
            raise RuntimeError(message)
    message = blocked_ctypes(event, args)
    if message:
        raise RuntimeError(message)
    if _is_spawn(event):
        raise RuntimeError(f"separation guard: process event {event}")
    if event == "import":
        module = args[0] if args else ""
        filename = args[1] if len(args) > 1 else None
        if _bad_import(module) or _mentions_checker(filename):
            raise RuntimeError(f"separation guard: import {module}")
        return
    if event in {"open", "exec", "compile"} and _mentions_checker(args):
        raise RuntimeError(f"separation guard: {event} touched {CHECKER}")


def hide_checker(root: Path) -> None:
    """Cover the checker directory in this mount namespace."""
    target = (root / CHECKER).resolve()
    empty = Path(tempfile.mkdtemp(prefix="hansei-hidden-"))
    subprocess.check_call(["mount", "--bind", str(empty), str(target)])
    if (target / "score.py").exists():
        raise RuntimeError("separation guard: checker directory is still visible")
    print("checker hidden")


def run_clean(out_root: Path) -> int:
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    os.chdir(root)
    out_root.mkdir(parents=True, exist_ok=True)
    from loop.runner.cli import main
    from loop.runner.harness import run_dry, run_loop

    common = dict(
        data_dir=out_root / "data",
        workflow_path=root / "loop" / "workflow" / "expense_approval.yaml",
        template_path=root / "loop" / "checklist" / "template.yaml",
        intent_path=out_root / "intent.md",
    )
    run_dry(out_dir=out_root / "dry", **common)
    run_loop(out_dir=out_root / "loop", runs=3, **common)
    dry_code = main(
        [
            "dry-run",
            "--out",
            str(out_root / "cli-dry"),
            "--data-dir",
            str(out_root / "cli-data"),
            "--intent",
            str(out_root / "cli-intent.md"),
        ]
    )
    loop_code = main(
        [
            "loop",
            "--out",
            str(out_root / "cli-loop"),
            "--data-dir",
            str(out_root / "cli-data-2"),
            "--intent",
            str(out_root / "cli-intent-2.md"),
        ]
    )
    if dry_code != 0 or loop_code != 0:
        print("separation guard: a loop command failed", file=sys.stderr)
        return 1
    print("separation guard: clean")
    return 0


def run_plant(plant_path: Path) -> int:
    global DENY_ALL_CTYPES
    DENY_ALL_CTYPES = True
    source = plant_path.read_text(encoding="utf-8")
    try:
        exec(compile(source, "<plant>", "exec"), {"__name__": "plant"})
    except RuntimeError as exc:
        if str(exc).startswith("separation guard:"):
            print(exc, file=sys.stderr)
            return 1
        raise
    except ModuleNotFoundError as exc:
        # importlib.import_module of a built name raises here without an
        # import audit event when the module does not exist.
        print(f"separation guard: import {exc}", file=sys.stderr)
        return 1
    print("separation guard: plant was not stopped", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[1] == "clean" and os.environ.get("HANSEI_ISOLATED") != "1":
        # Child mount namespace, no root and no container. The parent keeps
        # the real checker directory; this process cannot.
        os.environ["HANSEI_ISOLATED"] = "1"
        script = str(Path(__file__).resolve())
        os.execvp(
            "unshare",
            ["unshare", "--user", "--mount", "--map-root-user", sys.executable, script, *argv[1:]],
        )
    if os.environ.get("HANSEI_ISOLATED") == "1":
        hide_checker(Path(__file__).resolve().parents[1])
    sys.addaudithook(guard)
    if len(argv) < 2:
        print("usage: separation_audit.py clean OUT | plant PLANT.py", file=sys.stderr)
        return 2
    if argv[1] == "clean":
        return run_clean(Path(argv[2]))
    if argv[1] == "plant":
        return run_plant(Path(argv[2]))
    print(f"unknown mode {argv[1]}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
