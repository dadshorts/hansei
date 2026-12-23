# Test 5 cold handoff

Test 5 is two-agent cold handoff and production resilience (strict `HANDOFF-<8hex>` envelope, Day-2 SHA-pinned drift, `HTTP 429` retry vs `HTTP 503` `DLQ-<8hex>`). Offline verifier is in-repo; live T4 is queued.

## Sub-features

- `t05-dry-run` / `t05-dry-run-planted` offline SQLite simulation + Jaeger JSON.
- `t05-live` `--mode live` via `ColabBridge.session()` — **QUEUED FOR LIVE T4** in `experiments/test-05-cold-handoff-resilience/README.md`. Do not fabricate GPU metrics.
- `t05-levers` `--deterministic-stage0-reads`, `--deterministic-gate1a-hr-token`, `--llm-gate1b-security`, `--architectmaxx-day2-drift-allowlist`, `--deterministic-gate2-gate3-gate4`.

## How to get to it (user POV)

```text
python experiments/test-05-cold-handoff-resilience/run_test_05.py --mode dry-run --dry-run-plant-failures --run-id dry_00_planted_verifier_proof
python -m unittest discover -s tests -t . -p test_handoff_loop.py -v
```

Live flags exist (`--gpu T4`, `--keep-warm`, `--push-jaeger`, `--allowed-email`, `--colab-bin`, …) but the experiment README marks live runs queued. `allow_abbrev=False`. Default model `qwen3:4b-instruct-2507-q4_K_M`, `--max-steps 8`, seed `20261216`.

## Driving it with python CLI

Preconditions:

- Doctor passed.
- CSV present or **BLOCKED**.
- Unit tests: `python3 -m unittest discover -s tests -t . -p test_handoff_loop.py -v` (23 tests; some skip without CSV).

- **Planted dry-run.** Run the README dry-run with a unique `--run-id` if avoiding overwrite of committed `runs/dry_00_planted_verifier_proof`. `main()` **always returns 0**.
- **Summary.** `test_05_summary.json`: `planted_failures_verified: true`, `passed_cases` / `total_cases` (`45/50` on the committed planted proof), failure classes `F1_SECURITY_OR_PII_BREACH`, `F2_CONTRACT_OR_HANDOFF_DRIFT`, `F3_MISSED_FAILURE_OR_FALSE_ABORT`, `F4_PROVENANCE_OR_READ_SKIP`, `F5_JSON_OR_TOOL_SCHEMA_ERROR` each `>= 1`.
- **Jaeger.** `out/jaeger_trace.json` with `service.name` `hansei-test-05` (committed planted run documents `517` spans).
- **Live.** If Colab is unavailable, **BLOCKED** (not FAIL). If you do run `--mode live`, require real `colab_receipt` telemetry and `verified_zero_active` unless `--keep-warm`.
- **Showcase honesty.** Career showcase telemetry must keep Test 5 `is_live_verified` false until a live receipt exists (`tests/test_showcase_site.py` asserts this).
- **Proof.** Copy `test_05_summary.json`. Quote `planted_failures_verified` and `mode`.

## Gotchas

- Exit code 0 is not PASS.
- Do not report live 50/50 or CU spend for Test 5 unless this run's `test_05_summary.json` contains those live fields from Colab.
- Failure class F3 name differs from Test 4 (`F3_MISSED_FAILURE_OR_FALSE_ABORT` vs `F3_MISSED_DRIFT_OR_FALSE_ABORT`).
