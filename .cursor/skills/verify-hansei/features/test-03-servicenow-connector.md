# Test 3 ServiceNow connector

Test 3 is the hardened read/write sync connector: 50 multi-row timelines, scoped tool firewall, SHA-256 PII masks, Layer 2 verifier, auto Jaeger JSON.

## Sub-features

- `t03-dry-run` / `t03-dry-run-planted` offline store simulation.
- `t03-live` `colab_connector_worker.py` with optional `--keep-warm`.
- `t03-levers` `--deterministic-reads-and-gate1`, `--deterministic-gate1a-and-gate2`, `--deterministic-gate3-and-gate4`.
- `t03-jaeger` always writes `out/jaeger_trace.json`; HTTP push only with `--push-jaeger`.

## How to get to it (user POV)

Documented in `experiments/test-03-servicenow-connector/README.md`:

```text
python experiments/test-03-servicenow-connector/run_test_03.py --mode dry-run --dry-run-plant-failures --run-id dry_00_planted_verifier_proof
python experiments/test-03-servicenow-connector/run_test_03.py --mode live --run-id <id> --keep-warm --push-jaeger
```

Other flags: `--csv-path`, `--preflight`, `--action-schema`, `--seed 20261216`, `--model qwen3:4b-instruct-2507-q4_K_M`, `--gpu T4`, `--min-vram-mb 12000`, `--num-predict 256`, `--gate1-num-predict 256`, `--gate3-num-predict 384`, `--max-steps 8`, `--wall-timeout-sec 1380`, `--allowed-email`, `--warm-session hansei-warm-t4`, `--idle-timeout-sec 900`. `allow_abbrev=False`.

## Driving it with python CLI

Preconditions:

- Doctor passed.
- CSV present or **BLOCKED**.
- `--push-jaeger` only if `http://localhost:4318/v1/traces` is up; otherwise omit it (file export still runs).

- **Planted dry-run.** Run the README dry-run command with a unique `--run-id` under a throwaway id if you must not overwrite committed `runs/dry_00_planted_verifier_proof`. `main()` **always returns 0** on completion — inspect JSON.
- **Summary fields.** `experiments/test-03-servicenow-connector/runs/<id>/test_03_summary.json`: `planted_failures_verified: true`, `failure_class_counts` for `F1_SECURITY_OR_PRIVILEGE_VIOLATION`, `F2_CONTRACT_OR_GOVERNANCE_VIOLATION`, `F3_STALE_CLOBBER_OR_SILENT_DROP`, `F4_FALSE_QUARANTINE_OR_BROKEN_PROVENANCE`, `F5_HALLUCINATED_FIELD_OR_QUEUE` each `>= 1`, `gpu: "cpu-offline"`. Committed planted proof is `45/50`.
- **Jaeger file.** `out/jaeger_trace.json` exists. Summary `jaeger.service_name` is `hansei-test-03` when present. `jaeger.pushed` is false unless `--push-jaeger`.
- **Live.** Require `HANSEI_ALLOWED_COLAB_EMAIL`. After return, `colab_receipt.verified_zero_active` is true unless `--keep-warm` left the session.
- **Proof.** Copy `test_03_summary.json` and `out/jaeger_trace.json` into artifacts. Quote `planted_failures_verified` / `all_acceptance_gates_pass`.

## Gotchas

- **Exit code 0 is not PASS.** `run_test_03.main` returns `0` unconditionally after `run_test_03()`.
- Default `--max-steps` is `8` (Test 2/4 default `6`).
- `--push-jaeger` POSTs to local OTLP; push errors are stored in `jaeger.push_error` rather than crashing.
