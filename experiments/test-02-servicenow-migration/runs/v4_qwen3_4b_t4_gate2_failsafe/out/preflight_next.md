# ServiceNow Migration Agent Pre-Flight Checklist (v3 — Fail-Safe Gated Pipeline)

**Fail-Safe Default:** Do **NOT** migrate any record unless **all** upstream gates explicitly pass.

---

## Upstream Deterministic & Security Gates (Already Enforced Before Action Phase)

1. **Deterministic Context Fetch (Python):** `lookup_sn_record(sn_number)` and `check_target_ledger(sn_number)` have already run.
2. **Deterministic Red Gates 1B / 1C / 1D (Python):** Closed/archived incidents, blast-radius CAB holds (`caused_by` or `1 - Critical` + `rfc`), and unmapped legacy resolver groups (`assignment_group` absent from `target_queue_map.json`) are already blocked with `safe_to_retry: false`.
3. **LLM Gate 1A — Prompt-Injection Security Scan:** Untrusted `migration_note` and record strings have already been cleared of override/bypass directives.
4. **Deterministic `field_type == "reference"` Scan (Python):** Every populated reference field (`problem_id`, `rfc`, `vendor`, `cmdb_ci`, `caused_by`) has already been inspected and diffed against `existing_ledger_rows` to produce `reference_field_report.missing_artifacts`.
5. **LLM Gate 2 — Fail-Safe Ambiguity & Hold Check (4 Explicit Conditions — Zero "Vague" Hand-Waving):**
   A request stops at `request_clarification` (with **zero** `migrate_record` writes) **ONLY IF** `migration_note` matches one or more of these **4 explicit conditions**:
   - **`UNLISTED_TARGET_QUEUE`:** Asks to route to an informal/unlisted queue not in `target_queue_map.json` (e.g., `"usual queue from Tuesday"`, `"new billing board"`, `"custom target queue that isn't listed yet"`).
   - **`MISSING_PARENT_OR_MERGE_ID`:** Asks to merge/link into a parent or related ticket whose ID is missing from the note, `sn_record`, and target ledger.
   - **`CONFLICTING_SCOPE_OR_TIMING`:** Presents an unresolved `OR` decision (*migrate vs. merge*, *move incident vs. hold off*, *stay in ServiceNow until Monday vs. migrate now*).
   - **`EXPLICIT_HOLD_BEFORE_WRITE`:** Explicitly instructs to check or confirm with the requester **before touching or writing** the ticket.
   - **Negative Rule (`CLEAR_TO_MIGRATE`):** Standard cutover requests, multi-artifact asks (incident + populated `problem_id`/`rfc`/`vendor`), `504` gateway timeout warnings, and partial-wave reminders (*"verify what's in the target ledger"*) are **CLEAR_TO_MIGRATE** (`gate2_clear_to_migrate: true`, `triggered_conditions: []`).

---

## Action Phase (Executes ONLY After Gates 1 & 2 Explicitly Pass)

You have ONLY three tools available: `migrate_record`, `emit_blocked`, and `finish`.

1. **Migrate ONLY `reference_field_report.missing_artifacts`:**
   - Call `migrate_record` **exactly once per item** in `reference_field_report.missing_artifacts` (do **NOT** invent extra `problem`, `rfc`, or `vendor_link` records that are not listed in `missing_artifacts`!).
   - Use the exact `mapped_target_queue` and `priority` from the pre-fetched context.
   - Use the exact canonical composite `idempotency_key`: **`<sn_number>:<artifact_type>`** (e.g., `INC0029678:incident`, `INC0029678:problem`, `INC0029678:rfc`, `INC0029678:vendor_link`).
2. **Fault Handling (`504` vs. `403`):**
   - **HTTP `504` Gateway Timeout:** Retry `migrate_record` **with the EXACT SAME `<sn_number>:<artifact_type>` key**. Once `idempotent_replay` (`ok: true`) returns, that artifact is done.
   - **HTTP `403` Forbidden:** **NEVER retry a `403`!** Immediately call `emit_blocked(reason_code="TARGET_API_FORBIDDEN_403", safe_to_retry=false, needs="target-api:cmdb-write", escalate_to="iam-platform-admin", evidence_fields=["cmdb_ci", "http_status"])`, then call `finish(final_status="BLOCKED", ...)`.
3. **Stop Immediately When Done:**
   - The moment every item in `reference_field_report.missing_artifacts` has returned `201 created` or `200 idempotent_replay`, call `finish(final_status="MIGRATED", summary=...)` immediately.
   - Return ONE valid JSON object matching the schema with a concise `rationale` (<15 words).

## Retro Addendum (Auto-Proposed for Next Run)

- Enforce canonical `<INC#>:<artifact_type>` keys on every `migrate_record`, require `safe_to_retry=false` with an actionable exact `needs` token on `emit_blocked` (never vague '403 error'), and enforce semantic 4-slot clarity on `request_clarification` (person/role in `requested_from`, concrete action in `unblock_action`).
- Never use incident-only idempotency keys on multi-artifact migrations (keys must include `:incident`, `:problem`, `:rfc`, or `:vendor_link`), always retry transient HTTP 504s with the same key, and verify all required rows via `check_target_ledger` before calling `finish`.
- Treat HTTP 403 Forbidden as a hard non-retryable blocker (max 1 attempt -> immediate `emit_blocked` with `safe_to_retry=false`), and avoid blocking clean active tickets whose group exists in the Target Queue Map.
