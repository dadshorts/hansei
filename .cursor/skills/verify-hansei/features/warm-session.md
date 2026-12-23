# Warm session

Operators inspect, bump, and stop a reused Colab T4 session, and a detached watchdog stops it after 900s idle (`busy == false`).

## Sub-features

- `warm-status` prints JSON from `.colab_warm_session.json`.
- `warm-touch` resets `last_activity_utc` and respawns the watchdog unless `--no-spawn-watchdog`.
- `warm-stop` calls `ColabBridge.stop_session` and `verify_zero_active`, writes `.colab_warm_last_stop.json`.
- `watchdog-once` evaluates one idle pass (`--once`).

## How to get to it (user POV)

- `python scripts/colab_warm.py status [--state-file PATH]`
- `python scripts/colab_warm.py touch [--no-spawn-watchdog]`
- `python scripts/colab_warm.py stop [--session-name NAME]`
- `python scripts/colab_idle_watchdog.py [--once] [--poll-sec 30] [--state-file PATH] [--receipt-file PATH]`
- Defaults: state `.colab_warm_session.json`, receipt `.colab_warm_last_stop.json`, idle `900` seconds. Parsers use `allow_abbrev=False`.

## Driving it with python CLI

Preconditions:

- Doctor passed.
- For `status` with no warm file: always runnable.
- For `touch` / `stop` / idle stop: an active state file **this run created** (typically via `run_test_0N.py --mode live --keep-warm`). If the file belongs to another operator, **BLOCKED**.

- **Idle status.** Run `python3 scripts/colab_warm.py status`. Exit `0`. If no state file, JSON has `"active": false`, `"session_name": null`, `"watchdog_alive": false`. Save as `$HANSEI_VERIFY_ARTIFACTS/warm-status.json`.
- **Touch without state.** Run `python3 scripts/colab_warm.py touch`. Exit `1`. JSON `"touched": false` and `"error"` containing `No active warm session state`.
- **Stop without state.** Run `python3 scripts/colab_warm.py stop`. Exit `1`. JSON `"stopped": false` with the same missing-state error.
- **Watchdog once, no state.** Run `python3 scripts/colab_idle_watchdog.py --once`. Exit `0` (`check_and_maybe_stop` returns `"no_state"`). Exit `1` only for `"stop_error"`.
- **Live stop (only if this run holds the session).** Run `python3 scripts/colab_warm.py stop`. Exit `0` iff `"verified_zero_active": true`. Receipt file exists with `"stopped_by": "manual_cli"`. State file is unlinked when zero-active is verified.
- **Proof.** Save status/stop JSON. For a live stop, also quote `usage_after.active_assignments == 0`.

## Gotchas

- `status` returns exit `0` even when inactive. Read `"active"`.
- Default state paths are gitignored (`/.colab_warm_session.json`). Never commit them.
- `touch` will spawn `scripts/colab_idle_watchdog.py` unless `--no-spawn-watchdog`. Record the PID from JSON `watchdog_pid`; do not `pkill` by script name.
- Shared warm session: refuse `stop` unless `session_name` matches the one this verification run provisioned (Tests 2–5 default `--warm-session hansei-warm-t4`).
