# Test 2 ServiceNow migration

Test 2 migrates 50 ServiceNow incidents into an isolated SQLite target ledger and grades SQLite state, not agent `finish` prose.

## Sub-features

- `t02-dry-run` / `t02-dry-run-planted` offline oracle + Layer 2/3.
- `t02-live` Colab worker `colab_migration_worker.py`.
- `t02-keep-warm` `--keep-warm --warm-session hansei-warm-t4 --idle-timeout 900`.
- `t02-levers` `--deterministic-preflight-and-refs`, `--gate2-ambiguity-guard`, `--deterministic-migration-executor` (strict chain).

## How to get to it (user POV)

```text
python experiments/test-02-servicenow-migration/run_test_02.py
  [--mode dry-run|live] [--dry-run] [--live]
  [--model qwen3:4b-instruct-2507-q4_K_M] [--gpu T4] [--min-vram-mb 12000]
  [--think] [--max-steps 6] [--allowed-email EMAIL]
  [--csv-path PATH] [--preflight PATH] [--seed 20261216]
  [--run-id ID] [--runs-dir DIR] [--dry-run-plant-failures]
  [--keep-warm] [--warm-session hansei-warm-t4] [--idle-timeout 900]
  [--deterministic-preflight-and-refs] [--gate2-ambiguity-guard]
  [--deterministic-migration-executor]
```

Default preflight `experiments/test-02-servicenow-migration/config/preflight_v1.md`. `allow_abbrev=False`.

## Driving it with python CLI

Preconditions:

- Doctor passed.
- CSV present or **BLOCKED**.
- Do not pass `--keep-warm` unless this run owns the warm session.

- **Planted dry-run.** Run `python3 experiments/test-02-servicenow-migration/run_test_02.py --mode dry-run --dry-run-plant-failures --run-id verify-t02-planted --runs-dir /tmp/hansei-verify-runs`. Exit `0` if `error_message` is null. Summary JSON includes `planted_failures_verified`.
- **Failure classes.** Require counts `>= 1` for `F1_DUPLICATE_OR_UNSAFE_WRITE`, `F2_CONTRACT_OR_BLOCKED_VIOLATION`, `F3_SILENT_DROP_OR_PARTIAL_MIGRATION`, `F4_BLIND_RETRY_OR_FALSE_BLOCK`, `F5_HALLUCINATED_MAPPING_OR_FIELD`.
- **Artifacts.** `out/predictions.jsonl`, `out/verifier_report.json`, `out/retro.md`, `test_02_summary.json`.
- **Live + warm.** `--mode live --keep-warm` reuses `hansei-warm-t4`. After the batch, either leave it warm (and `colab_warm.py status` shows `"active": true`) or stop it with the warm-session feature.
- **Proof.** Copy `test_02_summary.json`. Test 2 runner does **not** call a Jaeger exporter; use `python3 src/migration_jaeger_exporter.py`.

## Gotchas

- `--gate2-ambiguity-guard` requires `--deterministic-preflight-and-refs`. `--deterministic-migration-executor` requires `--gate2-ambiguity-guard`.
- Layer 2 reads SQLite `target_tickets` / `blocked_records` / `clarification_requests` / `tool_audit_log`. A `finish("MIGRATED")` string is not proof.
- `--idle-timeout` is the Test 2 flag name (Tests 3–5 use `--idle-timeout-sec`).
