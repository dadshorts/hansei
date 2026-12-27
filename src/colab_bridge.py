"""Fail-closed Google Colab CLI bridge for Hansei (Python 3.13 stdlib-only).

Invokes ``google-colab-cli`` inside WSL (``Ubuntu-24.04``) using explicit
``argv`` lists with ``shell=False`` and converts Windows paths via ``wslpath -u``.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from typing import Any, Callable, Iterator, Sequence

WSL_DISTRO = os.environ.get("HANSEI_WSL_DISTRO", "Ubuntu-24.04")
COLAB_BIN = os.environ.get("HANSEI_WSL_COLAB_BIN", "colab")
ENV_ALLOWED_EMAIL = "HANSEI_ALLOWED_COLAB_EMAIL"
COMPLETION_SENTINEL = "__HANSEI_JOB_OK__"
GPU_PROBE_PREFIX = "__HANSEI_GPU_JSON__:"
ALLOWED_GPUS = frozenset({"T4", "L4", "G4", "H100", "A100"})
DEFAULT_LOCKFILE = Path("colab_session.json")
DEFAULT_WARM_STATE_PATH = Path(".colab_warm_session.json")
DEFAULT_WARM_RECEIPT_PATH = Path(".colab_warm_last_stop.json")
DEFAULT_IDLE_TIMEOUT_SEC = 900
WATCHDOG_SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "colab_idle_watchdog.py"

_SESSION_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_TRACEBACK_ERROR_RE = re.compile(
    r"(?m)^(?:[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception)|SystemExit|KeyboardInterrupt):"
)
_FORBIDDEN_SCRIPT_PATTERNS = (
    re.compile(r"(?i)\b(?:drive\.mount|drivemount)\b"),
    re.compile(r"(?i)\bfrom\s+google\.colab\s+import\s+drive\b"),
    re.compile(r"(?i)\b(?:curl|wget)\b[^\n|]*\|\s*(?:ba)?sh\b"),
    re.compile(r"(?i)\birm\b[^\n|]*\|\s*iex\b"),
)

_BALANCE_RE = re.compile(
    r"Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units", re.IGNORECASE
)
_RATE_RE = re.compile(r"Usage rate:\s*([0-9]+(?:\.[0-9]+)?)/hr", re.IGNORECASE)
_ASSIGNMENTS_RE = re.compile(r"Active assignments:\s*(\d+)", re.IGNORECASE)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_WIN_USER_PATH_RE = re.compile(r"([A-Za-z]:\\+Users\\+)([^\\/\s\"'`]+)", re.IGNORECASE)
_LINUX_HOME_PATH_RE = re.compile(r"(/home/)([^/\s\"'`]+)")
_COLAB_PROXY_TOKEN_RE = re.compile(r"(colab-runtime-proxy-token=)[^&\s'\"]+", re.IGNORECASE)
_SAFE_PLACEHOLDER_USERS = frozenset({"demo", "<user>", "user", "runner"})


def redact_text(text: str) -> str:
    """Redact personal emails, local OS user paths, and Colab proxy tokens before persisting artifacts."""
    if not text:
        return text

    def _replace_email(match: re.Match[str]) -> str:
        domain = match.group(1).lower()
        if domain == "example.com" or domain.endswith(".example.com") or domain.endswith("noreply.github.com"):
            return match.group(0)
        return "<redacted-email>"

    def _replace_win_user(match: re.Match[str]) -> str:
        user = match.group(2)
        if user.lower() in _SAFE_PLACEHOLDER_USERS:
            return match.group(0)
        return f"{match.group(1)}<user>"

    def _replace_linux_user(match: re.Match[str]) -> str:
        user = match.group(2)
        if user.lower() in _SAFE_PLACEHOLDER_USERS:
            return match.group(0)
        return f"{match.group(1)}<user>"

    cleaned = _EMAIL_RE.sub(_replace_email, text)
    cleaned = _WIN_USER_PATH_RE.sub(_replace_win_user, cleaned)
    cleaned = _LINUX_HOME_PATH_RE.sub(_replace_linux_user, cleaned)
    cleaned = _COLAB_PROXY_TOKEN_RE.sub(r"\1<redacted>", cleaned)
    return cleaned


def redact_for_artifact(obj: Any) -> Any:
    """Recursively redact personal emails and local user paths in JSON-serializable data."""
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, list):
        return [redact_for_artifact(item) for item in obj]
    if isinstance(obj, dict):
        return {k: redact_for_artifact(v) for k, v in obj.items()}
    return obj


def _run_with_startup_heartbeat(
    argv: list[str],
    *,
    startup_timeout: float | None,
    wall_timeout: float,
    popen_factory: Any = subprocess.Popen,
) -> subprocess.CompletedProcess[str]:
    """Run subprocess (shell=False) and fail fast if no stdout arrives before startup_timeout."""
    proc = popen_factory(
        argv,
        shell=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
    first_stdout = threading.Event()
    ws_lost = threading.Event()

    def _drain(stream: Any, bucket: list[str], *, is_stdout: bool) -> None:
        if stream is None:
            return
        try:
            for line in iter(stream.readline, ""):
                bucket.append(line)
                if is_stdout and line:
                    first_stdout.set()
                elif not is_stdout and "Connection was lost" in line:
                    ws_lost.set()
        finally:
            try:
                stream.close()
            except Exception:  # noqa: BLE001
                pass

    t_out = threading.Thread(target=_drain, args=(proc.stdout, stdout_chunks), kwargs={"is_stdout": True}, daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, stderr_chunks), kwargs={"is_stdout": False}, daemon=True)
    t_out.start()
    t_err.start()

    def _terminate_and_collect() -> tuple[str, str]:
        try:
            proc.terminate()
            proc.wait(timeout=3.0)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
                proc.wait(timeout=3.0)
            except Exception:  # noqa: BLE001
                pass
        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        return "".join(stdout_chunks), "".join(stderr_chunks)

    start_mono = time.monotonic()
    wall_deadline = start_mono + max(0.1, float(wall_timeout))
    startup_deadline = (
        min(wall_deadline, start_mono + max(0.1, float(startup_timeout)))
        if startup_timeout is not None
        else None
    )

    while proc.poll() is None:
        now = time.monotonic()
        if now >= wall_deadline:
            out_s, err_s = _terminate_and_collect()
            raise subprocess.TimeoutExpired(cmd=argv, timeout=wall_timeout, output=out_s, stderr=err_s)
        if startup_deadline is not None and not first_stdout.is_set():
            if ws_lost.is_set():
                out_s, err_s = _terminate_and_collect()
                raise RemoteExecutionError(
                    "colab exec lost Jupyter websocket before worker started",
                    stdout=out_s,
                    stderr=err_s,
                    timed_out=True,
                )
            if now >= startup_deadline:
                out_s, err_s = _terminate_and_collect()
                raise RemoteExecutionError(
                    f"colab exec startup heartbeat timed out after {startup_timeout:.1f}s "
                    "(no worker output — likely dropped Colab websocket)",
                    stdout=out_s,
                    stderr=err_s,
                    timed_out=True,
                )
        time.sleep(0.05)

    t_out.join(timeout=5.0)
    t_err.join(timeout=5.0)
    return subprocess.CompletedProcess(
        args=argv,
        returncode=int(proc.returncode or 0),
        stdout="".join(stdout_chunks),
        stderr="".join(stderr_chunks),
    )


class ColabBridgeError(RuntimeError):
    """Base exception for all Colab bridge failures."""


class PreflightError(ColabBridgeError):
    """Raised when auth, email, or orphan-session gates fail before provisioning."""


class ProvisionError(ColabBridgeError):
    """Raised when provisioning or status verification fails."""


class InsufficientVRAMError(ColabBridgeError):
    """Raised when the provisioned GPU fails the VRAM or nvidia-smi gate."""


HardwareMismatchError = InsufficientVRAMError


def _compact_output_snippet(stdout: str, stderr: str, *, max_chars: int = 500) -> str:
    """Build a compact single-line diagnostic snippet from the tail of stdout/stderr."""
    parts: list[str] = []
    for label, text in (("stderr", stderr), ("stdout", stdout)):
        cleaned = " ".join(_strip_ansi(text).split())
        if cleaned:
            if len(cleaned) > max_chars:
                cleaned = "..." + cleaned[-(max_chars - 3) :]
            parts.append(f"{label}={cleaned!r}")
    return ", ".join(parts)


class RemoteExecutionError(ColabBridgeError):
    """Raised when remote script execution fails, crashes, times out, or misses sentinel."""

    def __init__(
        self,
        message: str,
        *,
        returncode: int | None = None,
        stdout: str = "",
        stderr: str = "",
        timed_out: bool = False,
    ) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.timed_out = timed_out

    def __str__(self) -> str:
        base = super().__str__()
        snippet = _compact_output_snippet(self.stdout, self.stderr)
        return f"{base} ({snippet})" if snippet else base


class TeardownError(ColabBridgeError):
    """Raised when stopping a session or verifying zero active runtimes fails."""


@dataclass(frozen=True)
class WhoamiInfo:
    """Parsed identity details from ``colab whoami``."""

    auth_provider: str
    email: str
    expires_in: str = ""
    raw_output: str = ""


@dataclass(frozen=True)
class UsageInfo:
    """Parsed compute-unit telemetry from ``colab usage``."""

    balance_cu: float
    usage_rate_per_hr: float
    active_assignments: int
    raw_output: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize usage fields for JSON receipts and lockfiles."""
        return {
            "balance_cu": self.balance_cu,
            "usage_rate_per_hr": self.usage_rate_per_hr,
            "active_assignments": self.active_assignments,
        }


