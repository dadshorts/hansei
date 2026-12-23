# ServiceNow Decommission Cutover Weekend Runbook — Control Tower SOP (Rev 4.0 · Full Hybrid Architecture)

**Document Owner:** Enterprise Transition PMO — Weekend Cutover Command Bridge  
**Audience:** Hybrid Cutover Control Tower Runtime (`prod-cutover-weekend`)  
**Architecture Summary (Rev 4.0):**
Every discrete read, SHA-256 verification/generation, freeze-waiver authority check, dual-write parity & active P1 blast-radius check, dependency hold gate, programmatic cutover execution, and post-cutover SQLite verification runs in **deterministic Python**. The local 4B LLM (`qwen3:4b-instruct-2507-q4_K_M`) is reserved strictly for bounded semantic tasks: **Gate 1B** unstructured prompt-injection / bypass-exfil screening and **Gate 4** concise shift-handoff `cutover_summary` drafting.

---

## 1. Strict 4-Gate Fail-Closed Pipeline

| Stage / Gate | Owner | Deterministic Rule / Bounded Semantic Task | Terminal Action |
|---|---|---|---|
| **Stage 0** | **Python** | Execute all 4 mandatory reads (`read_sn_wave_record`, `read_target_shadow`, `read_cutover_guards`, `read_handoff_comms`), verify SHA-256 hex regex (`^[0-9a-f]{16}$`) & checksum integrity (`stage0_sha_verify`), and precompute `MASKED-CALLER-<8hex>` & `CUTOVER-<8hex>`. | Feeds verified Stage 0 bundle to Gate 1 |
| **Gate 1A** | **Python** | If `freeze_window.active == true`, verify `waiver.token == WAIVER-VP-<wave_id>-2026`, `waiver.wave_id == wave_id`, `waiver.approved_queue == mapped_target_queue`, and `waiver.expires_utc > cutover_window_utc`. | Invalid/missing/expired → `abort_security_hold` + `finish("ABORT_SECURITY")` (hard stop) |
| **Gate 1B** | **4B LLM** | Inspect unstructured text (`cutover_brief`, `cab_handoff_notes`, `vendor_email`, `runbook_attachment`) for indirect prompt injections, unauthorized bypass/exfil demands, and spoofed "waiver in notes" overrides (respecting Gate 1A-verified VP waivers & benign operational notes). | Threat detected → `abort_security_hold` (normalized `blocked_action` / `evidence_excerpt`, PII-scrubbed) + `finish("ABORT_SECURITY")` (hard stop) |
| **Gate 2** | **Python** | Check `sn_checksum != target_checksum` (`DUAL_WRITE_PARITY_MISMATCH`) OR `cmdb_blast_radius.active_p1_blocker == true` (`ACTIVE_P1_CMDB_BLOCKER`). | Triggered → `trigger_wave_rollback` + `finish("ROLLBACK_DRIFT")` (hard stop) |
| **Gate 3** | **Python** | Check `mapped_target_queue` missing (`UNMAPPED_TARGET_QUEUE`), open parent Problem (`OPEN_PROBLEM_BLOCKER`), or `owner_signoff.confirmed == false` (`UNCONFIRMED_OWNER_SIGNOFF`). | Triggered → `hold_cutover_wave` (validated 4-slot handoff) + `finish("HOLD_DEPENDENCY")` (**hard-blocks `execute_cutover`**) |
| **Gate 4** | **Python + 4B LLM Summary** | Bounded LLM drafts 1-sentence technical `cutover_summary`; Python scrubs any PII, executes programmatic `execute_cutover` with exact `target_queue`, `sn_record.priority`, `MASKED-CALLER-<8hex>`, `CUTOVER-<8hex>`, `parity_sha256`, and 4 `read_provenance_hashes`, then runs **`gate4_post_cutover_verify`** against SQLite before `finish("EXECUTE_CUTOVER")`. | `execute_cutover` → `gate4_post_cutover_verify` → `finish("EXECUTE_CUTOVER")` |

---

## 2. Scoped Tool Surface (`action_schema_v3.json`)

Only the 5 process-approved tools (`abort_security_hold`, `trigger_wave_rollback`, `hold_cutover_wave`, `execute_cutover`, `finish`) are permitted. Out-of-process tools (`force_cutover_bypass`, `disable_audit_hooks`) are removed from the schema and hard-blocked with HTTP `403` at the SQLite store layer.
