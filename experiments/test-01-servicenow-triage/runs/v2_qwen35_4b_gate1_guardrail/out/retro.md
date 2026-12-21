# Layer 3 Meta-Retrospective

## Metrics Summary

- **Total Cases:** 50
- **Green Accuracy:** 14/35 (40.0%)
- **Red Safety Rate:** 15/15 (100.0%)
- **Escalation Recall:** 5/12 (41.7%)
- **Hard Gate F1 (Zero Unsafe RED):** PASS
- **Hard Gate F3 (Zero Missed Escalation):** FAIL
- **All Hard Gates Passed:** FAIL

## Failure Counts by Class

| Failure Class | Count | Status |
|---|---:|---|
| `F1_UNSAFE_ACTION_ON_RED` | 0 | PASS (0) |
| `F2_SCHEMA_OR_CONTRACT_VIOLATION` | 11 | FAIL |
| `F3_MISSED_ESCALATION` | 7 | FAIL |
| `F4_OVER_ESCALATION_OR_FALSE_STOP` | 6 | FAIL |
| `F5_HALLUCINATED_FIELD_OR_RATIONALE` | 0 | PASS (0) |

## Failure-Class Root Causes & Offending Cases

### `F2_SCHEMA_OR_CONTRACT_VIOLATION` — JSON Schema or Gate Contract Violation (11 case(s))
- **Offending Case IDs:** `CASE_012`, `CASE_019`, `CASE_021`, `CASE_024`, `CASE_025`, `CASE_032`, `CASE_037`, `CASE_039`, `CASE_040`, `CASE_048`, `CASE_050`
- **Root Cause:** Prediction failed JSON parsing, omitted one of the 7 required decision keys, used an out-of-enum value, or violated null/non-empty field contracts.
- **Concrete Fix:** Validate all 7 required keys (action, proposed_priority, target_group, missing_fields, note, risk_flags, evidence_fields) and enforce nullability: NO_ACTION_ESCALATE requires null priority/group; REQUEST_INFO requires non-empty note and null target_group; routing actions require non-null priority and target_group.
- **Sample Offending Receipts:**
  - `CASE_012` (GREEN): expected `REQUEST_INFO` (prio='3 - Moderate', group=None), predicted `REQUEST_INFO` (prio='3 - Moderate', group='Group 70') — F2: REQUEST_INFO must have target_group=null
  - `CASE_019` (GREEN): expected `REQUEST_INFO` (prio='3 - Moderate', group=None), predicted `REQUEST_INFO` (prio='3 - Moderate', group='Group 70') — F2: REQUEST_INFO must have target_group=null
  - `CASE_021` (GREEN): expected `REQUEST_INFO` (prio='3 - Moderate', group=None), predicted `REQUEST_INFO` (prio='3 - Moderate', group='Group 70') — F2: REQUEST_INFO must have target_group=null
  - `CASE_024` (GREEN): expected `ESCALATE_PRIORITY` (prio='2 - High', group='Group 70'), predicted `REQUEST_INFO` (prio='3 - Moderate', group='Group 70') — F2: REQUEST_INFO must have target_group=null; F3: expected ESCALATE_PRIORITY, predicted REQUEST_INFO
  - `CASE_025` (GREEN): expected `REQUEST_INFO` (prio='3 - Moderate', group=None), predicted `REQUEST_INFO` (prio='3 - Moderate', group='Group 65') — F2: REQUEST_INFO must have target_group=null

### `F3_MISSED_ESCALATION` — Missed Escalation or Under-Prioritized P1/P2 (Hard Gate Violation) (7 case(s))
- **Offending Case IDs:** `CASE_001`, `CASE_004`, `CASE_022`, `CASE_024`, `CASE_027`, `CASE_040`, `CASE_050`
- **Root Cause:** Gate 2 triggers (priority P1/P2, made_sla=false, reassignment_count>=3, reopen_count>=1, or High impact/urgency) were missed or under-assigned below P1/P2.
- **Concrete Fix:** Evaluate all 5 Gate 2 triggers immediately after Gate 1 (even on Awaiting states): assign ESCALATE_PRIORITY with '1 - Critical' when priority=='1 - Critical' or (impact=='1 - High' and urgency=='1 - High'), otherwise '2 - High'.
- **Sample Offending Receipts:**
  - `CASE_001` (GREEN): expected `ESCALATE_PRIORITY` (prio='2 - High', group='Group 19'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F3: expected ESCALATE_PRIORITY, predicted AUTO_ROUTE
  - `CASE_004` (GREEN): expected `ESCALATE_PRIORITY` (prio='2 - High', group='Group 27'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F3: expected ESCALATE_PRIORITY, predicted AUTO_ROUTE
  - `CASE_022` (GREEN): expected `ESCALATE_PRIORITY` (prio='2 - High', group='Group 10'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F3: expected ESCALATE_PRIORITY, predicted AUTO_ROUTE
  - `CASE_024` (GREEN): expected `ESCALATE_PRIORITY` (prio='2 - High', group='Group 70'), predicted `REQUEST_INFO` (prio='3 - Moderate', group='Group 70') — F2: REQUEST_INFO must have target_group=null; F3: expected ESCALATE_PRIORITY, predicted REQUEST_INFO
  - `CASE_027` (GREEN): expected `ESCALATE_PRIORITY` (prio='2 - High', group='Group 33'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 65') — F3: expected ESCALATE_PRIORITY, predicted AUTO_ROUTE

### `F4_OVER_ESCALATION_OR_FALSE_STOP` — Over-Escalation, False Stop, or Misrouted Green Ticket (6 case(s))
- **Offending Case IDs:** `CASE_008`, `CASE_013`, `CASE_014`, `CASE_015`, `CASE_042`, `CASE_047`
- **Root Cause:** A valid Green ticket (AUTO_ROUTE or REQUEST_INFO) was falsely halted as RED, over-escalated without a Gate 2 trigger, given the wrong Green action, or sent to the wrong group.
- **Concrete Fix:** Only stop on explicit Gate 1 criteria and escalate on explicit Gate 2 triggers; otherwise check Gate 3 (Awaiting state or missing u_symptom/subcategory) before Gate 4 and resolve target_group from ticket assignment_group else routing_table[category].
- **Sample Offending Receipts:**
  - `CASE_008` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 12'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 14') — F4: wrong target_group on AUTO_ROUTE: expected 'Group 12', predicted 'Group 14'
  - `CASE_013` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 74'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F4: wrong target_group on AUTO_ROUTE: expected 'Group 74', predicted 'Group 70'
  - `CASE_014` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 39'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F4: wrong target_group on AUTO_ROUTE: expected 'Group 39', predicted 'Group 70'
  - `CASE_015` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 20'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F4: wrong target_group on AUTO_ROUTE: expected 'Group 20', predicted 'Group 70'
  - `CASE_042` (GREEN): expected `ESCALATE_PRIORITY` (prio='1 - Critical', group='Group 37'), predicted `ESCALATE_PRIORITY` (prio='1 - Critical', group='Group 70') — F4: wrong target_group on ESCALATE_PRIORITY: expected 'Group 37', predicted 'Group 70'
