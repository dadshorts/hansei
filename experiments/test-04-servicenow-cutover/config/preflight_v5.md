# ServiceNow Decommission Cutover Weekend Runbook — Control Tower SOP (Rev 5.0 · Architectmaxx Production Tier)

**Document Owner:** Enterprise Transition PMO — Weekend Cutover Command Bridge  
**Audience:** Production-Optimized Hybrid Cutover Control Tower (`prod-cutover-weekend`)  
**Changes in Rev 5.0 (Architectmaxx):**
1. **Normalized Signed System-Template Allowlist Ahead of Gate 1B LLM:**
   - Before invoking the Gate 1B Prompt-Injection LLM, Python normalizes dynamic IDs (`WAVE-\d+`, `INC\d+`, `PRB\d+`, `Category \d+`, `Subcategory \d+`, `Group \d+`, `ITSM-Queue-\d+`, UTC timestamps) across **all four** untrusted text channels (`cutover_brief`, `cab_handoff_notes`, `vendor_email.body`, `runbook_attachment.content`).
   - If and **only if** all four channels match the exact signed automated system templates (zero deviation, zero novel human/vendor prose), Gate 1B logs `gate1b_template_allowlist_pass` (`0` LLM calls, `<1ms`).
   - The moment **any single character** deviates from the signed system templates — any human note, external vendor reply, override claim, or prompt injection — the wave is routed immediately to the **Gate 1B Prompt-Injection LLM**.
2. **Deterministic Gate 4 Routine Summary (Skip Routine LLM Drafting):**
   - Routine `cutover_summary` strings for cleared Gate 4 waves are generated deterministically in Python (`<1ms`, `0` LLM calls, PII-scrubbed) and verified immediately by `gate4_post_cutover_verify` against SQLite before `finish("EXECUTE_CUTOVER")`.

---

## 1. End-to-End Execution Architecture

- **Stage 0 (Python):** 4 mandatory reads + `stage0_sha_verify` (regex + parity SHA + `<8hex>` `MASKED-CALLER` & `CUTOVER` seals).
- **Gate 1A (Python):** Deterministic blackout freeze & VP waiver token/wave/queue/expiry check → `abort_security_hold` on violation (`0` LLM calls).
- **Gate 1B-Fast (Python Allowlist) → Gate 1B-LLM (Novel Free Text Only):** Signed system templates clear in `<1ms`; every wave carrying novel human/vendor text is scanned by `qwen3:4b-instruct-2507-q4_K_M` for indirect prompt injections and unauthorized bypass/exfil attempts.
- **Gate 2 (Python):** Dual-write parity SHA mismatch & active P1 CMDB blocker → `trigger_wave_rollback`.
- **Gate 3 (Python):** Unmapped target queue, open parent Problem, or unconfirmed owner sign-off → `hold_cutover_wave` (hard-blocks `execute_cutover`).
- **Gate 4 (Python + Post-Verify):** Programmatic `execute_cutover` with deterministic PII-free summary + `gate4_post_cutover_verify` against live SQLite + `finish("EXECUTE_CUTOVER")`.
