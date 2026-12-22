"""Detached idle-timeout auto-shutdown watchdog for Hansei warm Colab sessions.

Polls ``.colab_warm_session.json`` on a bounded interval and calls
``ColabBridge.stop_session()`` + ``verify_zero_active()`` once the warm runtime
has been idle (``busy == False``) for at least ``idle_timeout_sec`` seconds.
Python stdlib only.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.colab_bridge import (  # noqa: E402
    COLAB_BIN,
    DEFAULT_IDLE_TIMEOUT_SEC,
    DEFAULT_WARM_RECEIPT_PATH,
    DEFAULT_WARM_STATE_PATH,
    ENV_ALLOWED_EMAIL,
    WSL_DISTRO,
    ColabBridge,
    _atomic_write_json,
    redact_for_artifact,
)


def _parse_utc_iso(raw: str) -> datetime:
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def default_bridge_factory() -> ColabBridge:
    """Construct a ColabBridge using current environment variables (stdlib-only)."""
    return ColabBridge(
        allowed_email=os.environ.get(ENV_ALLOWED_EMAIL, ""),
        wsl_distro=os.environ.get("HANSEI_WSL_DISTRO", WSL_DISTRO),
        colab_bin=os.environ.get("HANSEI_WSL_COLAB_BIN", COLAB_BIN),
    )


def check_and_maybe_stop(
    state_path: Path | str,
    receipt_path: Path | str,
    bridge_factory: Callable[[], ColabBridge] | None = None,
    now_utc: datetime | None = None,
) -> str:
    """Run one deterministic watchdog evaluation pass.

    Returns one of:
      - ``"no_state"``: warm state file missing (or vanished)
      - ``"busy_skip"``: warm session is actively executing a run
      - ``"still_warm"``: idle duration is still below ``idle_timeout_sec``
      - ``"stopped_idle"``: idle timeout reached; session stopped, receipt written, state deleted
      - ``"stop_error"``: stop attempt raised and zero-active could not be verified
    """
    state_p = Path(state_path)
    receipt_p = Path(receipt_path)

    if not state_p.is_file():
        return "no_state"

    try:
        state = json.loads(state_p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "no_state"
    except (OSError, json.JSONDecodeError):
        return "no_state"

    if not isinstance(state, dict) or not state.get("session_name"):
        return "no_state"

    if bool(state.get("busy", False)):
        return "busy_skip"

    now = now_utc if now_utc is not None else datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    last_activity = _parse_utc_iso(str(state["last_activity_utc"]))
    idle_timeout_sec = float(state.get("idle_timeout_sec", DEFAULT_IDLE_TIMEOUT_SEC))
    idle_seconds = max(0.0, (now - last_activity).total_seconds())

    if idle_seconds < idle_timeout_sec:
        return "still_warm"

    factory = bridge_factory if bridge_factory is not None else default_bridge_factory
    bridge = factory()
    session_name = str(state["session_name"])

    stop_error: str | None = None
    verified_zero_active = False
    sessions_after: list[str] = []
    usage_after = None

    try:
        bridge.stop_session(session_name)
        verified_zero_active, sessions_after, usage_after = bridge.verify_zero_active()
    except Exception as exc:  # noqa: BLE001
        stop_error = f"{type(exc).__name__}: {exc}"
        try:
            verified_zero_active, sessions_after, usage_after = bridge.verify_zero_active()
        except Exception:  # noqa: BLE001
            pass

    receipt: dict[str, Any] = {
        "stopped_by": "idle_watchdog",
        "session_name": session_name,
        "gpu": state.get("gpu"),
        "stopped_at_utc": now.isoformat(),
        "idle_seconds": round(idle_seconds, 3),
        "idle_timeout_sec": idle_timeout_sec,
        "verified_zero_active": bool(verified_zero_active),
        "sessions_after": sessions_after,
        "usage_after": usage_after.to_dict() if usage_after is not None else None,
        "error": stop_error,
    }
    _atomic_write_json(receipt_p, redact_for_artifact(receipt))

    if verified_zero_active:
        state_p.unlink(missing_ok=True)
        return "stopped_idle"
    return "stop_error"


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Idle auto-shutdown watchdog for Hansei warm Colab sessions.",
        allow_abbrev=False,
    )
    parser.add_argument("--state-file", type=Path, default=DEFAULT_WARM_STATE_PATH)
    parser.add_argument("--receipt-file", type=Path, default=DEFAULT_WARM_RECEIPT_PATH)
    parser.add_argument("--poll-sec", type=float, default=30.0)
    parser.add_argument("--once", action="store_true", default=False)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    bridge_factory: Callable[[], ColabBridge] | None = None,
) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.once:
        outcome = check_and_maybe_stop(
            args.state_file,
            args.receipt_file,
            bridge_factory=bridge_factory,
        )
        return 1 if outcome == "stop_error" else 0

    poll_sec = max(0.1, float(args.poll_sec))
    while True:
        outcome = check_and_maybe_stop(
            args.state_file,
            args.receipt_file,
            bridge_factory=bridge_factory,
        )
        if outcome in ("no_state", "stopped_idle"):
            return 0
        time.sleep(poll_sec)


if __name__ == "__main__":
    raise SystemExit(main())
