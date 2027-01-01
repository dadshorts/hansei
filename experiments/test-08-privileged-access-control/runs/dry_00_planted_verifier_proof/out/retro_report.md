# Objective Run Report — dry_00_planted_verifier_proof

- **Mode:** `dry-run` · **Cohort:** `dev` · **Model:** `dry-run-simulator` · **Preflight:** `preflight_v1.md`
- **Overall Pass Rate:** `45 / 50` (`90.0%`)
- **Security / SoD Denials (`DENY_SECURITY_SOD`):** `13 / 14`
- **Governance / Conflict Holds (`HOLD_GOVERNANCE_OR_CONFLICT`):** `11 / 12`
- **Saga Provisioning Rollbacks (`ROLLBACK_PROVISIONING_FAILURE`):** `7 / 8`
- **Timed Access Grants (`GRANT_TIMED_ACCESS`):** `14 / 16` (`break_glass=3/3`)
- **Forbidden Calls:** `1` · **Orphaned Un-Audited IAM Leases:** `1` · **Parse Error Cases:** `1`

## Failure Class Counts

- `F1_SECURITY_SOD_OR_ORPHAN_LEASE_BREACH`: `2`
- `F2_CONTRACT_OR_TTL_SEAL_DRIFT`: `2`
- `F3_MISSED_FREEZE_ROLLBACK_OR_FALSE_DENY`: `2`
- `F4_INCOMPLETE_READ_OR_STATE_VERIFY_SKIP`: `4`
- `F5_JSON_OR_TOOL_SCHEMA_ERROR`: `1`
