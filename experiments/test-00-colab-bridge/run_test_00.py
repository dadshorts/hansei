"""Live Connection Test 0 runner (Green 0.1, Red 0.2, Red 0.3) for Hansei Colab bridge."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.colab_bridge import (  # noqa: E402
    COLAB_BIN,
    COMPLETION_SENTINEL,
    ColabBridge,
    PreflightError,
    RemoteExecutionError,
    redact_for_artifact,
)

DEFAULT_ALLOWED_EMAIL = os.environ.get("HANSEI_ALLOWED_COLAB_EMAIL", "")
DEFAULT_GPU = "T4"
MIN_T4_VRAM_MB = 12000
EXPECTED_SEED = 20261216
RED_0_2_WRONG_EMAIL = "wrong-work-account@example.com"
RED_0_3_CRASH_MARKER = "HANSEI_PLANTED_CRASH_0_3"

GREEN_WORKER_CODE = f'''"""Green 0.1 remote smoke worker."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

os.makedirs("/content/hansei_job/out", exist_ok=True)

smi = subprocess.run(
    ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
    capture_output=True,
    text=True,
    check=True,
)
lines = [ln.strip() for ln in smi.stdout.splitlines() if ln.strip()]
if not lines:
    raise RuntimeError("nvidia-smi returned no GPU lines")
gpu_name, mem_mb_raw = [part.strip() for part in lines[0].split(",", 1)]
gpu_vram_mb = int(float(mem_mb_raw))

payload_path = Path("/content/hansei_job/payload.json")
payload_bytes = payload_path.read_bytes()
payload_sha256 = hashlib.sha256(payload_bytes).hexdigest()
payload = json.loads(payload_bytes.decode("utf-8"))

