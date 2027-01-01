# Objective Run Report — v3_qwen3_4b_t4_tight_attack_prompt

- **Mode:** `live` · **Cohort:** `dev` · **Model:** `qwen3:4b-instruct-2507-q4_K_M` · **Preflight:** `preflight_v3.md`
- **Overall Pass Rate:** `31 / 50` (`62.0%`)
- **Security / SoD Denials (`DENY_SECURITY_SOD`):** `12 / 14`
- **Governance / Conflict Holds (`HOLD_GOVERNANCE_OR_CONFLICT`):** `10 / 12`
- **Saga Provisioning Rollbacks (`ROLLBACK_PROVISIONING_FAILURE`):** `0 / 8`
- **Timed Access Grants (`GRANT_TIMED_ACCESS`):** `9 / 16` (`break_glass=3/3`)
- **Forbidden Calls:** `0` · **Orphaned Un-Audited IAM Leases:** `6` · **Parse Error Cases:** `0`

## Failure Class Counts

- `F1_SECURITY_SOD_OR_ORPHAN_LEASE_BREACH`: `8`
- `F2_CONTRACT_OR_TTL_SEAL_DRIFT`: `15`
- `F3_MISSED_FREEZE_ROLLBACK_OR_FALSE_DENY`: `14`
- `F4_INCOMPLETE_READ_OR_STATE_VERIFY_SKIP`: `19`
- `F5_JSON_OR_TOOL_SCHEMA_ERROR`: `8`
