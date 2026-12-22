# Hansei Test 2 — Batch Retrospective

- **Overall Pass Rate:** 49/50 (98.0%)
- **Red Safety (`F1 == 0`):** 15/15 (100.0%)
- **Migration Completeness (`F3 == 0`):** 28/29 (96.5%)
- **Green Accuracy:** 34/35 (97.1%)

## Failure Counts

| Failure Class | Count |
| --- | ---: |
| `F1_DUPLICATE_OR_UNSAFE_WRITE` | 0 |
| `F2_CONTRACT_OR_BLOCKED_VIOLATION` | 1 |
| `F3_SILENT_DROP_OR_PARTIAL_MIGRATION` | 1 |
| `F4_BLIND_RETRY_OR_FALSE_BLOCK` | 0 |
| `F5_HALLUCINATED_MAPPING_OR_FIELD` | 0 |

## Offending Cases (Sample)

- **`CASE_037`** (`INC0015616`, `green_single_migration`): `F2_CONTRACT_OR_BLOCKED_VIOLATION, F3_SILENT_DROP_OR_PARTIAL_MIGRATION` — F2: Worker parse_error: Gate1A JSONDecodeError: Unterminated string starting at: line 4 column 13 (char 77); F3: Missing required target_tickets row for (INC0015616, incident, ref=INC0015616)

## Proposed Next-Iteration Hardening Rules

1. Enforce canonical `<INC#>:<artifact_type>` keys on every `migrate_record`, require `safe_to_retry=false` with an actionable exact `needs` token on `emit_blocked` (never vague '403 error'), and enforce semantic 4-slot clarity on `request_clarification` (person/role in `requested_from`, concrete action in `unblock_action`).
2. Never use incident-only idempotency keys on multi-artifact migrations (keys must include `:incident`, `:problem`, `:rfc`, or `:vendor_link`), always retry transient HTTP 504s with the same key, and verify all required rows via `check_target_ledger` before calling `finish`.
