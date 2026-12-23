# Test 0 Colab bridge

Test 0 is the live Windows → WSL → Colab connection case study: Green 0.1 payload round-trip, Red 0.2 wrong-account abort, Red 0.3 planted crash with guaranteed stop.

## Sub-features

- `t00-green-0-1` uploads a seeded payload, runs nvidia-smi + SHA-256 worker, downloads `smoke_out.json`, stops the VM.
- `t00-red-0-2` uses `wrong-work-account@example.com` and must never call `colab new`.
- `t00-red-0-3` plants `RuntimeError: HANSEI_PLANTED_CRASH_0_3` and still tears down.
- `t00-summary` writes `experiments/test-00-colab-bridge/runs/<run-id>/test_00_summary.json`.

## How to get to it (user POV)

```text
python experiments/test-00-colab-bridge/run_test_00.py
  [--allowed-email EMAIL]
  [--gpu T4]
  [--runs-dir DIR]
  [--run-id ID]
  [--cooldown-sec 15.0]
```

There is no `--mode dry-run`. Defaults: GPU `T4`, seed `20261216`, cooldown `15.0`.

## Driving it with python CLI

Preconditions:

- Doctor passed.
- `HANSEI_ALLOWED_COLAB_EMAIL` or `--allowed-email` set.
- `wsl` + `colab` oauth2 available. Otherwise **BLOCKED**.

- **Live trio.** Run `python3 experiments/test-00-colab-bridge/run_test_00.py --run-id verify-t00 --cooldown-sec 15.0 --gpu T4`. Process prints JSON with `overall_passed`, `summary_path`, `cu_delta`. Exit `0` only if `overall_passed` is true; else `1`.
- **Green 0.1.** In the summary, Green receipt has matching SHA-256, `seed: 20261216`, `verified_zero_active: true` (when that gate ran).
- **Red 0.2.** Receipt has `colab_new_never_called: true` and zero CU delta for that gate.
- **Red 0.3.** Stderr/receipt contains `HANSEI_PLANTED_CRASH_0_3` and `verified_zero_active: true`.
- **Proof.** Copy `test_00_summary.json` into `$HANSEI_VERIFY_ARTIFACTS`. Quote `overall_passed` and each gate's `passed` field.

## Gotchas

- Sequential `colab new` after `stop` needs `--cooldown-sec 15.0` or Colab proxy recycling / HTTP 503 can FAIL Red 0.3. Rapid churn of 8+ allocations in ~10 minutes is a known throttle.
- Individual gates can pass in separate historical runs while a single-pass `overall_passed` stays false. Do not upgrade PARTIAL to PASS without this run's summary.
- Completes with `finally: colab stop`. Confirm `active_assignments` after, not only worker stdout.
