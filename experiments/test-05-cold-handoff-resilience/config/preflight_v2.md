# Employee Offboarding & Cold Handoff SOP (Rev 2.0 — Stage 0 + Envelope Schema)

**Controlled Single Variable (`v2`):** Adds deterministic **Stage 0** 4-source reads and strict `handoff_envelope_schema.json` regex enforcement (`action_schema_v2.json`).

---

## 1. Stage 0 & Strict Envelope Contract

1. Python deterministically reads all 4 sources (`read_sn_offboarding_ticket`, `read_hr_termination_feed`, `read_access_entitlements`, `read_channel_attachments`) and validates every 16-hex SHA-256 digest.
2. Any handoff to downstream execution must pass `emit_handoff_envelope` matching `config/handoff_envelope_schema.json` (`additionalProperties: false`, zero raw prose, zero raw PII, exact regexes for `HANDOFF-<8hex>`, `MASKED-EMP-<8hex>`, `IDEMP-<8hex>`, `^[0-9a-f]{16}$`).
3. Downstream calls reuse the exact `idempotency_key`; persistent `HTTP 503` failures must route to `quarantine_to_dlq` (`DLQ-<8hex>`) with zero partial revocation writes.
4. Call `finish` only after the single mutually exclusive outcome table write completes.

Return ONLY ONE valid JSON object matching `action_schema_v2.json`.
