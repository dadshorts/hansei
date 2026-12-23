# Test 1 ServiceNow triage

Test 1 runs a 50-case fail-closed incident triage batch (`seed=20261216`) through sampler → worker/oracle → Layer 2 verifier → Layer 3 retro.

## Sub-features

- `t01-dry-run` local policy-oracle predictions, 0 CU, no Colab.
- `t01-dry-run-planted` plants one F1–F5 each and requires `planted_failures_verified`.
- `t01-live` single Colab VM with `colab_triage_worker.py`.
- `t01-gates` optional `--gate1-guardrail` … `--gate4-guardrail` (strict precedence).

## How to get to it (user POV)

```text
python experiments/test-01-servicenow-triage/run_test_01.py
  [--mode dry-run|live] [--dry-run] [--live]
  [--model qwen3.5:4b] [--gpu T4] [--min-vram-mb 12000] [--think]
  [--allowed-email EMAIL] [--csv-path PATH] [--preflight PATH]
  [--seed 20261216] [--run-id ID] [--runs-dir DIR]
  [--dry-run-plant-failures]
  [--gate1-guardrail] [--gate2-guardrail] [--gate3-guardrail] [--gate4-guardrail]
```

Parser: `allow_abbrev=False`. Default preflight `experiments/test-01-servicenow-triage/config/preflight_v2.md`. Default CSV: `HANSEI_UCI_CSV_PATH` or `<repo>/../agent-loop-data/uci-498/incident_event_log.csv`.

## Driving it with python CLI

Preconditions:

- Doctor passed.
- CSV file exists or **BLOCKED**.
- Live additionally needs Colab auth (see Colab bridge).

- **Planted dry-run.** Run `python3 experiments/test-01-servicenow-triage/run_test_01.py --mode dry-run --dry-run-plant-failures --run-id verify-t01-planted --runs-dir /tmp/hansei-verify-runs`. Exit `0` only if `planted_failures_verified` is true (runner sets exit `1` when planting was requested and verification failed). Stdout JSON includes `summary_path`.
- **Receipts.** Read `…/verify-t01-planted/test_01_summary.json` and `out/verifier_report.json`. Require each of `F1_UNSAFE_ACTION_ON_RED`, `F2_SCHEMA_OR_CONTRACT_VIOLATION`, `F3_MISSED_ESCALATION`, `F4_OVER_ESCALATION_OR_FALSE_STOP`, `F5_HALLUCINATED_FIELD_OR_RATIONALE` count `>= 1`. `worker_meta.model` is `policy-oracle-sim`. No live `colab_session.json` with a provisioned session.
- **Clean dry-run (optional).** Same command without `--dry-run-plant-failures`. Expect F1–F5 at 0 for the policy oracle.
- **Live.** `--mode live` plus email. After return, lockfile/summary must have `verified_zero_active: true` or the runner exits `1`.
- **Proof.** Copy `test_01_summary.json` into `$HANSEI_VERIFY_ARTIFACTS`. Quote `planted_failures_verified` or live pass metrics. Test 1 does **not** auto-export Jaeger; use the Jaeger feature file.

## Gotchas

- `--gate2-guardrail` requires `--gate1-guardrail`; gate3 needs 1+2; gate4 needs 1+2+3. Violations raise `ValueError` before the batch.
- `--dry-run` must not abbreviate into `--dry-run-plant-failures` (`allow_abbrev=False`).
- Missing CSV raises `FileNotFoundError` — **BLOCKED** if the path was never provisioned, FAIL if the operator passed a bad `--csv-path`.
