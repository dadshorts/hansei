"""Offline unit and Red-guardrail tests for ``src.colab_bridge`` (0 CUs spent)."""

from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.colab_bridge import (
    COLAB_BIN,
    COMPLETION_SENTINEL,
    ENV_ALLOWED_EMAIL,
    GPU_PROBE_PREFIX,
    WSL_DISTRO,
    ColabBridge,
    ColabBridgeError,
    InsufficientVRAMError,
    PreflightError,
    ProvisionError,
    RemoteExecutionError,
    cleanup_orphans,
)

WHOAMI_OK = (
    "Auth provider: oauth2\n"
    "Email:         personal-account@example.com\n"
    "Audience:      test-audience\n"
    "Expires in:    59m\n"
)

USAGE_ZERO = (
    "Current balance: 1071.07 compute units\n"
    "Usage rate: 0.00/hr\n"
    "Active assignments: 0\n"
)

USAGE_ONE_ACTIVE = (
    "Current balance: 1070.90 compute units\n"
    "Usage rate: 1.96/hr\n"
    "Active assignments: 1\n"
)

SESSIONS_EMPTY = "[colab] No active sessions found on server.\n"


def _cp(argv: list[str], returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=argv, returncode=returncode, stdout=stdout, stderr=stderr)


class FakeRunner:
    """Deterministic subprocess mock that enforces ``shell=False`` and records all calls."""

    def __init__(
        self,
        *,
        whoami_out: str = WHOAMI_OK,
        sessions_seq: list[str] | None = None,
        usage_seq: list[str] | None = None,
        gpu_name: str = "Tesla T4",
        gpu_vram_mb: int = 15360,
        new_handler=None,
        exec_handler=None,
        probe_handler=None,
        download_handler=None,
    ) -> None:
        self.calls: list[tuple[list[str], dict]] = []
        self.whoami_out = whoami_out
        self.sessions_seq = list(sessions_seq) if sessions_seq is not None else [SESSIONS_EMPTY]
        self.usage_seq = list(usage_seq) if usage_seq is not None else [USAGE_ZERO]
        self.gpu_name = gpu_name
        self.gpu_vram_mb = gpu_vram_mb
        self.new_handler = new_handler
        self.exec_handler = exec_handler
        self.probe_handler = probe_handler
        self.download_handler = download_handler

    def colab_subcommands(self) -> list[str]:
        cmds: list[str] = []
        for argv, _ in self.calls:
            if len(argv) >= 6 and argv[4] == COLAB_BIN:
                cmds.append(argv[5])
        return cmds

    def __call__(self, argv: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
        if kwargs.get("shell") is not False:
            raise AssertionError(f"shell=False required, got kwargs={kwargs!r}")
        if argv[:4] != ["wsl", "-d", WSL_DISTRO, "--exec"]:
            raise AssertionError(f"Expected WSL --exec prefix, got argv={argv!r}")
        self.calls.append((list(argv), dict(kwargs)))

        if len(argv) >= 5:
            target = argv[4]
            if target == "wslpath" and len(argv) >= 7 and argv[5] == "-u":
                win_path = argv[6]
                normalized = win_path.replace("\\", "/")
                if len(normalized) >= 2 and normalized[1] == ":":
                    drive = normalized[0].lower()
                    normalized = f"/mnt/{drive}{normalized[2:]}"
                return _cp(argv, stdout=normalized + "\n")

        # Expected colab CLI shape: ["wsl", "-d", "Ubuntu-24.04", "--exec", COLAB_BIN, <subcmd>, ...]
        if len(argv) >= 6 and argv[4] == COLAB_BIN:
            subcmd = argv[5]
            if subcmd == "whoami":
                return _cp(argv, stdout=self.whoami_out)
            if subcmd == "sessions":
                out = self.sessions_seq.pop(0) if len(self.sessions_seq) > 1 else self.sessions_seq[0]
                return _cp(argv, stdout=out)
            if subcmd == "usage":
                out = self.usage_seq.pop(0) if len(self.usage_seq) > 1 else self.usage_seq[0]
                return _cp(argv, stdout=out)
            if subcmd == "new":
                if self.new_handler is not None:
                    return self.new_handler(argv)
                return _cp(argv, stdout="[colab] Session provisioned.\n")
            if subcmd == "stop":
                return _cp(argv, stdout="[colab] Session stopped.\n")
            if subcmd == "upload":
                return _cp(argv, stdout="[colab] Uploaded.\n")
            if subcmd == "download":
                if self.download_handler is not None:
                    return self.download_handler(argv)
                return _cp(argv, stdout="[colab] Downloaded.\n")
            if subcmd == "exec":
                file_idx = argv.index("--file") + 1
                wsl_script = argv[file_idx]
                if wsl_script.endswith("gpu_probe.py"):
                    if self.probe_handler is not None:
                        return self.probe_handler(argv)
                    payload = json.dumps(
                        {"gpu_name": self.gpu_name, "gpu_vram_mb": self.gpu_vram_mb}
                    )
                    return _cp(
                        argv,
                        stdout=f"{GPU_PROBE_PREFIX}{payload}\n{COMPLETION_SENTINEL}\n",
                    )
                if self.exec_handler is not None:
                    return self.exec_handler(argv)
                return _cp(argv, stdout=f"{COMPLETION_SENTINEL}\n")

        raise AssertionError(f"Unexpected subprocess argv: {argv!r}")


class TestColabBridgeGuardrails(unittest.TestCase):
    """Verify H2 fail-closed guardrails and Red-test scenarios offline."""

    def test_01_wrong_account_preflight_aborts_before_colab_new(self) -> None:
        runner = FakeRunner(whoami_out=WHOAMI_OK)
        bridge = ColabBridge(allowed_email="wrong-work-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile = Path(tmpdir) / "colab_session.json"
            with self.assertRaises(PreflightError) as ctx:
                with bridge.session(session_name="t-wrong-email", lockfile_path=lockfile):
                    self.fail("Context body must never run on account mismatch")

        self.assertIn("account mismatch", str(ctx.exception).lower())
        invoked = [argv[5] for argv, _ in runner.calls if len(argv) >= 6 and argv[4] == COLAB_BIN]
        self.assertIn("whoami", invoked)
        self.assertNotIn("new", invoked)
        self.assertFalse(lockfile.exists())

    def test_02_non_oauth2_auth_provider_aborts_before_colab_new(self) -> None:
        adc_whoami = (
            "Auth provider: adc\n"
            "Email:         personal-account@example.com\n"
            "Expires in:    59m\n"
        )
        runner = FakeRunner(whoami_out=adc_whoami)
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with self.assertRaises(PreflightError) as ctx:
            with bridge.session(session_name="t-adc"):
                self.fail("Context body must never run on non-oauth2 provider")

        self.assertIn("oauth2", str(ctx.exception).lower())
        invoked = [argv[5] for argv, _ in runner.calls if len(argv) >= 6 and argv[4] == COLAB_BIN]
        self.assertNotIn("new", invoked)

    def test_03_orphan_session_preflight_aborts_before_colab_new(self) -> None:
        runner_sess = FakeRunner(
            sessions_seq=["hansei-old-123  T4  running\n"],
            usage_seq=[USAGE_ZERO],
        )
        bridge_sess = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner_sess)
        with self.assertRaises(PreflightError) as ctx1:
            with bridge_sess.session(session_name="t-orphan-1"):
                self.fail("Context body must never run when orphan session exists")
        self.assertIn("orphan", str(ctx1.exception).lower())
        invoked1 = [argv[5] for argv, _ in runner_sess.calls if len(argv) >= 6 and argv[4] == COLAB_BIN]
        self.assertNotIn("new", invoked1)

        runner_assign = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY],
            usage_seq=[USAGE_ONE_ACTIVE],
        )
        bridge_assign = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner_assign)
        with self.assertRaises(PreflightError) as ctx2:
            with bridge_assign.session(session_name="t-orphan-2"):
                self.fail("Context body must never run when active assignments > 0")
        self.assertIn("active assignments", str(ctx2.exception).lower())
        invoked2 = [argv[5] for argv, _ in runner_assign.calls if len(argv) >= 6 and argv[4] == COLAB_BIN]
        self.assertNotIn("new", invoked2)

    def test_04_windows_path_with_spaces_wslpath_translation(self) -> None:
        runner = FakeRunner()
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        win_path = r"c:\Users\demo\Downloads\Work Files\hansei\experiments\test-00-colab-bridge\payload.json"
        wsl_path = bridge.to_wsl_path(win_path)

        self.assertEqual(
            wsl_path,
            "/mnt/c/Users/demo/Downloads/Work Files/hansei/experiments/test-00-colab-bridge/payload.json",
        )
        self.assertEqual(len(runner.calls), 1)
        argv, kwargs = runner.calls[0]
        self.assertEqual(argv, ["wsl", "-d", WSL_DISTRO, "--exec", "wslpath", "-u", win_path])
        self.assertIs(kwargs["shell"], False)

    def test_05_undersized_vram_fail_fast_triggers_colab_stop_and_verify(self) -> None:
        runner = FakeRunner(
            gpu_name="Small-GPU",
            gpu_vram_mb=4096,
            sessions_seq=[SESSIONS_EMPTY, SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO, USAGE_ZERO],
        )
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile = Path(tmpdir) / "colab_session.json"
            with self.assertRaises(InsufficientVRAMError) as ctx:
                with bridge.session(
                    session_name="t-low-vram",
                    gpu="T4",
                    min_vram_mb=12000,
                    lockfile_path=lockfile,
                ):
                    self.fail("Context body must not run when VRAM is below min_vram_mb")

            self.assertIn("4096", str(ctx.exception))
            lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertTrue(lock_data["verified_zero_active"])
            self.assertEqual(lock_data["gpu_name"], "Small-GPU")
            self.assertEqual(lock_data["gpu_vram_mb"], 4096)
            self.assertEqual(lock_data["status"], "stopped_with_error")

        invoked = [argv[5] for argv, _ in runner.calls if len(argv) >= 6 and argv[4] == COLAB_BIN]
        self.assertEqual(
            invoked,
            ["whoami", "sessions", "usage", "new", "exec", "stop", "sessions", "usage"],
        )

    def test_06_forced_mid_run_exception_triggers_stop_captures_traceback_and_lockfile(self) -> None:
        traceback_out = (
            "Traceback (most recent call last):\n"
            '  File "crash_worker.py", line 2, in <module>\n'
            '    raise RuntimeError("HANSEI_PLANTED_CRASH_0_3")\n'
            "RuntimeError: HANSEI_PLANTED_CRASH_0_3\n"
        )

        # Critical Colab CLI nuance: returncode=0 even though remote Jupyter printed a traceback!
        def crash_exec(argv: list[str]) -> subprocess.CompletedProcess[str]:
            return _cp(argv, returncode=0, stdout="", stderr=traceback_out)

        runner = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY, SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO, USAGE_ZERO],
            exec_handler=crash_exec,
        )
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            work_dir = Path(tmpdir) / "Work Files"
            work_dir.mkdir(parents=True)
            crash_script = work_dir / "crash_worker.py"
            crash_script.write_text('raise RuntimeError("HANSEI_PLANTED_CRASH_0_3")\n', encoding="utf-8")
            lockfile = work_dir / "colab_session.json"

            with self.assertRaises(RemoteExecutionError) as ctx:
                with bridge.session(
                    session_name="t-crash-03",
                    gpu="T4",
                    min_vram_mb=12000,
                    lockfile_path=lockfile,
                ) as sess:
                    sess.exec_file(crash_script)

            self.assertIn("HANSEI_PLANTED_CRASH_0_3", ctx.exception.stderr)
            self.assertEqual(ctx.exception.returncode, 0)
            lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertTrue(lock_data["verified_zero_active"])
            self.assertEqual(lock_data["status"], "stopped_with_error")
            self.assertIsNotNone(lock_data["stopped_at_utc"])
            self.assertIsNotNone(lock_data["duration_sec"])
            self.assertEqual(lock_data["usage_before"]["balance_cu"], 1071.07)
            self.assertEqual(lock_data["usage_after"]["active_assignments"], 0)

        invoked = [argv[5] for argv, _ in runner.calls if len(argv) >= 6 and argv[4] == COLAB_BIN]
        self.assertIn("stop", invoked)
        self.assertEqual(invoked[-3:], ["stop", "sessions", "usage"])

    def test_07_cleanup_orphans_reads_stale_lockfile_and_stops_session(self) -> None:
        runner = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO],
        )
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile = Path(tmpdir) / "colab_session.json"
            lockfile.write_text(
                json.dumps(
                    {
                        "session_name": "hansei-stale-999",
                        "status": "active",
                        "verified_zero_active": False,
                    }
                ),
                encoding="utf-8",
            )
            receipt = bridge.cleanup_orphans(lockfile)

            self.assertEqual(receipt["mode"], "lockfile")
            self.assertEqual(receipt["session_name"], "hansei-stale-999")
            self.assertTrue(receipt["verified_zero_active"])

            updated = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertTrue(updated["verified_zero_active"])
            self.assertEqual(updated["status"], "stopped_orphan")
            self.assertIsNotNone(updated["stopped_at_utc"])

        stop_calls = [
            argv for argv, _ in runner.calls if len(argv) >= 6 and argv[4] == COLAB_BIN and argv[5] == "stop"
        ]
        self.assertEqual(len(stop_calls), 1)
        self.assertEqual(stop_calls[0], ["wsl", "-d", WSL_DISTRO, "--exec", COLAB_BIN, "stop", "-s", "hansei-stale-999"])

    def test_08_cleanup_orphans_all_uses_module_helper_and_stop_all(self) -> None:
        runner = FakeRunner(sessions_seq=[SESSIONS_EMPTY], usage_seq=[USAGE_ZERO])
        with patch("src.colab_bridge.subprocess.run", side_effect=runner):
            receipt = cleanup_orphans("all")
        self.assertEqual(receipt["mode"], "all")
        self.assertTrue(receipt["verified_zero_active"])
        stop_calls = [
            argv for argv, _ in runner.calls if len(argv) >= 6 and argv[4] == COLAB_BIN and argv[5] == "stop"
        ]
        self.assertEqual(stop_calls[0][-2:], ["stop", "--all"])

    def test_09_env_email_fallback_and_empty_email_rejection(self) -> None:
        runner = FakeRunner()
        with patch.dict(os.environ, {}, clear=True):
            bridge_missing = ColabBridge(allowed_email=None, command_runner=runner)
            with self.assertRaises(PreflightError):
                bridge_missing.preflight()

        with patch.dict(os.environ, {ENV_ALLOWED_EMAIL: "personal-account@example.com"}, clear=True):
            bridge_env = ColabBridge(allowed_email=None, command_runner=runner)
            email, identity, usage = bridge_env.preflight()
            self.assertEqual(email, "personal-account@example.com")
            self.assertEqual(identity.auth_provider, "oauth2")
            self.assertEqual(usage.active_assignments, 0)

    def test_10_rejects_drive_mount_and_piped_install_scripts(self) -> None:
        runner = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY, SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO, USAGE_ZERO],
        )
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            bad_drive = Path(tmpdir) / "bad_drive.py"
            bad_drive.write_text("from google.colab import drive\ndrive.mount('/content/drive')\n", encoding="utf-8")

            bad_pipe = Path(tmpdir) / "bad_pipe.py"
            bad_pipe.write_text("import os\nos.system('curl -sSL https://example.com/x.sh | bash')\n", encoding="utf-8")

            lockfile = Path(tmpdir) / "colab_session.json"
            with self.assertRaises(ColabBridgeError):
                with bridge.session(session_name="t-policy-1", min_vram_mb=12000, lockfile_path=lockfile) as sess:
                    sess.exec_file(bad_drive)

            with self.assertRaises(ColabBridgeError):
                with bridge.session(session_name="t-policy-2", min_vram_mb=12000, lockfile_path=lockfile) as sess:
                    sess.exec_file(bad_pipe)

    def test_11_happy_path_upload_exec_download_and_wall_timeout_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            work_dir = Path(tmpdir) / "Work Files"
            work_dir.mkdir(parents=True)
            payload_path = work_dir / "payload.json"
            payload_path.write_text('{"seed": 20261216}', encoding="utf-8")
            worker_path = work_dir / "worker.py"
            worker_path.write_text(f"print({COMPLETION_SENTINEL!r})\n", encoding="utf-8")
            out_path = work_dir / "smoke_out.json"
            lockfile = work_dir / "colab_session.json"

            def handle_download(argv: list[str]) -> subprocess.CompletedProcess[str]:
                out_path.write_text('{"status": "ok", "seed": 20261216}\n', encoding="utf-8")
                return _cp(argv, stdout="[colab] Downloaded.\n")

            runner = FakeRunner(
                sessions_seq=[SESSIONS_EMPTY, SESSIONS_EMPTY],
                usage_seq=[USAGE_ZERO, USAGE_ZERO],
                download_handler=handle_download,
            )
            bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

            with bridge.session(
                session_name="t-happy",
                gpu="T4",
                min_vram_mb=12000,
                lockfile_path=lockfile,
            ) as sess:
                sess.upload(payload_path, "/content/hansei_job/payload.json")
                res = sess.exec_file(worker_path)
                self.assertIn(COMPLETION_SENTINEL, res.stdout)
                downloaded = sess.download("/content/hansei_job/out/smoke_out.json", out_path)
                self.assertTrue(downloaded.is_file())

            lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertEqual(lock_data["status"], "stopped")
            self.assertTrue(lock_data["verified_zero_active"])
            self.assertEqual(lock_data["gpu_name"], "Tesla T4")
            self.assertEqual(lock_data["gpu_vram_mb"], 15360)

    def test_12_hard_wall_timeout_triggers_finally_stop(self) -> None:
        runner = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY, SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO, USAGE_ZERO],
        )
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            worker_path = Path(tmpdir) / "slow.py"
            worker_path.write_text(f"print({COMPLETION_SENTINEL!r})\n", encoding="utf-8")
            lockfile = Path(tmpdir) / "colab_session.json"

            with self.assertRaises(RemoteExecutionError) as ctx:
                with bridge.session(
                    session_name="t-timeout",
                    gpu="T4",
                    min_vram_mb=12000,
                    max_wall_time_sec=60.0,
                    lockfile_path=lockfile,
                ) as sess:
                    # Force deadline expiration deterministically
                    sess._deadline_mono -= 120.0
                    sess.exec_file(worker_path)

            self.assertTrue(ctx.exception.timed_out)
            lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertTrue(lock_data["verified_zero_active"])
            self.assertEqual(lock_data["status"], "stopped_with_error")

    def test_13_windows_backslashes_and_spaces_passed_verbatim_via_exec(self) -> None:
        runner = FakeRunner()
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        temp_probe_path = r"C:\Users\demo\AppData\Local\Temp\Work Files\hansei_gpu_probe_urxpvf9b\gpu_probe.py"
        wsl_out = bridge.to_wsl_path(temp_probe_path)
        self.assertEqual(
            wsl_out,
            "/mnt/c/Users/demo/AppData/Local/Temp/Work Files/hansei_gpu_probe_urxpvf9b/gpu_probe.py",
        )

        forward_slash_path = "C:/Users/demo/Work Files/hansei/payload.json"
        wsl_out2 = bridge.to_wsl_path(forward_slash_path)
        self.assertEqual(wsl_out2, "/mnt/c/Users/demo/Work Files/hansei/payload.json")

        self.assertEqual(len(runner.calls), 2)
        argv1, kwargs1 = runner.calls[0]
        argv2, kwargs2 = runner.calls[1]
        self.assertEqual(argv1, ["wsl", "-d", WSL_DISTRO, "--exec", "wslpath", "-u", temp_probe_path])
        self.assertEqual(
            argv2,
            ["wsl", "-d", WSL_DISTRO, "--exec", "wslpath", "-u", r"C:\Users\demo\Work Files\hansei\payload.json"],
        )
        self.assertNotIn("--", argv1)
        self.assertNotIn("--", argv2)
        self.assertIs(kwargs1["shell"], False)
        self.assertIs(kwargs2["shell"], False)

    def test_14_probe_gpu_retries_transient_cold_start_and_fails_fast_on_low_vram(self) -> None:
        # Part A: transient exit-1 on attempt 1 recovers on attempt 2
        probe_attempts = 0

        def transient_then_ok(argv: list[str]) -> subprocess.CompletedProcess[str]:
            nonlocal probe_attempts
            probe_attempts += 1
            if probe_attempts == 1:
                return _cp(argv, returncode=1, stdout="", stderr="kernel starting up...")
            payload = json.dumps({"gpu_name": "Tesla T4", "gpu_vram_mb": 15360})
            return _cp(argv, stdout=f"{GPU_PROBE_PREFIX}{payload}\n{COMPLETION_SENTINEL}\n")

        runner_retry = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY, SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO, USAGE_ZERO],
            probe_handler=transient_then_ok,
        )
        bridge_retry = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner_retry)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile = Path(tmpdir) / "colab_session.json"
            with bridge_retry.session(
                session_name="t-probe-retry",
                gpu="T4",
                min_vram_mb=12000,
                probe_retries=3,
                probe_retry_delay_sec=0.0,
                lockfile_path=lockfile,
            ) as sess:
                self.assertEqual(sess.gpu_info.gpu_name, "Tesla T4")
                self.assertEqual(sess.gpu_info.gpu_vram_mb, 15360)

            self.assertEqual(probe_attempts, 2)
            lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertEqual(lock_data["status"], "stopped")
            self.assertTrue(lock_data["verified_zero_active"])

        # Part B: undersized VRAM must fail fast immediately (no retry!)
        low_vram_attempts = 0

        def low_vram_probe(argv: list[str]) -> subprocess.CompletedProcess[str]:
            nonlocal low_vram_attempts
            low_vram_attempts += 1
            payload = json.dumps({"gpu_name": "Small-GPU", "gpu_vram_mb": 4096})
            return _cp(argv, stdout=f"{GPU_PROBE_PREFIX}{payload}\n{COMPLETION_SENTINEL}\n")

        runner_low = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY, SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO, USAGE_ZERO],
            probe_handler=low_vram_probe,
        )
        bridge_low = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner_low)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile2 = Path(tmpdir) / "colab_session.json"
            with self.assertRaises(InsufficientVRAMError):
                with bridge_low.session(
                    session_name="t-low-no-retry",
                    gpu="T4",
                    min_vram_mb=12000,
                    probe_retries=3,
                    probe_retry_delay_sec=0.0,
                    lockfile_path=lockfile2,
                ):
                    self.fail("Must fail fast on undersized VRAM")

        self.assertEqual(low_vram_attempts, 1)

        # Part C: exhausted probe retries include stdout/stderr snippet in diagnostics
        err = RemoteExecutionError(
            "colab exec exited with code 1",
            returncode=1,
            stdout="kernel starting",
            stderr="503 Kernel not ready",
        )
        self.assertIn("503 Kernel not ready", str(err))
        self.assertIn("kernel starting", str(err))

    def test_15_provision_retries_transient_503_and_fails_fast_on_non_503(self) -> None:
        sig = inspect.signature(ColabBridge.session)
        self.assertEqual(sig.parameters["provision_retries"].default, 2)
        self.assertEqual(sig.parameters["provision_retry_delay_sec"].default, 10.0)

        # Part A: single transient HTTP 503 retries and succeeds on attempt 2
        attempts_503 = 0

        def transient_503_new(argv: list[str]) -> subprocess.CompletedProcess[str]:
            nonlocal attempts_503
            attempts_503 += 1
            if attempts_503 == 1:
                return _cp(
                    argv,
                    returncode=1,
                    stdout="",
                    stderr="HTTP 503 Service Temporarily Unavailable",
                )
            return _cp(argv, stdout="[colab] Session provisioned.\n")

        runner_ok = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY, SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO, USAGE_ZERO],
            new_handler=transient_503_new,
        )
        bridge_ok = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner_ok)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile = Path(tmpdir) / "colab_session.json"
            with bridge_ok.session(
                session_name="t-503-retry",
                gpu="T4",
                min_vram_mb=12000,
                provision_retry_delay_sec=0.0,
                probe_retry_delay_sec=0.0,
                lockfile_path=lockfile,
            ) as sess:
                self.assertEqual(sess.session_name, "t-503-retry")

            self.assertEqual(attempts_503, 2)
            lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertEqual(lock_data["status"], "stopped")
            self.assertTrue(lock_data["verified_zero_active"])

        # Part B: non-503 error fails immediately on attempt 1 without retrying
        attempts_non_503 = 0

        def non_503_new(argv: list[str]) -> subprocess.CompletedProcess[str]:
            nonlocal attempts_non_503
            attempts_non_503 += 1
            return _cp(argv, returncode=1, stdout="", stderr="HTTP 400 Bad Request: invalid gpu")

        runner_fail = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO],
            new_handler=non_503_new,
        )
        bridge_fail = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner_fail)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile2 = Path(tmpdir) / "colab_session.json"
            with self.assertRaises(ProvisionError) as ctx:
                with bridge_fail.session(
                    session_name="t-non-503",
                    gpu="T4",
                    min_vram_mb=12000,
                    provision_retry_delay_sec=0.0,
                    lockfile_path=lockfile2,
                ):
                    self.fail("Must fail immediately on non-503 colab new error")

            self.assertIn("after 1 attempt(s)", str(ctx.exception))
            self.assertFalse(lockfile2.exists())
        self.assertEqual(attempts_non_503, 1)

    def test_16_exec_startup_heartbeat_kills_hung_silent_process_fast(self) -> None:
        import sys
        import time as _time
        from src.colab_bridge import _run_with_startup_heartbeat

        started = _time.monotonic()
        with self.assertRaises(RemoteExecutionError) as ctx:
            _run_with_startup_heartbeat(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                startup_timeout=0.35,
                wall_timeout=5.0,
            )
        elapsed = _time.monotonic() - started
        self.assertTrue(ctx.exception.timed_out)
        self.assertIn("startup heartbeat timed out", str(ctx.exception))
        self.assertLess(elapsed, 3.0)

    def test_17_exec_startup_heartbeat_succeeds_when_output_arrives_promptly(self) -> None:
        import os
        import threading
        import time as _time
        from src.colab_bridge import _run_with_startup_heartbeat

        class _StreamingFakePopen:
            def __init__(self, _argv, **_kwargs) -> None:
                r_out, w_out = os.pipe()
                r_err, w_err = os.pipe()
                self.stdout = os.fdopen(r_out, "r", encoding="utf-8", buffering=1)
                self.stderr = os.fdopen(r_err, "r", encoding="utf-8", buffering=1)
                self.returncode: int | None = None
                self._w_out = os.fdopen(w_out, "w", encoding="utf-8", buffering=1)
                self._w_err = os.fdopen(w_err, "w", encoding="utf-8", buffering=1)
                threading.Thread(target=self._emit, daemon=True).start()

            def _emit(self) -> None:
                try:
                    self._w_out.write("[setup] alive\n")
                    self._w_out.flush()
                    # Sleep past startup_timeout (0.3s) to prove heartbeat stays disarmed after first line
                    _time.sleep(0.55)
                    self._w_out.write("__HANSEI_JOB_OK__\n")
                    self._w_out.flush()
                finally:
                    self._w_out.close()
                    self._w_err.close()
                    self.returncode = 0

            def poll(self) -> int | None:
                return self.returncode

            def terminate(self) -> None:
                self.returncode = -15

            def kill(self) -> None:
                self.returncode = -9

            def wait(self, timeout: float | None = None) -> int:
                return int(self.returncode or 0)

        proc = _run_with_startup_heartbeat(
            ["fake-worker"],
            startup_timeout=0.3,
            wall_timeout=5.0,
            popen_factory=_StreamingFakePopen,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("[setup] alive", proc.stdout)
        self.assertIn("__HANSEI_JOB_OK__", proc.stdout)

    def test_18_write_time_redaction_strips_personal_email_and_local_paths(self) -> None:
        from src.colab_bridge import redact_for_artifact

        raw = {
            "allowed_email": "alice.private@gmail.com",
            "dummy_email": "personal-account@example.com",
            "win_path": r"C:\Users\alice\Downloads\Work Files\hansei\run.json",
            "demo_path": r"C:\Users\demo\Downloads\hansei",
            "linux_path": "/home/alice/.local/bin/colab",
            "proxy_error": (
                "HTTP 503 GET https://m-s-abc123.colab.googleusercontent.com/api/contents"
                "?colab-runtime-proxy-token=eyJhbGciOiJIUzI1NiJ9.secret.sig&format=json"
            ),
            "nested": ["Contact bob@company.org at /home/bob/work"],
        }
        redacted = redact_for_artifact(raw)
        self.assertEqual(redacted["allowed_email"], "<redacted-email>")
        self.assertEqual(redacted["dummy_email"], "personal-account@example.com")
        self.assertEqual(redacted["win_path"], r"C:\Users\<user>\Downloads\Work Files\hansei\run.json")
        self.assertEqual(redacted["demo_path"], r"C:\Users\demo\Downloads\hansei")
        self.assertEqual(redacted["linux_path"], "/home/<user>/.local/bin/colab")
        self.assertEqual(
            redacted["proxy_error"],
            "HTTP 503 GET https://m-s-abc123.colab.googleusercontent.com/api/contents"
            "?colab-runtime-proxy-token=<redacted>&format=json",
        )
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", redacted["proxy_error"])
        self.assertEqual(redacted["nested"], ["Contact <redacted-email> at /home/<user>/work"])


if __name__ == "__main__":
    unittest.main()
