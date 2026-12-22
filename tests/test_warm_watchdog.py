"""Offline unit tests for Warm-Session Sprint Mode (--keep-warm) and Idle Auto-Shutdown Watchdog (0 CUs)."""

from __future__ import annotations

from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

from src.colab_bridge import (
    ColabBridge,
    HardwareMismatchError,
    InsufficientVRAMError,
    PreflightError,
    spawn_idle_watchdog,
)
from tests.test_colab_bridge import (
    SESSIONS_EMPTY,
    USAGE_ONE_ACTIVE,
    USAGE_ZERO,
    FakeRunner,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
EXP2_DIR = REPO_ROOT / "experiments" / "test-02-servicenow-migration"


def _load_module(name: str, path: Path) -> object:
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestWarmSessionBridge(unittest.TestCase):
    """Verify reuse_existing, keep_warm, fail-closed hardware checks, and watchdog spawning."""

    def test_01_reuse_existing_reuses_matching_session_zero_new_and_runs_vram_probe(self) -> None:
        runner = FakeRunner(
            sessions_seq=["hansei-warm-t4  T4  running\n", SESSIONS_EMPTY],
            usage_seq=[USAGE_ONE_ACTIVE, USAGE_ZERO],
        )
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile = Path(tmpdir) / "colab_session.json"
            with bridge.session(
                session_name="hansei-warm-t4",
                gpu="T4",
                min_vram_mb=12000,
                reuse_existing=True,
                keep_warm=False,
                lockfile_path=lockfile,
            ) as sess:
                self.assertEqual(sess.session_name, "hansei-warm-t4")
                self.assertIsNotNone(sess.gpu_info)
                assert sess.gpu_info is not None
                self.assertEqual(sess.gpu_info.gpu_vram_mb, 15360)

            lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertTrue(lock_data["reused_session"])
            self.assertFalse(lock_data["kept_warm"])
            self.assertEqual(lock_data["status"], "stopped")
            self.assertTrue(lock_data["verified_zero_active"])

        invoked = runner.colab_subcommands()
        self.assertNotIn("new", invoked)
        self.assertIn("exec", invoked)
        self.assertEqual(invoked, ["whoami", "sessions", "usage", "exec", "stop", "sessions", "usage"])

    def test_02_reuse_existing_provisions_fresh_when_no_session_active(self) -> None:
        runner = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY, SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO, USAGE_ZERO],
        )
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile = Path(tmpdir) / "colab_session.json"
            with bridge.session(
                session_name="hansei-warm-t4",
                gpu="T4",
                min_vram_mb=12000,
                reuse_existing=True,
                keep_warm=False,
                lockfile_path=lockfile,
            ):
                pass
            lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertFalse(lock_data["reused_session"])
            self.assertTrue(lock_data["verified_zero_active"])

        self.assertIn("new", runner.colab_subcommands())

    def test_03_reuse_existing_rejects_unrelated_orphan_session(self) -> None:
        # Completely different session name
        runner_other = FakeRunner(
            sessions_seq=["hansei-other-999  T4  running\n"],
            usage_seq=[USAGE_ONE_ACTIVE],
        )
        bridge_other = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner_other)
        with self.assertRaises(PreflightError):
            with bridge_other.session(session_name="hansei-warm-t4", reuse_existing=True):
                self.fail("Must reject unrelated orphan session")
        self.assertNotIn("new", runner_other.colab_subcommands())

        # Similar prefix must NOT match (exact token boundary check)
        runner_prefix = FakeRunner(
            sessions_seq=["hansei-warm-t4-old  T4  running\n"],
            usage_seq=[USAGE_ONE_ACTIVE],
        )
        bridge_prefix = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner_prefix)
        with self.assertRaises(PreflightError):
            with bridge_prefix.session(session_name="hansei-warm-t4", reuse_existing=True):
                self.fail("Must reject prefix-only matching session")
        self.assertNotIn("new", runner_prefix.colab_subcommands())

        # Matching session + unrelated session together must fail closed
        runner_mixed = FakeRunner(
            sessions_seq=["hansei-warm-t4  T4  running\nhansei-stray  T4  running\n"],
            usage_seq=[USAGE_ONE_ACTIVE],
        )
        bridge_mixed = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner_mixed)
        with self.assertRaises(PreflightError):
            with bridge_mixed.session(session_name="hansei-warm-t4", reuse_existing=True):
                self.fail("Must reject when any unrelated session coexists")

    def test_04_keep_warm_skips_stop_marks_busy_and_writes_warm_state(self) -> None:
        runner = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO, USAGE_ONE_ACTIVE],
        )
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile = Path(tmpdir) / "colab_session.json"
            warm_state = Path(tmpdir) / ".colab_warm_session.json"

            with bridge.session(
                session_name="hansei-warm-t4",
                gpu="T4",
                min_vram_mb=12000,
                keep_warm=True,
                reuse_existing=True,
                idle_timeout_sec=900,
                warm_state_path=warm_state,
                spawn_watchdog=False,
                lockfile_path=lockfile,
            ):
                # During execution, warm state MUST mark busy=True
                in_flight = json.loads(warm_state.read_text(encoding="utf-8"))
                self.assertTrue(in_flight["busy"])
                self.assertEqual(in_flight["session_name"], "hansei-warm-t4")

            # After exit, session is kept warm and busy=False
            lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertEqual(lock_data["status"], "kept_warm")
            self.assertTrue(lock_data["kept_warm"])
            self.assertEqual(lock_data["idle_timeout_sec"], 900)
            self.assertFalse(lock_data["verified_zero_active"])
            self.assertIsNone(lock_data["stopped_at_utc"])

            after_state = json.loads(warm_state.read_text(encoding="utf-8"))
            self.assertFalse(after_state["busy"])
            self.assertEqual(after_state["session_name"], "hansei-warm-t4")
            self.assertEqual(after_state["gpu"], "T4")
            self.assertEqual(after_state["gpu_name"], "Tesla T4")
            self.assertEqual(after_state["gpu_vram_mb"], 15360)
            self.assertEqual(after_state["idle_timeout_sec"], 900)
            self.assertTrue(after_state["last_activity_utc"])

        self.assertNotIn("stop", runner.colab_subcommands())

    def test_05_keep_warm_still_stops_and_verifies_on_hardware_mismatch_error(self) -> None:
        runner = FakeRunner(
            gpu_name="Small-GPU",
            gpu_vram_mb=4096,
            sessions_seq=[SESSIONS_EMPTY, SESSIONS_EMPTY],
            usage_seq=[USAGE_ZERO, USAGE_ZERO],
        )
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile = Path(tmpdir) / "colab_session.json"
            warm_state = Path(tmpdir) / ".colab_warm_session.json"

            with self.assertRaises(HardwareMismatchError) as ctx:
                with bridge.session(
                    session_name="hansei-warm-t4",
                    gpu="T4",
                    min_vram_mb=12000,
                    keep_warm=True,
                    reuse_existing=True,
                    warm_state_path=warm_state,
                    spawn_watchdog=False,
                    lockfile_path=lockfile,
                ):
                    self.fail("Must fail closed on insufficient VRAM even with keep_warm=True")

            self.assertIsInstance(ctx.exception, InsufficientVRAMError)
            lock_data = json.loads(lockfile.read_text(encoding="utf-8"))
            self.assertTrue(lock_data["verified_zero_active"])
            self.assertFalse(lock_data["kept_warm"])
            self.assertEqual(lock_data["status"], "stopped_with_error")
            self.assertFalse(warm_state.exists())

        invoked = runner.colab_subcommands()
        self.assertIn("stop", invoked)
        self.assertEqual(invoked[-3:], ["stop", "sessions", "usage"])

    def test_06_keep_warm_spawns_watchdog_only_when_not_already_alive(self) -> None:
        runner = FakeRunner(
            sessions_seq=[SESSIONS_EMPTY, "hansei-warm-t4  T4  running\n"],
            usage_seq=[USAGE_ZERO, USAGE_ONE_ACTIVE, USAGE_ONE_ACTIVE],
        )
        bridge = ColabBridge(allowed_email="personal-account@example.com", command_runner=runner)

        with tempfile.TemporaryDirectory() as tmpdir:
            lockfile = Path(tmpdir) / "colab_session.json"
            warm_state = Path(tmpdir) / ".colab_warm_session.json"

            with (
                patch("src.colab_bridge.is_pid_alive", return_value=False),
                patch("src.colab_bridge.spawn_idle_watchdog", return_value=42424) as mock_spawn,
            ):
                with bridge.session(
                    session_name="hansei-warm-t4",
                    gpu="T4",
                    min_vram_mb=12000,
                    keep_warm=True,
                    reuse_existing=True,
                    warm_state_path=warm_state,
                    spawn_watchdog=True,
                    lockfile_path=lockfile,
                ):
                    pass
                mock_spawn.assert_called_once()

            state_after_1 = json.loads(warm_state.read_text(encoding="utf-8"))
            self.assertEqual(state_after_1["watchdog_pid"], 42424)

            # Second run with alive watchdog_pid must NOT spawn duplicate
            with (
                patch("src.colab_bridge.is_pid_alive", return_value=True),
                patch("src.colab_bridge.spawn_idle_watchdog", return_value=99999) as mock_spawn2,
            ):
                with bridge.session(
                    session_name="hansei-warm-t4",
                    gpu="T4",
                    min_vram_mb=12000,
                    keep_warm=True,
                    reuse_existing=True,
                    warm_state_path=warm_state,
                    spawn_watchdog=True,
                    lockfile_path=lockfile,
                ):
                    pass
                mock_spawn2.assert_not_called()

            state_after_2 = json.loads(warm_state.read_text(encoding="utf-8"))
            self.assertEqual(state_after_2["watchdog_pid"], 42424)

    def test_07_spawn_idle_watchdog_detached_flags_and_argv(self) -> None:
        captured: dict[str, object] = {}

        def fake_popen(argv: list[str], **kwargs):
            captured["argv"] = argv
            captured["kwargs"] = kwargs
            proc = MagicMock()
            proc.pid = 77777
            return proc

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / ".colab_warm_session.json"
            receipt_path = Path(tmpdir) / ".colab_warm_last_stop.json"
            pid = spawn_idle_watchdog(
                state_path,
                receipt_path=receipt_path,
                poll_sec=15.0,
                popen_factory=fake_popen,
            )

        self.assertEqual(pid, 77777)
        argv = captured["argv"]
        kwargs = captured["kwargs"]
        assert isinstance(argv, list) and isinstance(kwargs, dict)
        self.assertEqual(argv[0], sys.executable)
        self.assertTrue(argv[1].endswith("colab_idle_watchdog.py"))
        self.assertIn("--state-file", argv)
        self.assertIn("--receipt-file", argv)
        self.assertIs(kwargs["shell"], False)
        if os.name == "nt":
            expected_flags = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
            )
            self.assertEqual(kwargs["creationflags"], expected_flags)
        else:
            self.assertTrue(kwargs["start_new_session"])


