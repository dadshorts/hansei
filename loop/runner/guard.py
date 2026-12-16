"""Boundary for the loop process.

Denies ctypes, _ctypes, and cffi when the caller is loop or data code,
and denies ctypes audit events from that same code: dlopen, dlsym,
call_function, and the rest of that family. Libraries the generator
imports may still load ctypes. The hook does not spawn a process.
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

_FORBIDDEN_IMPORTS = {"ctypes", "_ctypes", "cffi"}
_INSTALLED = False
_IN_GUARD = False
_SELF = Path(__file__).resolve()
_REPO = _SELF.parents[2]
_LOOP_ROOTS = (_REPO / "loop", _REPO / "data")


def install() -> None:
    """Install the boundary hook once."""
    global _INSTALLED
    if _INSTALLED:
        return
    sys.addaudithook(_guard)
    _INSTALLED = True


def blocked_ctypes(event: str, args) -> str | None:
    """Return a guard message when loop code reaches ctypes. Otherwise None."""
    module = ""
    if event == "import":
        module = str(args[0] if args else "")
        if module.split(".", 1)[0] not in _FORBIDDEN_IMPORTS:
            return None
    elif not event.startswith("ctypes."):
        return None
    if not _caller_is_loop():
        return None
    if event == "import":
        return f"separation guard: import {module}"
    return f"separation guard: {event}"


def _caller_is_loop() -> bool:
    """True when the code that reached ctypes is loop or data code.

    The generator imports a date library that imports ctypes on its own.
    Only the frame that actually reached ctypes counts, not the frames
    above it.
    """
    for frame in reversed(traceback.extract_stack()):
        filename = frame.filename
        if not filename or filename.startswith("<"):
            continue
        text = filename.replace("\\", "/")
        if text.endswith("/loop/runner/guard.py") or text.endswith("/tests/separation_audit.py"):
            continue
        if "importlib" in text or "/ctypes/" in text:
            continue
        try:
            path = Path(filename).resolve()
        except OSError:
            return False
        if path == _SELF:
            continue
        for root in _LOOP_ROOTS:
            if path == root or root in path.parents:
                return True
        return False
    return False


def _guard(event: str, args) -> None:
    global _IN_GUARD
    if _IN_GUARD:
        return
    _IN_GUARD = True
    try:
        message = blocked_ctypes(event, args)
    finally:
        _IN_GUARD = False
    if message:
        raise RuntimeError(message)