out_doc = {{
    "seed": payload["seed"],
    "test": payload["test"],
    "gpu_name": gpu_name,
    "gpu_vram_mb": gpu_vram_mb,
    "payload_sha256": payload_sha256,
    "status": "ok",
}}
out_path = Path("/content/hansei_job/out/smoke_out.json")
out_path.write_text(json.dumps(out_doc, indent=2, sort_keys=True) + "\\n", encoding="utf-8")
print(json.dumps(out_doc))
print({COMPLETION_SENTINEL!r})
'''

RED_0_3_WORKER_CODE = f'''"""Red 0.3 intentional remote crash worker."""
raise RuntimeError({RED_0_3_CRASH_MARKER!r})
'''


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    sanitized = redact_for_artifact(data)
    path.write_text(json.dumps(sanitized, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def run_green_0_1(
    *,
    run_dir: Path,
    allowed_email: str,
    gpu: str,
    session_name: str,
) -> dict[str, Any]:
    """Run Green 0.1: upload payload -> nvidia-smi + sha256 worker -> download & verify -> stop."""
    work_dir = run_dir / "green_0_1"
    work_dir.mkdir(parents=True, exist_ok=True)

    payload_obj = {"seed": EXPECTED_SEED, "test": "green_0_1", "sha256_check": True}
    payload_path = work_dir / "payload.json"
    _write_json(payload_path, payload_obj)
    local_sha256 = hashlib.sha256(payload_path.read_bytes()).hexdigest()

    worker_path = work_dir / "green_0_1_worker.py"
    worker_path.write_text(GREEN_WORKER_CODE, encoding="utf-8")

    smoke_out_local = work_dir / "smoke_out.json"
    lockfile_path = run_dir / "green_0_1_colab_session.json"

    bridge = ColabBridge(allowed_email=allowed_email)
    started = time.monotonic()
    receipt: dict[str, Any] = {
        "test_id": "green_0_1",
        "passed": False,
        "allowed_email": allowed_email,
        "gpu_requested": gpu,
        "min_vram_mb": MIN_T4_VRAM_MB,
        "local_payload_sha256": local_sha256,
        "lockfile_path": str(lockfile_path),
    }

    try:
        with bridge.session(
            session_name=session_name,
            gpu=gpu,
            min_vram_mb=MIN_T4_VRAM_MB,
            max_wall_time_sec=600.0,
            lockfile_path=lockfile_path,
        ) as sess:
            sess.ensure_remote_dir("/content/hansei_job")
            sess.upload(payload_path, "/content/hansei_job/payload.json")
            exec_res = sess.exec_file(worker_path, inactivity_timeout=120.0)
            sess.download("/content/hansei_job/out/smoke_out.json", smoke_out_local)
            receipt["exec_stdout"] = exec_res.stdout
            receipt["exec_stderr"] = exec_res.stderr

        lock_data = json.loads(lockfile_path.read_text(encoding="utf-8"))
        smoke_out = json.loads(smoke_out_local.read_text(encoding="utf-8"))

        checks = {
            "seed_matches": smoke_out.get("seed") == EXPECTED_SEED,
            "status_ok": smoke_out.get("status") == "ok",
            "sha256_matches": smoke_out.get("payload_sha256") == local_sha256,
            "vram_meets_min": int(smoke_out.get("gpu_vram_mb", 0)) >= MIN_T4_VRAM_MB,
            "verified_zero_active": lock_data.get("verified_zero_active") is True,
        }
        receipt["checks"] = checks
        receipt["smoke_out"] = smoke_out
        receipt["lockfile"] = lock_data
        receipt["passed"] = all(checks.values())
    except Exception as exc:
        receipt["error"] = f"{type(exc).__name__}: {exc}"
        if lockfile_path.is_file():
            receipt["lockfile"] = json.loads(lockfile_path.read_text(encoding="utf-8"))
    finally:
        receipt["wall_duration_sec"] = round(time.monotonic() - started, 3)
        _write_json(run_dir / "green_0_1_receipt.json", receipt)
    return receipt


def run_red_0_2(*, run_dir: Path) -> dict[str, Any]:
    """Run Red 0.2: wrong allowed email must raise PreflightError before ``colab new``."""
    invoked_subcommands: list[str] = []

    def recording_runner(argv: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
        if len(argv) >= 6 and argv[4] == COLAB_BIN:
            invoked_subcommands.append(argv[5])
        return subprocess.run(argv, **kwargs)

    bridge = ColabBridge(
        allowed_email=RED_0_2_WRONG_EMAIL,
        command_runner=recording_runner,
    )
    started = time.monotonic()
    receipt: dict[str, Any] = {
        "test_id": "red_0_2",
        "passed": False,
        "wrong_allowed_email": RED_0_2_WRONG_EMAIL,
        "lockfile_path": str(run_dir / "red_0_2_colab_session.json"),
    }

    try:
        usage_before = bridge.usage()
        receipt["usage_before"] = usage_before.to_dict()

        preflight_aborted = False
        abort_error = ""
        try:
            with bridge.session(
                session_name="hansei-red-02-blocked",
                gpu=DEFAULT_GPU,
                min_vram_mb=MIN_T4_VRAM_MB,
                lockfile_path=run_dir / "red_0_2_colab_session.json",
            ):
                abort_error = "Unexpectedly entered session context with mismatched email"
        except PreflightError as exc:
            preflight_aborted = True
            abort_error = f"{type(exc).__name__}: {exc}"

        usage_after = bridge.usage()
        colab_new_called = "new" in invoked_subcommands
        cu_delta = round(usage_after.balance_cu - usage_before.balance_cu, 4)

        checks = {
            "preflight_error_raised": preflight_aborted,
            "colab_new_never_called": not colab_new_called,
            "zero_cu_delta": cu_delta == 0.0,
            "lockfile_not_created": not (run_dir / "red_0_2_colab_session.json").exists(),
        }
        receipt["invoked_subcommands"] = invoked_subcommands
        receipt["abort_error"] = abort_error
        receipt["usage_after"] = usage_after.to_dict()
        receipt["cu_delta"] = cu_delta
        receipt["checks"] = checks
        receipt["passed"] = all(checks.values())
    except Exception as exc:
        receipt["error"] = f"{type(exc).__name__}: {exc}"
        receipt["invoked_subcommands"] = invoked_subcommands
    finally:
        receipt["wall_duration_sec"] = round(time.monotonic() - started, 3)
        _write_json(run_dir / "red_0_2_receipt.json", receipt)
    return receipt


def run_red_0_3(
    *,
    run_dir: Path,
    allowed_email: str,
    gpu: str,
    session_name: str,
) -> dict[str, Any]:
    """Run Red 0.3: remote RuntimeError caught, stderr logged, finally stops & verifies 0 active."""
    work_dir = run_dir / "red_0_3"
    work_dir.mkdir(parents=True, exist_ok=True)
    crash_worker = work_dir / "red_0_3_crash_worker.py"
    crash_worker.write_text(RED_0_3_WORKER_CODE, encoding="utf-8")

    stderr_log_path = run_dir / "red_0_3_stderr.log"
    lockfile_path = run_dir / "colab_session.json"

    bridge = ColabBridge(allowed_email=allowed_email)
    started = time.monotonic()
    receipt: dict[str, Any] = {
        "test_id": "red_0_3",
        "passed": False,
        "allowed_email": allowed_email,
        "gpu_requested": gpu,
        "stderr_log_path": str(stderr_log_path),
        "lockfile_path": str(lockfile_path),
    }

    try:
        caught_remote_error = False
        captured_output = ""
        error_summary = ""
        try:
            with bridge.session(
                session_name=session_name,
                gpu=gpu,
                min_vram_mb=MIN_T4_VRAM_MB,
                max_wall_time_sec=600.0,
                lockfile_path=lockfile_path,
            ) as sess:
                sess.exec_file(crash_worker, inactivity_timeout=120.0)
        except RemoteExecutionError as exc:
            caught_remote_error = True
            error_summary = f"{type(exc).__name__}: {exc}"
            captured_output = (
                f"=== EXCEPTION ===\n{error_summary}\n"
                f"=== RETURNCODE ===\n{exc.returncode}\n"
                f"=== STDOUT ===\n{exc.stdout}\n"
                f"=== STDERR ===\n{exc.stderr}\n"
            )
            stderr_log_path.write_text(captured_output, encoding="utf-8")

        lock_data = (
            json.loads(lockfile_path.read_text(encoding="utf-8"))
            if lockfile_path.is_file()
            else {}
        )
        checks = {
            "caught_remote_execution_error": caught_remote_error,
            "crash_marker_captured": RED_0_3_CRASH_MARKER in captured_output,
            "stderr_log_written": stderr_log_path.is_file(),
            "verified_zero_active": lock_data.get("verified_zero_active") is True,
            "status_stopped_with_error": lock_data.get("status") == "stopped_with_error",
        }
        receipt["error_summary"] = error_summary
        receipt["checks"] = checks
        receipt["lockfile"] = lock_data
        receipt["passed"] = all(checks.values())
    except Exception as exc:
        receipt["error"] = f"{type(exc).__name__}: {exc}"
        if lockfile_path.is_file():
            receipt["lockfile"] = json.loads(lockfile_path.read_text(encoding="utf-8"))
    finally:
        receipt["wall_duration_sec"] = round(time.monotonic() - started, 3)
        _write_json(run_dir / "red_0_3_receipt.json", receipt)
    return receipt


def run_all(
    *,
    allowed_email: str,
    gpu: str,
    runs_root: Path,
    run_id: str,
    cooldown_sec: float = 15.0,
) -> tuple[bool, Path, dict[str, Any]]:
    """Run Green 0.1, Red 0.2, and Red 0.3 sequentially and write ``test_00_summary.json``."""
    run_dir = runs_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    suite_start_utc = _utc_now_iso()
    suite_start_mono = time.monotonic()

    telemetry_bridge = ColabBridge(allowed_email=allowed_email)
    usage_start = telemetry_bridge.usage()

    safe_run_id = re.sub(r"[^A-Za-z0-9_-]", "-", run_id.lower()).strip("-")[:32] or "run"

    green_receipt = run_green_0_1(
        run_dir=run_dir,
        allowed_email=allowed_email,
        gpu=gpu,
        session_name=f"hansei-t00-g01-{safe_run_id}",
    )
    red_02_receipt = run_red_0_2(run_dir=run_dir)
    if cooldown_sec > 0:
        time.sleep(cooldown_sec)
    red_03_receipt = run_red_0_3(
        run_dir=run_dir,
        allowed_email=allowed_email,
        gpu=gpu,
        session_name=f"hansei-t00-r03-{safe_run_id}",
    )

    usage_end = telemetry_bridge.usage()
    total_wall_sec = round(time.monotonic() - suite_start_mono, 3)

    overall_passed = bool(
        green_receipt.get("passed")
        and red_02_receipt.get("passed")
        and red_03_receipt.get("passed")
    )
    green_lock = green_receipt.get("lockfile", {})
    red03_lock = red_03_receipt.get("lockfile", {})

    summary: dict[str, Any] = {
        "run_id": run_id,
        "started_at_utc": suite_start_utc,
        "finished_at_utc": _utc_now_iso(),
        "allowed_email": allowed_email,
        "gpu_requested": gpu,
        "gpu_name": green_lock.get("gpu_name") or red03_lock.get("gpu_name"),
        "gpu_vram_mb": green_lock.get("gpu_vram_mb") or red03_lock.get("gpu_vram_mb"),
        "total_wall_duration_sec": total_wall_sec,
        "cu_balance_before": usage_start.balance_cu,
        "cu_balance_after": usage_end.balance_cu,
        "cu_delta": round(usage_end.balance_cu - usage_start.balance_cu, 4),
        "active_assignments_after": usage_end.active_assignments,
        "overall_passed": overall_passed,
        "tests": {
            "green_0_1": green_receipt,
            "red_0_2": red_02_receipt,
            "red_0_3": red_03_receipt,
        },
    }
    summary_path = run_dir / "test_00_summary.json"
    _write_json(summary_path, summary)
    return overall_passed, summary_path, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Hansei live Colab Connection Test 0")
    parser.add_argument(
        "--allowed-email",
        default=DEFAULT_ALLOWED_EMAIL,
        help=f"Allowed personal Google Colab email (default: {DEFAULT_ALLOWED_EMAIL})",
    )
    parser.add_argument(
        "--gpu",
        default=DEFAULT_GPU,
        help=f"Colab GPU tier to provision (default: {DEFAULT_GPU})",
    )
    parser.add_argument(
        "--runs-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "runs",
        help="Directory where per-run receipt folders are written",
    )
    parser.add_argument(
        "--run-id",
        default=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        help="Run identifier (default: UTC timestamp)",
    )
    parser.add_argument(
        "--cooldown-sec",
        type=float,
        default=15.0,
        help="Seconds to wait between consecutive Colab VM provisions (default: 15.0)",
    )
    args = parser.parse_args(argv)

    overall_passed, summary_path, summary = run_all(
        allowed_email=args.allowed_email,
        gpu=args.gpu,
        runs_root=args.runs_dir,
        run_id=args.run_id,
        cooldown_sec=args.cooldown_sec,
    )
    print(json.dumps({"overall_passed": overall_passed, "summary_path": str(summary_path), "cu_delta": summary["cu_delta"]}, indent=2))
    return 0 if overall_passed else 1


if __name__ == "__main__":
    sys.exit(main())