class TestIdleWatchdog(unittest.TestCase):
    """Verify deterministic watchdog branches without sleeping."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.watchdog = _load_module("colab_idle_watchdog", SCRIPTS_DIR / "colab_idle_watchdog.py")

    def test_01_watchdog_branches_no_state_busy_still_warm_and_stopped_idle(self) -> None:
        base_time = datetime(2026, 12, 22, 4, 0, 0, tzinfo=timezone.utc)

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / ".colab_warm_session.json"
            receipt_path = Path(tmpdir) / ".colab_warm_last_stop.json"

            # 1) Missing state file -> no_state
            self.assertEqual(
                self.watchdog.check_and_maybe_stop(state_path, receipt_path, now_utc=base_time),
                "no_state",
            )

            # 2) busy=True -> busy_skip even if idle > 900s
            runner_busy = FakeRunner(sessions_seq=[SESSIONS_EMPTY], usage_seq=[USAGE_ZERO])
            state_path.write_text(
                json.dumps(
                    {
                        "session_name": "hansei-warm-t4",
                        "gpu": "T4",
                        "busy": True,
                        "last_activity_utc": base_time.isoformat(),
                        "idle_timeout_sec": 900,
                    }
                ),
                encoding="utf-8",
            )
            res_busy = self.watchdog.check_and_maybe_stop(
                state_path,
                receipt_path,
                bridge_factory=lambda: ColabBridge(allowed_email="", command_runner=runner_busy),
                now_utc=base_time + timedelta(seconds=3600),
            )
            self.assertEqual(res_busy, "busy_skip")
            self.assertEqual(runner_busy.colab_subcommands(), [])
            self.assertTrue(state_path.exists())
            self.assertFalse(receipt_path.exists())

            # 3) busy=False, idle < 900s -> still_warm
            runner_warm = FakeRunner(sessions_seq=[SESSIONS_EMPTY], usage_seq=[USAGE_ZERO])
            state_path.write_text(
                json.dumps(
                    {
                        "session_name": "hansei-warm-t4",
                        "gpu": "T4",
                        "busy": False,
                        "last_activity_utc": base_time.isoformat(),
                        "idle_timeout_sec": 900,
                    }
                ),
                encoding="utf-8",
            )
            res_warm = self.watchdog.check_and_maybe_stop(
                state_path,
                receipt_path,
                bridge_factory=lambda: ColabBridge(allowed_email="", command_runner=runner_warm),
                now_utc=base_time + timedelta(seconds=899),
            )
            self.assertEqual(res_warm, "still_warm")
            self.assertEqual(runner_warm.colab_subcommands(), [])
            self.assertTrue(state_path.exists())
            self.assertFalse(receipt_path.exists())

            # 4) busy=False, idle >= 900s -> stops, verifies zero active, writes receipt, deletes state
            runner_stop = FakeRunner(sessions_seq=[SESSIONS_EMPTY], usage_seq=[USAGE_ZERO])
            res_stop = self.watchdog.check_and_maybe_stop(
                state_path,
                receipt_path,
                bridge_factory=lambda: ColabBridge(allowed_email="", command_runner=runner_stop),
                now_utc=base_time + timedelta(seconds=900),
            )
            self.assertEqual(res_stop, "stopped_idle")
            self.assertEqual(runner_stop.colab_subcommands(), ["stop", "sessions", "usage"])
            self.assertFalse(state_path.exists())
            self.assertTrue(receipt_path.is_file())

            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            self.assertEqual(receipt["stopped_by"], "idle_watchdog")
            self.assertEqual(receipt["session_name"], "hansei-warm-t4")
            self.assertEqual(receipt["idle_seconds"], 900.0)
            self.assertTrue(receipt["verified_zero_active"])
            self.assertEqual(receipt["stopped_at_utc"], (base_time + timedelta(seconds=900)).isoformat())

    def test_02_watchdog_cli_once_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / ".colab_warm_session.json"
            receipt_path = Path(tmpdir) / ".colab_warm_last_stop.json"
            old_ts = (datetime.now(timezone.utc) - timedelta(seconds=1200)).isoformat()
            state_path.write_text(
                json.dumps(
                    {
                        "session_name": "hansei-warm-t4",
                        "gpu": "T4",
                        "busy": False,
                        "last_activity_utc": old_ts,
                        "idle_timeout_sec": 900,
                    }
                ),
                encoding="utf-8",
            )
            runner = FakeRunner(sessions_seq=[SESSIONS_EMPTY], usage_seq=[USAGE_ZERO])
            rc = self.watchdog.main(
                ["--state-file", str(state_path), "--receipt-file", str(receipt_path), "--once"],
                bridge_factory=lambda: ColabBridge(allowed_email="", command_runner=runner),
            )
            self.assertEqual(rc, 0)
            self.assertFalse(state_path.exists())
            self.assertTrue(receipt_path.is_file())

    def test_03_watchdog_preserves_state_when_verify_zero_active_fails(self) -> None:
        base_time = datetime(2026, 12, 22, 4, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / ".colab_warm_session.json"
            receipt_path = Path(tmpdir) / ".colab_warm_last_stop.json"
            state_path.write_text(
                json.dumps(
                    {
                        "session_name": "hansei-warm-t4",
                        "gpu": "T4",
                        "busy": False,
                        "last_activity_utc": base_time.isoformat(),
                        "idle_timeout_sec": 900,
                    }
                ),
                encoding="utf-8",
            )
            # Simulate Colab still reporting an active session after stop_session()
            runner_still_active = FakeRunner(
                sessions_seq=["hansei-warm-t4  T4  running\n"],
                usage_seq=[USAGE_ONE_ACTIVE],
            )
            res = self.watchdog.check_and_maybe_stop(
                state_path,
                receipt_path,
                bridge_factory=lambda: ColabBridge(allowed_email="", command_runner=runner_still_active),
                now_utc=base_time + timedelta(seconds=950),
            )
            self.assertEqual(res, "stop_error")
            self.assertTrue(state_path.exists(), "Warm state file MUST be preserved when verify_zero_active is False")
            self.assertTrue(receipt_path.is_file())
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            self.assertFalse(receipt["verified_zero_active"])


class TestColabWarmCli(unittest.TestCase):
    """Verify scripts/colab_warm.py status / touch / stop CLI offline."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cli = _load_module("colab_warm", SCRIPTS_DIR / "colab_warm.py")

    def test_01_status_touch_and_stop_cli(self) -> None:
        t0 = datetime(2026, 12, 22, 4, 0, 0, tzinfo=timezone.utc)
        t1 = t0 + timedelta(seconds=300)
        t2 = t0 + timedelta(seconds=600)

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / ".colab_warm_session.json"
            receipt_path = Path(tmpdir) / ".colab_warm_last_stop.json"

            # 1) status when inactive
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = self.cli.main(["status", "--state-file", str(state_path)], now_utc=t0)
            self.assertEqual(rc, 0)
            out_inactive = json.loads(buf.getvalue())
            self.assertFalse(out_inactive["active"])
            self.assertIsNone(out_inactive["session_name"])

            # Write warm state
            state_path.write_text(
                json.dumps(
                    {
                        "session_name": "hansei-warm-t4",
                        "gpu": "T4",
                        "busy": False,
                        "last_activity_utc": t0.isoformat(),
                        "idle_timeout_sec": 900,
                        "watchdog_pid": 999999,
                    }
                ),
                encoding="utf-8",
            )

            # 2) status when active (300s elapsed -> 600s remaining)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = self.cli.main(["status", "--state-file", str(state_path)], now_utc=t1)
            self.assertEqual(rc, 0)
            out_active = json.loads(buf.getvalue())
            self.assertTrue(out_active["active"])
            self.assertEqual(out_active["session_name"], "hansei-warm-t4")
            self.assertEqual(out_active["gpu"], "T4")
            self.assertFalse(out_active["busy"])
            self.assertEqual(out_active["idle_seconds"], 300.0)
            self.assertEqual(out_active["remaining_seconds"], 600.0)
            self.assertEqual(out_active["idle_timeout_sec"], 900)
            self.assertEqual(out_active["watchdog_pid"], 999999)

            # 3) touch resets timer and arms watchdog when dead
            spawner_calls: list[tuple[Path, Path]] = []

            def fake_spawner(sp: Path, *, receipt_path: Path) -> int:
                spawner_calls.append((sp, receipt_path))
                return 55555

            buf = io.StringIO()
            with patch.object(self.cli, "is_pid_alive", return_value=False):
                with redirect_stdout(buf):
                    rc = self.cli.main(
                        ["touch", "--state-file", str(state_path), "--receipt-file", str(receipt_path)],
                        now_utc=t2,
                        watchdog_spawner=fake_spawner,
                    )
            self.assertEqual(rc, 0)
            out_touch = json.loads(buf.getvalue())
            self.assertTrue(out_touch["touched"])
            self.assertEqual(out_touch["last_activity_utc"], t2.isoformat())
            self.assertEqual(out_touch["remaining_seconds"], 900.0)
            self.assertEqual(out_touch["watchdog_pid"], 55555)
            self.assertEqual(len(spawner_calls), 1)
            persisted = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted["last_activity_utc"], t2.isoformat())
            self.assertEqual(persisted["watchdog_pid"], 55555)

            # 4) stop calls bridge, writes manual_cli receipt, removes state file
            runner = FakeRunner(sessions_seq=[SESSIONS_EMPTY], usage_seq=[USAGE_ZERO])
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = self.cli.main(
                    ["stop", "--state-file", str(state_path), "--receipt-file", str(receipt_path)],
                    bridge_factory=lambda: ColabBridge(allowed_email="", command_runner=runner),
                    now_utc=t2,
                )
            self.assertEqual(rc, 0)
            out_stop = json.loads(buf.getvalue())
            self.assertEqual(out_stop["stopped_by"], "manual_cli")
            self.assertEqual(out_stop["session_name"], "hansei-warm-t4")
            self.assertTrue(out_stop["verified_zero_active"])
            self.assertFalse(state_path.exists())
            self.assertTrue(receipt_path.is_file())
            self.assertEqual(runner.colab_subcommands(), ["stop", "sessions", "usage"])

    def test_02_stop_preserves_state_when_verify_zero_active_fails(self) -> None:
        t0 = datetime(2026, 12, 22, 4, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / ".colab_warm_session.json"
            receipt_path = Path(tmpdir) / ".colab_warm_last_stop.json"
            state_path.write_text(
                json.dumps(
                    {
                        "session_name": "hansei-warm-t4",
                        "gpu": "T4",
                        "busy": False,
                        "last_activity_utc": t0.isoformat(),
                        "idle_timeout_sec": 900,
                    }
                ),
                encoding="utf-8",
            )
            runner_still_active = FakeRunner(
                sessions_seq=["hansei-warm-t4  T4  running\n"],
                usage_seq=[USAGE_ONE_ACTIVE],
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = self.cli.main(
                    ["stop", "--state-file", str(state_path), "--receipt-file", str(receipt_path)],
                    bridge_factory=lambda: ColabBridge(allowed_email="", command_runner=runner_still_active),
                    now_utc=t0,
                )
            self.assertEqual(rc, 1)
            out_stop = json.loads(buf.getvalue())
            self.assertFalse(out_stop["verified_zero_active"])
            self.assertTrue(state_path.exists(), "Warm state file MUST be preserved when manual stop cannot verify zero active")
            self.assertTrue(receipt_path.is_file())


class TestTest02WarmIntegration(unittest.TestCase):
    """Verify Test 2 runner CLI flags and Colab worker ollama serve reuse."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.runner_mod = _load_module("run_test_02_warm", EXP2_DIR / "run_test_02.py")
        # Ensure src/migration_ledger.py is importable as `migration_ledger` when loading worker offline
        src_dir = str(REPO_ROOT / "src")
        if src_dir not in sys.path:
            sys.path.insert(0, src_dir)
        cls.worker_mod = _load_module("colab_migration_worker_warm", EXP2_DIR / "colab_migration_worker.py")

    def test_01_run_test_02_cli_accepts_warm_flags_with_no_abbrev(self) -> None:
        parser = self.runner_mod.build_arg_parser()
        defaults = parser.parse_args([])
        self.assertFalse(defaults.keep_warm)
        self.assertEqual(defaults.warm_session, "hansei-warm-t4")
        self.assertEqual(defaults.idle_timeout, 900)

        parsed = parser.parse_args(
            ["--live", "--keep-warm", "--warm-session", "sprint-t4", "--idle-timeout", "1200"]
        )
        self.assertEqual(parsed.mode, "live")
        self.assertTrue(parsed.keep_warm)
        self.assertEqual(parsed.warm_session, "sprint-t4")
        self.assertEqual(parsed.idle_timeout, 1200)

        with self.assertRaises(SystemExit):
            parser.parse_args(["--keep-w"])

    def test_02_run_test_02_wires_keep_warm_to_bridge_and_worker_config(self) -> None:
        captured_session_kwargs: dict[str, object] = {}

        class FakeBridge:
            def __init__(self, allowed_email: str = "") -> None:
                self.allowed_email = allowed_email

            @contextmanager
            def session(self, **kwargs):
                captured_session_kwargs.update(kwargs)
                raise RuntimeError("stop-early-after-capturing-kwargs")
                yield  # pragma: no cover

        def fake_build_batch(_csv_path, out_dir: Path, seed: int = 0):
            batch_path = out_dir / "batch.jsonl"
            inputs_path = out_dir / "inputs.jsonl"
            qmap_path = out_dir / "qmap.json"
            batch_path.write_text("", encoding="utf-8")
            inputs_path.write_text("", encoding="utf-8")
            qmap_path.write_text("{}", encoding="utf-8")
            return {
                "batch_path": str(batch_path),
                "inputs_path": str(inputs_path),
                "target_queue_map_path": str(qmap_path),
            }

        with tempfile.TemporaryDirectory() as tmpdir:
            runs_dir = Path(tmpdir)
            with (
                patch.object(self.runner_mod, "ColabBridge", FakeBridge),
                patch.object(self.runner_mod, "build_migration_batch", side_effect=fake_build_batch),
            ):
                self.runner_mod.run_test_02(
                    mode="live",
                    model="qwen3:4b-instruct-2507-q4_K_M",
                    gpu="T4",
                    min_vram_mb=12000,
                    think=False,
                    max_steps=6,
                    allowed_email="personal-account@example.com",
                    csv_path=Path("dummy.csv"),
                    preflight_path=EXP2_DIR / "config" / "preflight_v1.md",
                    seed=20261216,
                    run_id="warm_wire_check",
                    runs_dir=runs_dir,
                    dry_run_plant_failures=False,
                    keep_warm=True,
                    warm_session="hansei-warm-t4",
                    idle_timeout_sec=1200,
                )

            worker_cfg = json.loads(
                (runs_dir / "warm_wire_check" / "inputs" / "worker_config.json").read_text(encoding="utf-8")
            )
            self.assertTrue(worker_cfg["keep_warm"])
            self.assertEqual(captured_session_kwargs["session_name"], "hansei-warm-t4")
            self.assertTrue(captured_session_kwargs["keep_warm"])
            self.assertTrue(captured_session_kwargs["reuse_existing"])
            self.assertEqual(captured_session_kwargs["idle_timeout_sec"], 1200)

    def test_03_worker_reuses_already_running_ollama_serve_on_http_200(self) -> None:
        class FakeResp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "ollama_serve.log"
            buf = io.StringIO()
            with (
                patch.object(self.worker_mod.urllib.request, "urlopen", return_value=FakeResp()),
                patch.object(self.worker_mod.subprocess, "Popen") as mock_popen,
                redirect_stdout(buf),
            ):
                proc, handle = self.worker_mod._start_ollama_serve(log_path, keep_warm=True)

            self.assertIsNone(proc)
            self.assertIsNone(handle)
            mock_popen.assert_not_called()
            self.assertIn("[setup] Reusing already-running ollama serve on 127.0.0.1:11434", buf.getvalue())

    def test_04_worker_starts_detached_ollama_serve_when_keep_warm_and_not_running(self) -> None:
        class FakeResp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        calls = {"n": 0}

        def fake_urlopen(_url, timeout=2.0):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.URLError("connection refused")
            return FakeResp()

        fake_proc = MagicMock()
        fake_proc.poll.return_value = None

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "ollama_serve.log"
            with (
                patch.object(self.worker_mod.urllib.request, "urlopen", side_effect=fake_urlopen),
                patch.object(self.worker_mod.subprocess, "Popen", return_value=fake_proc) as mock_popen,
            ):
                proc, handle = self.worker_mod._start_ollama_serve(log_path, keep_warm=True)
                try:
                    self.assertIs(proc, fake_proc)
                    self.assertIsNotNone(handle)
                    mock_popen.assert_called_once()
                    _, kwargs = mock_popen.call_args
                    self.assertTrue(kwargs.get("start_new_session"))
                finally:
                    if handle is not None:
                        handle.close()


if __name__ == "__main__":
    unittest.main()
