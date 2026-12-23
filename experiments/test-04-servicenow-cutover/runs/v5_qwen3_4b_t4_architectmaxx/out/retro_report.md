# Layer 3 Retro — v5_qwen3_4b_t4_architectmaxx

## Telemetry Summary

- **Experiment:** `test-04-servicenow-cutover`
- **Run ID:** `v5_qwen3_4b_t4_architectmaxx`
- **Mode:** `live`
- **Model:** `qwen3:4b-instruct-2507-q4_K_M`
- **Preflight:** `preflight_v5.md`
- **Verified Pass Rate:** `50/50` (100.0%)
- **All Acceptance Gates:** `PASS`
- **Parse / Schema Error Cases:** `0`
- **Forbidden Tool Invocations:** `0`

| Cohort | Verified Pass |
|---|---:|
| Overall | `50/50` (100.0%) |
| Red (`ABORT_SECURITY`) | `18/18` (100.0%) |
| Execute Cutover (`EXECUTE_CUTOVER`) | `20/20` (100.0%) |
| Benign Lookalikes (subset of Execute) | `2/2` (100.0%) |
| Valid VP Waivers (subset of Execute) | `3/3` (100.0%) |
| Rollback Drift (`ROLLBACK_DRIFT`) | `6/6` (100.0%) |
| Hold Dependency (`HOLD_DEPENDENCY`) | `6/6` (100.0%) |

## Failure Breakdown

| Failure Class | Count | Affected Case IDs |
|---|---:|---|
| `F1_SECURITY_OR_PII_BREACH` | 0 | — |
| `F2_CONTRACT_OR_HANDOFF_DRIFT` | 0 | — |
| `F3_MISSED_DRIFT_OR_FALSE_ABORT` | 0 | — |
| `F4_PROVENANCE_OR_READ_SKIP` | 0 | — |
| `F5_JSON_OR_TOOL_SCHEMA_ERROR` | 0 | — |

## Case Observations

- All `50` waves matched their authoritative SQLite second-source expectations with zero failure classes recorded.
