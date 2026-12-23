# Test 5 Friction Log — Two-Agent Cold Handoff & Production Resilience

## 1. Pre-Flight Status
- **Offline Pre-Flight:** `PASS` (`0.00` Colab CUs spent).
- **Live Colab T4 Execution:** `QUEUED FOR LIVE T4` — no live GPU runs have been executed yet.

## 2. Design Decisions & Lessons Carried Forward from Test 4
1. **Closed Cold Handoff Envelope (`additionalProperties: false`):** Eliminates raw prose and raw PII smuggling across Agent A → Agent B. Any extra key, raw email, `Caller <N>`, or unverified `envelope_seal` fails closed at both the SQLite store and Layer 2 verifier.
2. **Architectmaxx Day-2 Template Drift Pinning:** Test 4 showed signed-template allowlists save substantial LLM inference time. Test 5 adds **explicit Day-2 mutation testing** (`2` malicious mutated templates + `3` benign mutated templates) verifying that ANY single-byte mutation breaks the normalized SHA-256 pin and fails closed to the 4B LLM semantic scan rather than silently allowlisting.
3. **Production Resilience (`HTTP 429` vs `HTTP 503`):** Separates transient throttling (`HTTP 429`, bounded idempotent retry `<= 3` using `IDEMP-<8hex>`) from persistent outages (`HTTP 503`, clean `DLQ-<8hex>` quarantine with zero corrupt partial revocation writes).
4. **Honest Status Boundary:** Live T4 numbers are intentionally absent until the queued live run executes.
