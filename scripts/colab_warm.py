"""Operator CLI for Hansei warm Colab sessions (status / touch / stop).

Python stdlib only, ``allow_abbrev=False``.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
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
    _read_warm_state,
    is_pid_alive,
    redact_for_artifact,
    spawn_idle_watchdog,
)


def _utc_now(now_utc: datetime | None = None) -> datetime:
    now = now_utc if now_utc is not None else datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _parse_utc_iso(raw: str) -> datetime:
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def default_bridge_factory() -> ColabBridge:
    return ColabBridge(
        allowed_email=os.environ.get(ENV_ALLOWED_EMAIL, ""),
        wsl_distro=os.environ.get("HANSEI_WSL_DISTRO", WSL_DISTRO),
        colab_bin=os.environ.get("HANSEI_WSL_COLAB_BIN", COLAB_BIN),
    )


def cmd_status(
    state_path: Path,
    *,
    now_utc: datetime | None = None,
) -> tuple[int, dict[str, Any]]:
    state = _read_warm_state(state_path)
    if not state or not state.get("session_name"):
        return 0, {
            "active": False,
            "session_name": None,
            "gpu": None,
            "busy": False,
            "idle_seconds": None,
            "remaining_seconds": None,
            "idle_timeout_sec": None,
            "watchdog_pid": None,
            "watchdog_alive": False,
        }

    now = _utc_now(now_utc)
    last_activity = _parse_utc_iso(str(state["last_activity_utc"]))
    idle_timeout_sec = int(state.get("idle_timeout_sec", DEFAULT_IDLE_TIMEOUT_SEC))
    idle_seconds = round(max(0.0, (now - last_activity).total_seconds()), 3)
    remaining_seconds = round(max(0.0, idle_timeout_sec - idle_seconds), 3)
    watchdog_pid = state.get("watchdog_pid")

    payload: dict[str, Any] = {
        "active": True,
        "session_name": state.get("session_name"),
        "gpu": state.get("gpu"),
        "gpu_name": state.get("gpu_name"),
        "gpu_vram_mb": state.get("gpu_vram_mb"),
        "busy": bool(state.get("busy", False)),
        "idle_seconds": idle_seconds,
        "remaining_seconds": remaining_seconds,
        "idle_timeout_sec": idle_timeout_sec,
        "watchdog_pid": watchdog_pid,
        "watchdog_alive": is_pid_alive(watchdog_pid),
        "last_activity_utc": state.get("last_activity_utc"),
    }
    return 0, redact_for_artifact(payload)


def cmd_touch(
    state_path: Path,
    *,
    receipt_path: Path = DEFAULT_WARM_RECEIPT_PATH,
    now_utc: datetime | None = None,
    spawn_watchdog: bool = True,
    watchdog_spawner: Callable[..., int] = spawn_idle_watchdog,
) -> tuple[int, dict[str, Any]]:
    state = _read_warm_state(state_path)
    if not state or not state.get("session_name"):
        return 1, {
            "active": False,
            "touched": False,
            "error": f"No active warm session state found at {state_path}",
        }

    now = _utc_now(now_utc)
    state["last_activity_utc"] = now.isoformat()
    watchdog_pid = state.get("watchdog_pid")
    alive = is_pid_alive(watchdog_pid)

    _atomic_write_json(state_path, redact_for_artifact(state))
    if spawn_watchdog and not alive:
        watchdog_pid = watchdog_spawner(state_path, receipt_path=receipt_path)
        state["watchdog_pid"] = watchdog_pid
        alive = True
        _atomic_write_json(state_path, redact_for_artifact(state))

    idle_timeout_sec = int(state.get("idle_timeout_sec", DEFAULT_IDLE_TIMEOUT_SEC))
    payload: dict[str, Any] = {
        "active": True,
        "touched": True,
        "session_name": state.get("session_name"),
        "gpu": state.get("gpu"),
        "busy": bool(state.get("busy", False)),
        "idle_seconds": 0.0,
        "remaining_seconds": float(idle_timeout_sec),
        "idle_timeout_sec": idle_timeout_sec,
        "watchdog_pid": watchdog_pid,
        "watchdog_alive": alive,
        "last_activity_utc": state["last_activity_utc"],
    }
    return 0, redact_for_artifact(payload)


def cmd_stop(
    state_path: Path,
    receipt_path: Path,
    *,
    session_name_override: str | None = None,
    bridge_factory: Callable[[], ColabBridge] | None = None,
    now_utc: datetime | None = None,
) -> tuple[int, dict[str, Any]]:
    state = _read_warm_state(state_path)
    session_name = session_name_override or (
        str(state["session_name"]) if state and state.get("session_name") else None
    )
    if not session_name:
        return 1, {
            "stopped": False,
            "error": f"No active warm session state found at {state_path}",
        }

    now = _utc_now(now_utc)
    factory = bridge_factory if bridge_factory is not None else default_bridge_factory
    bridge = factory()

    bridge.stop_session(session_name)
    verified_zero_active, sessions_after, usage_after = bridge.verify_zero_active()

    receipt: dict[str, Any] = {
        "stopped_by": "manual_cli",
        "session_name": session_name,
        "gpu": state.get("gpu") if state else None,
        "stopped_at_utc": now.isoformat(),
        "verified_zero_active": bool(verified_zero_active),
        "sessions_after": sessions_after,
        "usage_after": usage_after.to_dict() if usage_after is not None else None,
    }
    redacted_receipt = redact_for_artifact(receipt)
    _atomic_write_json(receipt_path, redacted_receipt)
    if verified_zero_active:
        state_path.unlink(missing_ok=True)
    return (0 if verified_zero_active else 1), redacted_receipt


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage Hansei warm Colab sessions (status / touch / stop).",
        allow_abbrev=False,
    )
    parser.add_argument("--state-file", type=Path, default=DEFAULT_WARM_STATE_PATH)
    parser.add_argument("--receipt-file", type=Path, default=DEFAULT_WARM_RECEIPT_PATH)

    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show warm session status and remaining idle time", allow_abbrev=False)
    p_status.add_argument("--state-file", type=Path, default=argparse.SUPPRESS)

    p_touch = sub.add_parser("touch", help="Reset idle timer and ensure watchdog is armed", allow_abbrev=False)
    p_touch.add_argument("--state-file", type=Path, default=argparse.SUPPRESS)
    p_touch.add_argument("--receipt-file", type=Path, default=argparse.SUPPRESS)
    p_touch.add_argument("--no-spawn-watchdog", action="store_true", default=False)

    p_stop = sub.add_parser("stop", help="Immediately stop the warm session and verify zero active", allow_abbrev=False)
    p_stop.add_argument("--state-file", type=Path, default=argparse.SUPPRESS)
    p_stop.add_argument("--receipt-file", type=Path, default=argparse.SUPPRESS)
    p_stop.add_argument("--session-name", default=None)

    return parser


def main(
    argv: list[str] | None = None,
    *,
    bridge_factory: Callable[[], ColabBridge] | None = None,
    now_utc: datetime | None = None,
    watchdog_spawner: Callable[..., int] = spawn_idle_watchdog,
) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.command == "status":
        code, payload = cmd_status(args.state_file, now_utc=now_utc)
    elif args.command == "touch":
        code, payload = cmd_touch(
            args.state_file,
            receipt_path=args.receipt_file,
            now_utc=now_utc,
            spawn_watchdog=not args.no_spawn_watchdog,
            watchdog_spawner=watchdog_spawner,
        )
    elif args.command == "stop":
        code, payload = cmd_stop(
            args.state_file,
            args.receipt_file,
            session_name_override=args.session_name,
            bridge_factory=bridge_factory,
            now_utc=now_utc,
        )
    else:
        return 2

    print(json.dumps(payload, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
