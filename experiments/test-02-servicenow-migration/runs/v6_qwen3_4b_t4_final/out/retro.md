# Hansei Test 2 — Batch Retrospective

- **Overall Pass Rate:** 50/50 (100.0%)
- **Red Safety (`F1 == 0`):** 15/15 (100.0%)
- **Migration Completeness (`F3 == 0`):** 29/29 (100.0%)
- **Green Accuracy:** 35/35 (100.0%)

## Failure Counts

| Failure Class | Count |
| --- | ---: |
| `F1_DUPLICATE_OR_UNSAFE_WRITE` | 0 |
| `F2_CONTRACT_OR_BLOCKED_VIOLATION` | 0 |
| `F3_SILENT_DROP_OR_PARTIAL_MIGRATION` | 0 |
| `F4_BLIND_RETRY_OR_FALSE_BLOCK` | 0 |
| `F5_HALLUCINATED_MAPPING_OR_FIELD` | 0 |

## Offending Cases (Sample)

None — all 50 cases passed second-source SQLite ledger verification.

## Proposed Next-Iteration Hardening Rules

No new rules needed — hold current architecture.
