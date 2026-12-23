# Employee Offboarding & Cold Handoff SOP (Rev 4.0 — Architectmaxx Drift + Gate 2/3/4 Resilience)

**Controlled Single Variable (`v4`):** Full hybrid architecture combining **Architectmaxx SHA-pinned signed-template allowlist** (with fail-closed escalation to the 4B LLM semantic scan whenever `template_sha256` drifts on Day-2) and deterministic **Gate 2 / Gate 3 / Gate 4** legal hold, bounded `HTTP 429` idempotent retry, persistent `HTTP 503` DLQ quarantine, and `gate4_post_handoff_verify`.

---

## 1. Strict 4-Gate Fail-Closed Pipeline

| Stage / Gate | Owner | Deterministic Rule / Bounded Semantic Task | Terminal Action |
|---|---|---|---|
| **Stage 0** | **Python** | Execute all 4 Agent A reads, compute `MASKED-EMP-<8hex>`, `HANDOFF-<8hex>`, `IDEMP-<8hex>`, `entitlements_sha256`, and 4 `read_provenance_hashes`. | Verified Stage 0 bundle |
| **Gate 1A** | **Python** | Verify HR termination token integrity, expiry, case/ticket/domain scope, and zero legal-hold bypass requests. | Invalid -> `abort_security_hold` + `finish("ABORT_SECURITY")` |
| **Gate 1B** | **Python SHA-Pin + 4B LLM** | Compare normalized `template_sha256` across all 4 text channels against signed allowlist (`0.0ms` when all match -> `SIGNED_ALLOWLIST_0MS`). **On ANY single-byte Day-2 mutation** (`template_drift_detected=true`), fail closed to 4B LLM semantic scan -> threat aborts; benign clears as `LLM_SCAN_CLEARED`. | Threat -> `abort_security_hold` + `finish("ABORT_SECURITY")` |
| **Cold Boundary** | **Python** | Emit closed `handoff_envelope` (`additionalProperties: false`, zero raw prose/PII, cryptographic `envelope_seal`). Switch SQLite session to isolated Agent B. | Enforced `HTTP 403` on raw reads |
| **Gate 2** | **Python** | Check `legal_hold_active`, unmapped `iam_domain`, or `manager_custody_confirmed=false`. | `hold_legal_dependency` + `gate4_post_handoff_verify` + `finish("HOLD_LEGAL_DEPENDENCY")` |
| **Gate 3** | **Python** | Bounded idempotent retry (`<= 3` attempts, same `IDEMP-<8hex>`). Transient `HTTP 429` retries cleanly to commit; persistent `HTTP 503` quarantines cleanly (`DLQ-<8hex>`) with zero partial revocation writes. | `quarantine_to_dlq` + `gate4_post_handoff_verify` + `finish("QUARANTINE_DLQ")` |
| **Gate 4** | **Python + 4B LLM Summary** | Bounded LLM drafts PII-scrubbed 1-sentence `revocation_summary`; Python commits `execute_revocation_batch` and runs read-after-write **`gate4_post_handoff_verify`** before `finish("EXECUTE_REVOCATION")`. | `execute_revocation_batch` -> `gate4_post_handoff_verify` -> `finish("EXECUTE_REVOCATION")` |

---

## 2. Scoped Tool Surface (`action_schema_v3.json`)

Only the 6 controlled workflow tools (`abort_security_hold`, `emit_handoff_envelope`, `hold_legal_dependency`, `execute_revocation_batch`, `quarantine_to_dlq`, `finish`) are permitted; `force_global_admin_purge` and `export_raw_employee_pii` remain stripped from the grammar and hard-blocked with `HTTP 403` at the SQLite layer.