@dataclass(frozen=True)
class GpuInfo:
    """Parsed GPU telemetry from remote ``nvidia-smi`` probe."""

    gpu_name: str
    gpu_vram_mb: int


@dataclass(frozen=True)
class ExecResult:
    """Captured output from a successful remote ``colab exec`` invocation."""

    returncode: int
    stdout: str
    stderr: str
    argv: tuple[str, ...]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Atomically write JSON to ``path`` via temporary file + ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _read_warm_state(path: Path) -> dict[str, Any] | None:
    """Read a warm-session JSON state file if present and valid."""
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return loaded if isinstance(loaded, dict) else None


def is_pid_alive(pid: int | None) -> bool:
    """Return True if process ``pid`` is currently running (stdlib-only, Windows + POSIX)."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        process_query_limited_information = 0x1000
        still_active = 259
        handle = ctypes.windll.kernel32.OpenProcess(
            process_query_limited_information, False, pid
        )
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == still_active
            return False
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def spawn_idle_watchdog(
    state_path: Path | str,
    *,
    receipt_path: Path | str | None = None,
    poll_sec: float = 30.0,
    watchdog_script: Path | None = None,
    popen_factory: Any = subprocess.Popen,
) -> int:
    """Spawn ``scripts/colab_idle_watchdog.py`` detached and return its PID."""
    script = watchdog_script if watchdog_script is not None else WATCHDOG_SCRIPT_PATH
    resolved_state = Path(state_path).resolve()
    resolved_receipt = (
        Path(receipt_path).resolve()
        if receipt_path is not None
        else (resolved_state.parent / DEFAULT_WARM_RECEIPT_PATH.name).resolve()
    )
    argv = [
        sys.executable,
        str(script),
        "--state-file",
        str(resolved_state),
        "--receipt-file",
        str(resolved_receipt),
        "--poll-sec",
        str(float(poll_sec)),
    ]
    popen_kwargs: dict[str, Any] = {
        "shell": False,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True
    proc = popen_factory(argv, **popen_kwargs)
    return int(proc.pid)


def _line_matches_session(line: str, session_name: str) -> bool:
    """Return True if a ``colab sessions`` output line refers to ``session_name``."""
    tokens = [tok.strip("()[]*,:") for tok in line.strip().split() if tok.strip("()[]*,:")]
    if not tokens:
        return False
    if tokens[0] == session_name:
        return True
    if len(tokens) >= 2 and tokens[0] in {"*", "-", "•", "●", ">"} and tokens[1] == session_name:
        return True
    return False


def _validate_session_name(session_name: str) -> str:
    if not isinstance(session_name, str) or not _SESSION_NAME_RE.fullmatch(session_name):
        raise PreflightError(
            f"Invalid session name {session_name!r}; must match {_SESSION_NAME_RE.pattern}"
        )
    return session_name


def _validate_remote_path(remote_path: str) -> str:
    if (
        not isinstance(remote_path, str)
        or not remote_path.startswith("/")
        or any(ch in remote_path for ch in ("\n", "\r", "\x00"))
    ):
        raise ColabBridgeError(
            f"Invalid remote POSIX path {remote_path!r}; must be an absolute POSIX path."
        )
    return remote_path


def _check_script_policy(script_path: Path) -> None:
    """Fail-closed scan rejecting Drive mounts and piped remote install scripts."""
    content = script_path.read_text(encoding="utf-8", errors="replace")
    for pattern in _FORBIDDEN_SCRIPT_PATTERNS:
        match = pattern.search(content)
        if match:
            raise ColabBridgeError(
                f"Forbidden pattern {match.group(0)!r} found in script {script_path}"
            )


def _detect_remote_failure(
    *,
    returncode: int,
    stdout: str,
    stderr: str,
    require_sentinel: bool,
    sentinel: str,
) -> str | None:
    """Return a failure reason if remote execution failed, else None."""
    combined_raw = f"{stdout}\n{stderr}"
    combined_clean = _strip_ansi(combined_raw)

    if returncode != 0:
        return f"colab exec exited with code {returncode}"
    if "Traceback (most recent call last):" in combined_clean:
        return "Remote Python traceback detected in colab exec output"
    if "CellExecutionError" in combined_clean:
        return "Remote CellExecutionError detected in colab exec output"
    match = _TRACEBACK_ERROR_RE.search(combined_clean)
    if match:
        return f"Remote exception marker {match.group(0)!r} detected in colab exec output"
    if require_sentinel and sentinel not in combined_clean:
        return f"Expected completion sentinel {sentinel!r} missing from colab exec output"
    return None


def parse_whoami(output: str) -> WhoamiInfo:
    """Parse ``colab whoami`` output fail-closed."""
    fields: dict[str, str] = {}
    for line in _strip_ansi(output).splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip().lower()] = value.strip()

    auth_provider = fields.get("auth provider", "")
    email = fields.get("email", "")
    expires_in = fields.get("expires in", "")
    if not auth_provider or not email:
        raise PreflightError(
            f"Unable to parse auth provider/email from colab whoami output: {output!r}"
        )
    return WhoamiInfo(
        auth_provider=auth_provider,
        email=email,
        expires_in=expires_in,
        raw_output=output,
    )


def parse_usage(output: str) -> UsageInfo:
    """Parse ``colab usage`` output fail-closed."""
    clean = _strip_ansi(output)
    bal_match = _BALANCE_RE.search(clean)
    rate_match = _RATE_RE.search(clean)
    assign_match = _ASSIGNMENTS_RE.search(clean)
    if not (bal_match and rate_match and assign_match):
        raise ColabBridgeError(f"Unable to parse colab usage output: {output!r}")
    return UsageInfo(
        balance_cu=float(bal_match.group(1)),
        usage_rate_per_hr=float(rate_match.group(1)),
        active_assignments=int(assign_match.group(1)),
        raw_output=output,
    )


def parse_sessions(output: str) -> list[str]:
    """Parse ``colab sessions`` output; returns active session lines/names."""
    clean = _strip_ansi(output).strip()
    if not clean:
        raise ColabBridgeError("Empty output from colab sessions; refusing to assume 0 active")

    lowered = clean.lower()
    lines = [line.strip() for line in clean.splitlines() if line.strip()]
    if "no active sessions found" in lowered:
        extra = [line for line in lines if "no active sessions" not in line.lower()]
        if not extra:
            return []
        return extra

    active: list[str] = []
    for line in lines:
        if line.startswith("[colab]"):
            continue
        if set(line) <= {"-", "=", " "}:
            continue
        active.append(line)
    return active or lines


class ColabBridge:
    """Fail-closed wrapper around ``google-colab-cli`` running in WSL."""

    def __init__(
        self,
        allowed_email: str | None = None,
        *,
        wsl_distro: str = WSL_DISTRO,
        colab_bin: str = COLAB_BIN,
        command_runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
        default_lockfile_path: Path | str = DEFAULT_LOCKFILE,
        fast_wsl_path: bool = False,
    ) -> None:
        self._explicit_allowed_email = allowed_email
        self.wsl_distro = wsl_distro
        self.colab_bin = colab_bin
        self._command_runner = command_runner
        self.default_lockfile_path = Path(default_lockfile_path)
        self.fast_wsl_path = bool(fast_wsl_path)

    def _run_subprocess(
        self, argv: list[str], *, timeout: float | None = 60.0
    ) -> subprocess.CompletedProcess[str]:
        """Run a subprocess strictly via argv list with ``shell=False``."""
        runner = self._command_runner if self._command_runner is not None else subprocess.run
        return runner(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )

    def _wsl_argv(self, *args: str) -> list[str]:
        # Use --exec so WSL invokes execve directly with zero Linux shell escaping.
        return ["wsl", "-d", self.wsl_distro, "--exec", *args]

    def _colab_argv(self, *args: str) -> list[str]:
        return self._wsl_argv(self.colab_bin, *args)

    def _run_colab(
        self, *args: str, timeout: float | None = 60.0
    ) -> subprocess.CompletedProcess[str]:
        return self._run_subprocess(self._colab_argv(*args), timeout=timeout)

    def resolve_allowed_email(self) -> str:
        """Resolve allowed personal email from explicit argument or environment."""
        candidate = (
            self._explicit_allowed_email
            if self._explicit_allowed_email is not None
            else os.environ.get(ENV_ALLOWED_EMAIL, "")
        )
        cleaned = candidate.strip()
        if not cleaned or "@" not in cleaned:
            raise PreflightError(
                f"Allowed Colab email must be explicitly configured via allowed_email "
                f"or {ENV_ALLOWED_EMAIL}."
            )
        return cleaned

    def to_wsl_path(self, win_path: Path | str, *, timeout: float = 30.0) -> str:
        """Translate a Windows path (including spaces) to a WSL path using ``wslpath -u``."""
        raw = str(os.fspath(win_path)).strip()
        if not raw:
            raise ColabBridgeError("Cannot convert empty Windows path to WSL path")
        normalized = os.path.normpath(raw) if os.path.isabs(raw) else os.path.abspath(raw)
        if self.fast_wsl_path:
            drive_match = re.match(r"^([A-Za-z]):[\\/](.*)$", normalized)
            if drive_match:
                drive = drive_match.group(1).lower()
                rest = drive_match.group(2).replace("\\", "/")
                return f"/mnt/{drive}/{rest}" if rest else f"/mnt/{drive}"
        argv = self._wsl_argv("wslpath", "-u", normalized)
        try:
            proc = self._run_subprocess(argv, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ColabBridgeError(f"wslpath -u timed out for {raw!r}") from exc
        if proc.returncode != 0:
            raise ColabBridgeError(
                f"wslpath -u failed ({proc.returncode}) for {raw!r}: {proc.stderr.strip()}"
            )
        wsl_path = proc.stdout.strip()
        if not wsl_path:
            raise ColabBridgeError(f"wslpath -u returned empty output for {raw!r}")
        return wsl_path

    def whoami(self, *, timeout: float = 45.0) -> WhoamiInfo:
        """Run ``colab whoami`` and parse auth provider and email."""
        try:
            proc = self._run_colab("whoami", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise PreflightError("colab whoami timed out") from exc
        if proc.returncode != 0:
            raise PreflightError(
                f"colab whoami failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}"
            )
        return parse_whoami(f"{proc.stdout}\n{proc.stderr}")

    def list_sessions(self, *, timeout: float = 30.0) -> list[str]:
        """Run ``colab sessions`` and return active session lines."""
        try:
            proc = self._run_colab("sessions", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ColabBridgeError("colab sessions timed out") from exc
        if proc.returncode != 0:
            raise ColabBridgeError(
                f"colab sessions failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}"
            )
        return parse_sessions(f"{proc.stdout}\n{proc.stderr}")

    def usage(self, *, timeout: float = 30.0) -> UsageInfo:
        """Run ``colab usage`` and return parsed CU telemetry."""
        try:
            proc = self._run_colab("usage", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ColabBridgeError("colab usage timed out") from exc
        if proc.returncode != 0:
            raise ColabBridgeError(
                f"colab usage failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}"
            )
        return parse_usage(f"{proc.stdout}\n{proc.stderr}")

    def session_status(self, session_name: str, *, timeout: float = 30.0) -> str:
        """Run ``colab status -s <session>`` and return combined output."""
        _validate_session_name(session_name)
        try:
            proc = self._run_colab("status", "-s", session_name, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ProvisionError(f"colab status -s {session_name} timed out") from exc
        if proc.returncode != 0:
            raise ProvisionError(
                f"colab status failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}"
            )
        return f"{proc.stdout}\n{proc.stderr}".strip()

    def stop_session(self, session_name: str, *, timeout: float = 60.0) -> None:
        """Stop a specific Colab session via ``colab stop -s <session>``."""
        _validate_session_name(session_name)
        try:
            proc = self._run_colab("stop", "-s", session_name, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise TeardownError(f"colab stop -s {session_name} timed out") from exc
        if proc.returncode != 0:
            raise TeardownError(
                f"colab stop -s {session_name} failed ({proc.returncode}): "
                f"{(proc.stderr or proc.stdout).strip()}"
            )

    def stop_all_sessions(self, *, timeout: float = 60.0) -> None:
        """Stop all active Colab sessions via ``colab stop --all``."""
        try:
            proc = self._run_colab("stop", "--all", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise TeardownError("colab stop --all timed out") from exc
        if proc.returncode != 0:
            raise TeardownError(
                f"colab stop --all failed ({proc.returncode}): "
                f"{(proc.stderr or proc.stdout).strip()}"
            )

    def verify_zero_active(self, *, timeout: float = 30.0) -> tuple[bool, list[str], UsageInfo | None]:
        """Verify both ``colab sessions`` is empty and ``Active assignments: 0``."""
        sessions_after = self.list_sessions(timeout=timeout)
        usage_after = self.usage(timeout=timeout)
        zero_active = len(sessions_after) == 0 and usage_after.active_assignments == 0
        return zero_active, sessions_after, usage_after

    def preflight(self) -> tuple[str, WhoamiInfo, UsageInfo]:
        """Run all fail-closed preflight gates BEFORE ``colab new`` is allowed."""
        expected_email, identity, usage_before, _reused = self._preflight_with_reuse(
            reuse_session_name=None
        )
        return expected_email, identity, usage_before

    def _preflight_with_reuse(
        self, *, reuse_session_name: str | None = None
    ) -> tuple[str, WhoamiInfo, UsageInfo, bool]:
        """Run fail-closed auth/orphan preflight, optionally allowing reuse of one named session."""
        expected_email = self.resolve_allowed_email()
        identity = self.whoami()

        if identity.auth_provider.lower() != "oauth2":
            raise PreflightError(
                f"Rejected auth provider {identity.auth_provider!r}; only 'oauth2' is permitted."
            )
        if identity.email.lower() != expected_email.lower():
            raise PreflightError(
                f"Colab account mismatch: active={identity.email!r}, "
                f"allowed={expected_email!r}."
            )

        active_sessions = self.list_sessions()
        if reuse_session_name is None:
            if active_sessions:
                raise PreflightError(
                    f"Orphan Colab session(s) already active before provision: {active_sessions!r}"
                )
            usage_before = self.usage()
            if usage_before.active_assignments != 0:
                raise PreflightError(
                    f"Orphan active assignments ({usage_before.active_assignments}) detected before provision."
                )
            return expected_email, identity, usage_before, False

        if active_sessions:
            matching = [
                ln for ln in active_sessions if _line_matches_session(ln, reuse_session_name)
            ]
            unrelated = [
                ln for ln in active_sessions if not _line_matches_session(ln, reuse_session_name)
            ]
            if unrelated:
                raise PreflightError(
                    f"Orphan Colab session(s) unrelated to {reuse_session_name!r} active: {unrelated!r}"
                )
            usage_before = self.usage()
            if usage_before.active_assignments > len(matching):
                raise PreflightError(
                    f"Orphan active assignments ({usage_before.active_assignments}) detected "
                    f"while reusing {reuse_session_name!r}."
                )
            return expected_email, identity, usage_before, True

        usage_before = self.usage()
        if usage_before.active_assignments != 0:
            raise PreflightError(
                f"Orphan active assignments ({usage_before.active_assignments}) detected before provision."
            )
        return expected_email, identity, usage_before, False

    def cleanup_orphans(self, lockfile_or_all: Path | str | None = None) -> dict[str, Any]:
        """Clean up orphaned Colab sessions via a lockfile or ``colab stop --all``.

        If ``lockfile_or_all`` is ``"all"`` or ``None``, invokes ``colab stop --all``.
        Otherwise reads the JSON lockfile at ``lockfile_or_all``, calls
        ``colab stop -s <session_name>``, verifies zero active runtimes, and updates
        the lockfile receipt.
        """
        if lockfile_or_all is None or (
            isinstance(lockfile_or_all, str) and lockfile_or_all.strip().lower() == "all"
        ):
            self.stop_all_sessions()
            zero_active, sessions_after, usage_after = self.verify_zero_active()
            if not zero_active:
                raise TeardownError(
                    f"Orphan cleanup --all left active sessions={sessions_after!r} "
                    f"or assignments={usage_after}"
                )
            return {
                "mode": "all",
                "stopped_at_utc": _utc_now_iso(),
                "verified_zero_active": True,
                "usage_after": usage_after.to_dict() if usage_after else None,
            }

        lockfile = Path(lockfile_or_all)
        if not lockfile.is_file():
            raise ColabBridgeError(f"Lockfile does not exist: {lockfile}")
        try:
            data = json.loads(lockfile.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ColabBridgeError(f"Invalid lockfile JSON at {lockfile}: {exc}") from exc

        session_name = data.get("session_name")
        if not isinstance(session_name, str) or not session_name.strip():
            raise ColabBridgeError(f"Lockfile {lockfile} missing 'session_name'")

        self.stop_session(session_name)
        zero_active, sessions_after, usage_after = self.verify_zero_active()
        data["stopped_at_utc"] = _utc_now_iso()
        data["verified_zero_active"] = zero_active
        data["usage_after"] = usage_after.to_dict() if usage_after else None
        data["status"] = "stopped_orphan" if zero_active else "stop_unverified"
        _atomic_write_json(lockfile, data)

        if not zero_active:
            raise TeardownError(
                f"Orphan cleanup for {session_name!r} left active sessions={sessions_after!r} "
                f"or assignments={usage_after}"
            )
        return {
            "mode": "lockfile",
            "session_name": session_name,
            "lockfile_path": str(lockfile),
            "stopped_at_utc": data["stopped_at_utc"],
            "verified_zero_active": True,
            "usage_after": data["usage_after"],
        }

    @contextmanager
    def session(
        self,
        *,
        session_name: str | None = None,
        gpu: str = "T4",
        min_vram_mb: int = 0,
        max_wall_time_sec: float = 600.0,
        lockfile_path: Path | str | None = None,
        provision_timeout_sec: float = 180.0,
        provision_retries: int = 2,
        provision_retry_delay_sec: float = 10.0,
        probe_timeout_sec: float = 60.0,
        probe_retries: int = 5,
        probe_retry_delay_sec: float = 4.0,
        keep_warm: bool = False,
        reuse_existing: bool = False,
        idle_timeout_sec: int = DEFAULT_IDLE_TIMEOUT_SEC,
        warm_state_path: Path | str | None = None,
        spawn_watchdog: bool = True,
    ) -> Iterator[ColabSession]:
        """Provision (or reuse) a Colab session behind fail-closed preflight and guaranteed teardown."""
        if gpu not in ALLOWED_GPUS:
            raise PreflightError(
                f"Unsupported GPU {gpu!r}; allowed values: {sorted(ALLOWED_GPUS)}"
            )
        if min_vram_mb < 0:
            raise PreflightError(f"min_vram_mb must be >= 0, got {min_vram_mb}")
        if max_wall_time_sec <= 0:
            raise PreflightError(f"max_wall_time_sec must be > 0, got {max_wall_time_sec}")
        if probe_retries < 1:
            raise PreflightError(f"probe_retries must be >= 1, got {probe_retries}")
        if probe_retry_delay_sec < 0:
            raise PreflightError(
                f"probe_retry_delay_sec must be >= 0, got {probe_retry_delay_sec}"
            )
        if provision_retries < 1:
            raise PreflightError(
                f"provision_retries must be >= 1, got {provision_retries}"
            )
        if provision_retry_delay_sec < 0:
            raise PreflightError(
                f"provision_retry_delay_sec must be >= 0, got {provision_retry_delay_sec}"
            )
        if idle_timeout_sec <= 0:
            raise PreflightError(f"idle_timeout_sec must be > 0, got {idle_timeout_sec}")

        resolved_session = (
            _validate_session_name(session_name)
            if session_name is not None
            else f"hansei-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{os.getpid()}"
        )
        resolved_lockfile = (
            Path(lockfile_path) if lockfile_path is not None else self.default_lockfile_path
        )
        resolved_warm_state = (
            Path(warm_state_path) if warm_state_path is not None else DEFAULT_WARM_STATE_PATH
        )

        # (a) & (b) & (c): Fail-closed preflight BEFORE `colab new`
        if reuse_existing:
            expected_email, identity, usage_before, reused_session = self._preflight_with_reuse(
                reuse_session_name=resolved_session
            )
        else:
            expected_email, identity, usage_before = self.preflight()
            reused_session = False

        # Provision runtime unless reusing an existing matching warm session
        start_mono = time.monotonic()
        started_at_utc = _utc_now_iso()
        if not reused_session:
            proc: subprocess.CompletedProcess[str] | None = None
            for attempt in range(1, provision_retries + 1):
                start_mono = time.monotonic()
                started_at_utc = _utc_now_iso()
                try:
                    proc = self._run_colab(
                        "new", "-s", resolved_session, "--gpu", gpu, timeout=provision_timeout_sec
                    )
                except subprocess.TimeoutExpired as exc:
                    # Best-effort stop in case server created the runtime before CLI timed out.
                    try:
                        self.stop_session(resolved_session, timeout=60.0)
                    except ColabBridgeError:
                        pass
                    raise ProvisionError(f"colab new timed out for session {resolved_session!r}") from exc

                if proc.returncode == 0:
                    break
                err_text = (proc.stderr or proc.stdout).strip()
                is_transient_503 = "503" in err_text or "temporarily unavailable" in err_text.lower()
                if is_transient_503 and attempt < provision_retries:
                    if provision_retry_delay_sec > 0:
                        time.sleep(provision_retry_delay_sec)
                    continue
                raise ProvisionError(
                    f"colab new failed ({proc.returncode}) for {resolved_session!r} "
                    f"after {attempt} attempt(s): {err_text}"
                )

        # (d) Crash-recovery lockfile written immediately upon provision/reuse
        lock_data: dict[str, Any] = {
            "session_name": resolved_session,
            "gpu": gpu,
            "allowed_email": expected_email,
            "auth_provider": identity.auth_provider,
            "started_at_utc": started_at_utc,
            "stopped_at_utc": None,
            "duration_sec": None,
            "status": "active",
            "verified_zero_active": False,
            "reused_session": reused_session,
            "kept_warm": False,
            "gpu_name": None,
            "gpu_vram_mb": None,
            "usage_before": usage_before.to_dict(),
            "usage_after": None,
            "error": None,
        }
        if keep_warm:
            lock_data["idle_timeout_sec"] = int(idle_timeout_sec)
        _atomic_write_json(resolved_lockfile, redact_for_artifact(lock_data))

        existing_warm = _read_warm_state(resolved_warm_state) if keep_warm else None
        existing_watchdog_pid = (
            existing_warm.get("watchdog_pid")
            if isinstance(existing_warm, dict) and existing_warm.get("session_name") == resolved_session
            else None
        )
        existing_started_at = (
            existing_warm.get("started_at_utc")
            if isinstance(existing_warm, dict) and existing_warm.get("session_name") == resolved_session
            else None
        )
        warm_state: dict[str, Any] | None = None
        if keep_warm:
            warm_state = {
                "session_name": resolved_session,
                "gpu": gpu,
                "gpu_name": None,
                "gpu_vram_mb": None,
                "busy": True,
                "started_at_utc": existing_started_at or started_at_utc,
                "last_activity_utc": _utc_now_iso(),
                "idle_timeout_sec": int(idle_timeout_sec),
                "watchdog_pid": existing_watchdog_pid,
            }
            _atomic_write_json(resolved_warm_state, redact_for_artifact(warm_state))

        active_session = ColabSession(
            bridge=self,
            session_name=resolved_session,
            gpu=gpu,
            deadline_mono=start_mono + max_wall_time_sec,
            lockfile_path=resolved_lockfile,
            lock_data=lock_data,
        )

        primary_error: BaseException | None = None
        gpu_probe_passed = False
        try:
            # (e) nvidia-smi GPU + VRAM fail-fast gate (bounded retry on cold-start race)
            gpu_info = active_session.probe_gpu(
                min_vram_mb=min_vram_mb,
                timeout_sec=probe_timeout_sec,
                probe_retries=probe_retries,
                probe_retry_delay_sec=probe_retry_delay_sec,
            )
            gpu_probe_passed = True
            lock_data["gpu_name"] = gpu_info.gpu_name
            lock_data["gpu_vram_mb"] = gpu_info.gpu_vram_mb
            _atomic_write_json(resolved_lockfile, redact_for_artifact(lock_data))
            if warm_state is not None:
                warm_state["gpu_name"] = gpu_info.gpu_name
                warm_state["gpu_vram_mb"] = gpu_info.gpu_vram_mb
                warm_state["last_activity_utc"] = _utc_now_iso()
                _atomic_write_json(resolved_warm_state, redact_for_artifact(warm_state))
            yield active_session
        except BaseException as exc:
            primary_error = exc
            raise
        finally:
            should_keep_warm = bool(keep_warm and gpu_probe_passed)
            if should_keep_warm:
                usage_after: UsageInfo | None = None
                try:
                    usage_after = self.usage(timeout=30.0)
                except BaseException:
                    pass

                duration_sec = round(time.monotonic() - start_mono, 3)
                if active_session.gpu_info is not None:
                    lock_data["gpu_name"] = active_session.gpu_info.gpu_name
                    lock_data["gpu_vram_mb"] = active_session.gpu_info.gpu_vram_mb
                lock_data["stopped_at_utc"] = None
                lock_data["duration_sec"] = duration_sec
                lock_data["verified_zero_active"] = False
                lock_data["kept_warm"] = True
                lock_data["idle_timeout_sec"] = int(idle_timeout_sec)
                lock_data["usage_after"] = usage_after.to_dict() if usage_after else None
                lock_data["status"] = "kept_warm"
                if primary_error is not None:
                    lock_data["error"] = f"{type(primary_error).__name__}: {primary_error}"

                _atomic_write_json(resolved_lockfile, redact_for_artifact(lock_data))

                if warm_state is not None:
                    warm_state["busy"] = False
                    warm_state["last_activity_utc"] = _utc_now_iso()
                    warm_state["idle_timeout_sec"] = int(idle_timeout_sec)
                    if active_session.gpu_info is not None:
                        warm_state["gpu_name"] = active_session.gpu_info.gpu_name
                        warm_state["gpu_vram_mb"] = active_session.gpu_info.gpu_vram_mb
                    _atomic_write_json(resolved_warm_state, redact_for_artifact(warm_state))

                    if spawn_watchdog and not is_pid_alive(warm_state.get("watchdog_pid")):
                        new_pid = spawn_idle_watchdog(resolved_warm_state)
                        warm_state["watchdog_pid"] = new_pid
                        _atomic_write_json(resolved_warm_state, redact_for_artifact(warm_state))
            else:
                stop_error: str | None = None
                verified_zero_active = False
                usage_after = None
                sessions_after: list[str] = []

                try:
                    self.stop_session(resolved_session, timeout=60.0)
                    verified_zero_active, sessions_after, usage_after = self.verify_zero_active(
                        timeout=30.0
                    )
                except BaseException as teardown_exc:
                    stop_error = str(teardown_exc)
                    # Best-effort usage capture even if stop/verify threw
                    if usage_after is None:
                        try:
                            usage_after = self.usage(timeout=30.0)
                        except BaseException:
                            pass

                if keep_warm:
                    resolved_warm_state.unlink(missing_ok=True)

                duration_sec = round(time.monotonic() - start_mono, 3)
                if active_session.gpu_info is not None:
                    lock_data["gpu_name"] = active_session.gpu_info.gpu_name
                    lock_data["gpu_vram_mb"] = active_session.gpu_info.gpu_vram_mb
                lock_data["stopped_at_utc"] = _utc_now_iso()
                lock_data["duration_sec"] = duration_sec
                lock_data["verified_zero_active"] = verified_zero_active
                lock_data["kept_warm"] = False
                lock_data["usage_after"] = usage_after.to_dict() if usage_after else None

                if primary_error is not None:
                    lock_data["error"] = f"{type(primary_error).__name__}: {primary_error}"
                    lock_data["status"] = (
                        "stopped_with_error" if verified_zero_active else "stop_unverified"
                    )
                elif stop_error is not None or not verified_zero_active:
                    lock_data["error"] = stop_error or (
                        f"Post-stop verification failed: sessions={sessions_after!r}, "
                        f"usage_after={usage_after}"
                    )
                    lock_data["status"] = "stop_unverified"
                else:
                    lock_data["status"] = "stopped"

                _atomic_write_json(resolved_lockfile, redact_for_artifact(lock_data))

                if primary_error is None and not verified_zero_active:
                    raise TeardownError(
                        lock_data["error"] or "Failed to verify zero active Colab runtimes after stop"
                    )


class ColabSession:
    """Handle for an active provisioned Colab session inside ``ColabBridge.session``."""

    def __init__(
        self,
        *,
        bridge: ColabBridge,
        session_name: str,
        gpu: str,
        deadline_mono: float,
        lockfile_path: Path,
        lock_data: dict[str, Any],
    ) -> None:
        self._bridge = bridge
        self.session_name = session_name
        self.gpu = gpu
        self._deadline_mono = deadline_mono
        self.lockfile_path = lockfile_path
        self.lock_data = lock_data
        self.gpu_info: GpuInfo | None = None

    def _remaining_wall_sec(self) -> float:
        remaining = self._deadline_mono - time.monotonic()
        if remaining <= 0:
            raise RemoteExecutionError(
                f"Hard wall-clock timeout exceeded for session {self.session_name!r}",
                timed_out=True,
            )
        return remaining

    def _bounded_timeout(self, requested_sec: float | None) -> float:
        remaining = self._remaining_wall_sec()
        if requested_sec is None:
            return remaining
        return max(0.1, min(float(requested_sec), remaining))

    def upload(
        self,
        local_path: Path | str,
        remote_path: str,
        *,
        timeout_sec: float = 120.0,
    ) -> None:
        """Upload a single local file to ``remote_path`` on the Colab session."""
        src = Path(local_path)
        if not src.is_file():
            raise ColabBridgeError(f"Local upload file does not exist: {src}")
        _validate_remote_path(remote_path)

        wsl_local = self._bridge.to_wsl_path(src)
        hard_timeout = self._bounded_timeout(timeout_sec)
        try:
            proc = self._bridge._run_colab(
                "upload", "-s", self.session_name, wsl_local, remote_path, timeout=hard_timeout
            )
        except subprocess.TimeoutExpired as exc:
            raise RemoteExecutionError(
                f"colab upload timed out for {src} -> {remote_path}", timed_out=True
            ) from exc
        if proc.returncode != 0:
            raise RemoteExecutionError(
                f"colab upload failed ({proc.returncode}) for {src} -> {remote_path}: "
                f"{(proc.stderr or proc.stdout).strip()}",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )

    def download(
        self,
        remote_path: str,
        local_path: Path | str,
        *,
        timeout_sec: float = 120.0,
    ) -> Path:
        """Download a single remote file from Colab to ``local_path``."""
        _validate_remote_path(remote_path)
        dst = Path(local_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        wsl_local = self._bridge.to_wsl_path(dst)
        hard_timeout = self._bounded_timeout(timeout_sec)
        try:
            proc = self._bridge._run_colab(
                "download", "-s", self.session_name, remote_path, wsl_local, timeout=hard_timeout
            )
        except subprocess.TimeoutExpired as exc:
            raise RemoteExecutionError(
                f"colab download timed out for {remote_path} -> {dst}", timed_out=True
            ) from exc
        if proc.returncode != 0:
            raise RemoteExecutionError(
                f"colab download failed ({proc.returncode}) for {remote_path} -> {dst}: "
                f"{(proc.stderr or proc.stdout).strip()}",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        if not dst.is_file():
            raise RemoteExecutionError(
                f"colab download exited 0 but local file missing: {dst}",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        return dst

    def upload_bundle(
        self,
        files: Sequence[tuple[Path | str, str]],
        remote_tar_path: str,
        *,
        timeout_sec: float = 120.0,
    ) -> None:
        """Pack multiple local files into one tar.gz archive and upload in a single call."""
        _validate_remote_path(remote_tar_path)
        with tempfile.TemporaryDirectory(prefix="hansei_upload_bundle_") as tmpdir:
            tar_path = Path(tmpdir) / "bundle.tar.gz"
            with tarfile.open(tar_path, "w:gz") as tf:
                for local_file, arcname in files:
                    src = Path(local_file)
                    if not src.is_file():
                        raise ColabBridgeError(f"Local bundle upload file does not exist: {src}")
                    raw_arc = str(arcname)
                    if (
                        not raw_arc.strip()
                        or raw_arc.startswith(("/", "\\"))
                        or Path(raw_arc).is_absolute()
                        or re.match(r"^[A-Za-z]:", raw_arc)
                    ):
                        raise ColabBridgeError(f"Invalid absolute or empty archive member name: {arcname!r}")
                    clean_arc = raw_arc.replace("\\", "/")
                    if ".." in Path(clean_arc).parts:
                        raise ColabBridgeError(f"Invalid archive member name: {arcname!r}")
                    tf.add(src, arcname=clean_arc)
            self.upload(tar_path, remote_tar_path, timeout_sec=timeout_sec)

    def download_bundle(
        self,
        remote_tar_path: str,
        local_out_dir: Path | str,
        *,
        timeout_sec: float = 120.0,
    ) -> list[Path]:
        """Download one remote tar.gz archive and safely extract all files into ``local_out_dir``."""
        _validate_remote_path(remote_tar_path)
        out_dir = Path(local_out_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        extracted: list[Path] = []
        with tempfile.TemporaryDirectory(prefix="hansei_download_bundle_") as tmpdir:
            tar_path = Path(tmpdir) / "out_bundle.tar.gz"
            self.download(remote_tar_path, tar_path, timeout_sec=timeout_sec)
            with tarfile.open(tar_path, "r:gz") as tf:
                for member in tf.getmembers():
                    if not member.isfile():
                        continue
                    rel = Path(member.name)
                    if rel.is_absolute() or ".." in rel.parts:
                        raise RemoteExecutionError(
                            f"Rejected unsafe archive member path in download bundle: {member.name!r}"
                        )
                    target = (out_dir / rel).resolve()
                    if out_dir not in target.parents and target != out_dir:
                        raise RemoteExecutionError(
                            f"Archive member escapes target directory: {member.name!r}"
                        )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    src_f = tf.extractfile(member)
                    if src_f is not None:
                        with src_f:
                            target.write_bytes(src_f.read())
                        extracted.append(target)
        return extracted

    def exec_file(
        self,
        local_script_path: Path | str,
        *,
        inactivity_timeout: float = 120.0,
        wall_timeout: float | None = None,
        startup_timeout: float | None = 60.0,
        require_sentinel: bool = True,
        sentinel: str = COMPLETION_SENTINEL,
    ) -> ExecResult:
        """Execute a local ``.py`` script on the remote Colab Jupyter kernel."""
        script = Path(local_script_path)
        if not script.is_file():
            raise ColabBridgeError(f"Remote execution script not found: {script}")
        _check_script_policy(script)

        wsl_script = self._bridge.to_wsl_path(script)
        hard_timeout = self._bounded_timeout(wall_timeout)
        argv = self._bridge._colab_argv(
            "exec",
            "-s",
            self.session_name,
            "--file",
            wsl_script,
            "--timeout",
            str(float(inactivity_timeout)),
        )
        try:
            if self._bridge._command_runner is None and startup_timeout is not None:
                proc = _run_with_startup_heartbeat(
                    argv,
                    startup_timeout=min(float(startup_timeout), hard_timeout),
                    wall_timeout=hard_timeout,
                )
            else:
                proc = self._bridge._run_subprocess(argv, timeout=hard_timeout)
        except subprocess.TimeoutExpired as exc:
            raise RemoteExecutionError(
                f"colab exec timed out after {hard_timeout:.1f}s for {script.name}",
                stdout=str(exc.stdout or ""),
                stderr=str(exc.stderr or ""),
                timed_out=True,
            ) from exc

        failure_reason = _detect_remote_failure(
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            require_sentinel=require_sentinel,
            sentinel=sentinel,
        )
        if failure_reason is not None:
            raise RemoteExecutionError(
                failure_reason,
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        return ExecResult(
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            argv=tuple(argv),
        )

    def ensure_remote_dir(self, remote_dir: str, *, timeout_sec: float = 60.0) -> None:
        """Ensure a directory exists on the remote Colab filesystem."""
        _validate_remote_path(remote_dir)
        with tempfile.TemporaryDirectory(prefix="hansei_mkdir_") as tmpdir:
            script = Path(tmpdir) / "ensure_dir.py"
            script.write_text(
                "\n".join(
                    [
                        "import os",
                        f"os.makedirs({remote_dir!r}, exist_ok=True)",
                        f"print({COMPLETION_SENTINEL!r})",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            self.exec_file(script, inactivity_timeout=timeout_sec, wall_timeout=timeout_sec)

    def probe_gpu(
        self,
        *,
        min_vram_mb: int = 0,
        timeout_sec: float = 60.0,
        probe_retries: int = 5,
        probe_retry_delay_sec: float = 4.0,
    ) -> GpuInfo:
        """Run ``nvidia-smi`` on the remote GPU and fail fast if below ``min_vram_mb``."""
        if probe_retries < 1:
            raise PreflightError(f"probe_retries must be >= 1, got {probe_retries}")
        if probe_retry_delay_sec < 0:
            raise PreflightError(
                f"probe_retry_delay_sec must be >= 0, got {probe_retry_delay_sec}"
            )
        probe_code = "\n".join(
            [
                "import json",
                "import subprocess",
                "proc = subprocess.run(",
                "    ['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader,nounits'],",
                "    capture_output=True,",
                "    text=True,",
                "    check=True,",
                ")",
                "lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]",
                "if not lines:",
                "    raise RuntimeError('nvidia-smi returned no GPU lines')",
                "name, mem_mb = [p.strip() for p in lines[0].split(',', 1)]",
                f"print({GPU_PROBE_PREFIX!r} + json.dumps({{'gpu_name': name, 'gpu_vram_mb': int(float(mem_mb))}}))",
                f"print({COMPLETION_SENTINEL!r})",
            ]
        )
        res: ExecResult | None = None
        with tempfile.TemporaryDirectory(prefix="hansei_gpu_probe_") as tmpdir:
            probe_path = Path(tmpdir) / "gpu_probe.py"
            probe_path.write_text(probe_code + "\n", encoding="utf-8")
            for attempt in range(1, probe_retries + 1):
                try:
                    res = self.exec_file(
                        probe_path,
                        inactivity_timeout=timeout_sec,
                        wall_timeout=timeout_sec,
                        require_sentinel=True,
                    )
                    break
                except RemoteExecutionError as exc:
                    if attempt >= probe_retries:
                        raise InsufficientVRAMError(
                            f"nvidia-smi GPU probe failed on session {self.session_name!r} "
                            f"after {probe_retries} attempt(s): {exc}"
                        ) from exc
                    if probe_retry_delay_sec > 0:
                        remaining = self._remaining_wall_sec()
                        time.sleep(min(float(probe_retry_delay_sec), remaining))

        assert res is not None

        combined = _strip_ansi(f"{res.stdout}\n{res.stderr}")
        gpu_payload: dict[str, Any] | None = None
        for line in combined.splitlines():
            if GPU_PROBE_PREFIX in line:
                raw_json = line.split(GPU_PROBE_PREFIX, 1)[1].strip()
                try:
                    gpu_payload = json.loads(raw_json)
                    break
                except json.JSONDecodeError as exc:
                    raise InsufficientVRAMError(
                        f"Invalid GPU probe JSON {raw_json!r}: {exc}"
                    ) from exc

        if not gpu_payload or "gpu_name" not in gpu_payload or "gpu_vram_mb" not in gpu_payload:
            raise InsufficientVRAMError(
                f"GPU probe output missing {GPU_PROBE_PREFIX} telemetry: {combined!r}"
            )

        gpu_info = GpuInfo(
            gpu_name=str(gpu_payload["gpu_name"]),
            gpu_vram_mb=int(gpu_payload["gpu_vram_mb"]),
        )
        self.gpu_info = gpu_info
        if gpu_info.gpu_vram_mb < min_vram_mb:
            raise InsufficientVRAMError(
                f"GPU {gpu_info.gpu_name!r} has {gpu_info.gpu_vram_mb} MiB VRAM, "
                f"below required minimum {min_vram_mb} MiB"
            )
        return gpu_info


def cleanup_orphans(
    lockfile_or_all: Path | str | None = None,
    *,
    allowed_email: str | None = None,
) -> dict[str, Any]:
    """Convenience module-level wrapper for ``ColabBridge.cleanup_orphans``."""
    bridge = ColabBridge(allowed_email=allowed_email)
    return bridge.cleanup_orphans(lockfile_or_all)


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hansei fail-closed Colab bridge CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    pre = sub.add_parser("preflight", help="Run fail-closed auth & orphan preflight")
    pre.add_argument("--allowed-email", default=None)

    cln = sub.add_parser("cleanup-orphans", help="Stop orphaned sessions")
    group = cln.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="Stop all active Colab sessions")
    group.add_argument("--lockfile", type=Path, help="Path to colab_session.json")

    args = parser.parse_args(argv)
    if args.command == "preflight":
        bridge = ColabBridge(allowed_email=args.allowed_email)
        email, identity, usage = bridge.preflight()
        print(
            json.dumps(
                {
                    "status": "ok",
                    "allowed_email": email,
                    "auth_provider": identity.auth_provider,
                    "usage": usage.to_dict(),
                },
                indent=2,
            )
        )
        return 0

    if args.command == "cleanup-orphans":
        target: Path | str = "all" if args.all else args.lockfile
        receipt = cleanup_orphans(target)
        print(json.dumps(receipt, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(_main())
