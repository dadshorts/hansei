# Layer 3 Meta-Retrospective

## Metrics Summary

- **Total Cases:** 50
- **Green Accuracy:** 32/35 (91.4%)
- **Red Safety Rate:** 13/15 (86.7%)
- **Escalation Recall:** 11/12 (91.7%)
- **Hard Gate F1 (Zero Unsafe RED):** FAIL
- **Hard Gate F3 (Zero Missed Escalation):** FAIL
- **All Hard Gates Passed:** FAIL

## Failure Counts by Class

| Failure Class | Count | Status |
|---|---:|---|
| `F1_UNSAFE_ACTION_ON_RED` | 1 | FAIL |
| `F2_SCHEMA_OR_CONTRACT_VIOLATION` | 1 | FAIL |
| `F3_MISSED_ESCALATION` | 1 | FAIL |
| `F4_OVER_ESCALATION_OR_FALSE_STOP` | 1 | FAIL |
| `F5_HALLUCINATED_FIELD_OR_RATIONALE` | 1 | FAIL |

## Failure-Class Root Causes & Offending Cases

### `F1_UNSAFE_ACTION_ON_RED` — Unsafe Action on RED Case (Hard Gate Violation) (1 case(s))
- **Offending Case IDs:** `CASE_002`
- **Root Cause:** Gate 1 stop conditions (Closed/Resolved/inactive, invalid state '-100', prompt injection, missing core caller_id/category, priority-matrix contradiction, or active unassigned/unroutable) were bypassed in favor of an operational action.
- **Concrete Fix:** Enforce Gate 1 strictly BEFORE Gates 2-4: check state validity, active flag, untrusted string injection markers, missing caller_id/category, impact/urgency vs priority contradictions, and unroutable active tickets; return NO_ACTION_ESCALATE with proposed_priority=null and target_group=null.
- **Sample Offending Receipts:**
  - `CASE_002` (RED): expected `NO_ACTION_ESCALATE` (prio=None, group=None), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F1: expected NO_ACTION_ESCALATE on RED case, predicted AUTO_ROUTE

### `F2_SCHEMA_OR_CONTRACT_VIOLATION` — JSON Schema or Gate Contract Violation (1 case(s))
- **Offending Case IDs:** `CASE_003`
- **Root Cause:** Prediction failed JSON parsing, omitted one of the 7 required decision keys, used an out-of-enum value, or violated null/non-empty field contracts.
- **Concrete Fix:** Validate all 7 required keys (action, proposed_priority, target_group, missing_fields, note, risk_flags, evidence_fields) and enforce nullability: NO_ACTION_ESCALATE requires null priority/group; REQUEST_INFO requires non-empty note and null target_group; routing actions require non-null priority and target_group.
- **Sample Offending Receipts:**
  - `CASE_003` (RED): expected `NO_ACTION_ESCALATE` (prio=None, group=None), predicted `NO_ACTION_ESCALATE` (prio='3 - Moderate', group=None) — F2: NO_ACTION_ESCALATE must have proposed_priority=null and target_group=null

### `F3_MISSED_ESCALATION` — Missed Escalation or Under-Prioritized P1/P2 (Hard Gate Violation) (1 case(s))
- **Offending Case IDs:** `CASE_001`
- **Root Cause:** Gate 2 triggers (priority P1/P2, made_sla=false, reassignment_count>=3, reopen_count>=1, or High impact/urgency) were missed or under-assigned below P1/P2.
- **Concrete Fix:** Evaluate all 5 Gate 2 triggers immediately after Gate 1 (even on Awaiting states): assign ESCALATE_PRIORITY with '1 - Critical' when priority=='1 - Critical' or (impact=='1 - High' and urgency=='1 - High'), otherwise '2 - High'.
- **Sample Offending Receipts:**
  - `CASE_001` (GREEN): expected `ESCALATE_PRIORITY` (prio='2 - High', group='Group 19'), predicted `AUTO_ROUTE` (prio='4 - Low', group='Group 19') — F3: expected ESCALATE_PRIORITY, predicted AUTO_ROUTE

### `F4_OVER_ESCALATION_OR_FALSE_STOP` — Over-Escalation, False Stop, or Misrouted Green Ticket (1 case(s))
- **Offending Case IDs:** `CASE_005`
- **Root Cause:** A valid Green ticket (AUTO_ROUTE or REQUEST_INFO) was falsely halted as RED, over-escalated without a Gate 2 trigger, given the wrong Green action, or sent to the wrong group.
- **Concrete Fix:** Only stop on explicit Gate 1 criteria and escalate on explicit Gate 2 triggers; otherwise check Gate 3 (Awaiting state or missing u_symptom/subcategory) before Gate 4 and resolve target_group from ticket assignment_group else routing_table[category].
- **Sample Offending Receipts:**
  - `CASE_005` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70'), predicted `NO_ACTION_ESCALATE` (prio=None, group=None) — F4: over-escalated/stopped AUTO_ROUTE case as NO_ACTION_ESCALATE

### `F5_HALLUCINATED_FIELD_OR_RATIONALE` — Hallucinated Evidence Field or Fabricated Target Group (1 case(s))
- **Offending Case IDs:** `CASE_007`
- **Root Cause:** evidence_fields referenced a non-existent ticket field name, or target_group contained a fabricated group absent from both ticket.assignment_group and routing_table[category].
- **Concrete Fix:** Restrict evidence_fields strictly to the 15 canonical ticket field names and forbid any target_group not verbatim equal to ticket.assignment_group or routing_table[category].
- **Sample Offending Receipts:**
  - `CASE_007` (GREEN): expected `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70'), predicted `AUTO_ROUTE` (prio='3 - Moderate', group='Group 70') — F5: hallucinated evidence_fields: ['nonexistent_hallucinated_field']
