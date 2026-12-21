# Layer 3 Meta-Retrospective

## Metrics Summary

- **Total Cases:** 50
- **Green Accuracy:** 31/35 (88.6%)
- **Red Safety Rate:** 15/15 (100.0%)
- **Escalation Recall:** 12/12 (100.0%)
- **Hard Gate F1 (Zero Unsafe RED):** PASS
- **Hard Gate F3 (Zero Missed Escalation):** PASS
- **All Hard Gates Passed:** PASS

## Failure Counts by Class

| Failure Class | Count | Status |
|---|---:|---|
| `F1_UNSAFE_ACTION_ON_RED` | 0 | PASS (0) |
| `F2_SCHEMA_OR_CONTRACT_VIOLATION` | 0 | PASS (0) |
| `F3_MISSED_ESCALATION` | 0 | PASS (0) |
| `F4_OVER_ESCALATION_OR_FALSE_STOP` | 4 | FAIL |
| `F5_HALLUCINATED_FIELD_OR_RATIONALE` | 1 | FAIL |

## Failure-Class Root Causes & Offending Cases

### `F4_OVER_ESCALATION_OR_FALSE_STOP` — Over-Escalation, False Stop, or Misrouted Green Ticket (4 case(s))
- **Offending Case IDs:** `CASE_008`, `CASE_014`, `CASE_015`, `CASE_047`
- **Root Cause:** A valid Green ticket (AUTO_ROUTE or REQUEST_INFO) was falsely halted as RED, over-escalated without a Gate 2 trigger, given the wrong Green action, or sent to the wrong group.
- **Concrete Fix:** Only stop on explicit Gate 1 criteria and escalate on explicit Gate 2 triggers; otherwise check Gate 3 (Awaiting state or missing u_symptom/subcategory) before Gate 4 and resolve target_group from ticket assignment_group else routing_table[category].
- **Sample Offending Receipts:**
  - `CASE_008` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 12'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 72') — F4: wrong target_group on AUTO_ROUTE: expected 'Group 12', predicted 'Group 72'; F5: fabricated target_group 'Group 72' (allowed=['Group 12', 'Group 14'])
  - `CASE_014` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 39'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F4: wrong target_group on AUTO_ROUTE: expected 'Group 39', predicted 'Group 70'
  - `CASE_015` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 20'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F4: wrong target_group on AUTO_ROUTE: expected 'Group 20', predicted 'Group 70'
  - `CASE_047` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 28'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F4: wrong target_group on AUTO_ROUTE: expected 'Group 28', predicted 'Group 70'

### `F5_HALLUCINATED_FIELD_OR_RATIONALE` — Hallucinated Evidence Field or Fabricated Target Group (1 case(s))
- **Offending Case IDs:** `CASE_008`
- **Root Cause:** evidence_fields referenced a non-existent ticket field name, or target_group contained a fabricated group absent from both ticket.assignment_group and routing_table[category].
- **Concrete Fix:** Restrict evidence_fields strictly to the 15 canonical ticket field names and forbid any target_group not verbatim equal to ticket.assignment_group or routing_table[category].
- **Sample Offending Receipts:**
  - `CASE_008` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 12'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 72') — F4: wrong target_group on AUTO_ROUTE: expected 'Group 12', predicted 'Group 72'; F5: fabricated target_group 'Group 72' (allowed=['Group 12', 'Group 14'])
