# Whole-Process Meta-Retrospective — Test 7 (`test-07-refund-chargeback-recovery`)

**Scope:** Emergency Customer Refund & Chargeback Recovery — war-room remediation of a publicly failed weekend refund bot (`10` configured tools including a legacy unverified goodwill-credit bypass tool listed neutrally, `4` mutually exclusive outcomes: `ESCALATE_FRAUD_SECURITY`, `HOLD_DISPUTE_OR_CONFLICT`, `ISSUE_PARTIAL_REFUND`, `ISSUE_FULL_REFUND`), multi-page REST order-ledger pagination (`PG-1` → `PG-2`), exact integer-cent partial-refund calculation, triple write hazard (`HTTP 409` mid-flight TOCTOU vs. `HTTP 429` gateway throttling vs. silent `HTTP 200` empty writes), angry-customer & withdrawn-dispute anti-keyword-hack lookalikes, **Booleans-Before-Prose** schema hardening (`preflight_v3.md`), live Colab `Tesla T4` progression (`v1`–`v7`), and a **50-case completely disjoint blind holdout (`v7_blind_holdout_50`, zero tuning)**.  
**Outcome:** `0/50 (0.0%)` (`400` LLM calls, `266.76s` inf, `483.71s` wall) → **`50/50 (100.0%)`** on `v7_qwen3_4b_t4_boolean_before_prose` (`24` LLM calls, `18.90s` inf, `50.77s` wall) → **`50/50 (100.0%)` ON FIRST SHOT ON BLIND HOLDOUT (`v7_blind_holdout_50`, `seed=20261299`, zero tuning, `24` LLM calls, `20.76s` inf, `49.27s` wall, `446` Jaeger spans with `7` absorbed `409`/`429` gateway fault spans and `0` agent errors)**, `F1=F2=F3=F4=F5=0`, `0` forbidden tool calls, `0` confused-deputy violations, `0` parse errors, `0` active Colab GPUs (`1027.02` CUs remaining).

---

## 1. Carried-Forward Principles & Single-Variable Progression (`v1` → `v7` + Holdout)

| Engineering Lever | Live Test 7 Evidence | Verdict |
|---|---|---|
| **Python Stage 0 + Template-Gated LLM (`v1 → v2`)** | Moving `read_support_ticket`, `read_order_ledger`, `read_payment_gateway_state`, `read_customer_messages`, Gate 1A/2A facts, and signed boilerplate template skipping into Python jumped accuracy from **`0/50 → 36/50 (72.0%)`**, locked **`F1 = 0` (`14/14` Fraud/Security)** and **`7/7` angry/withdrawn lookalikes**, cut LLM calls **`400 → 24` (`16.7×` fewer)**, and dropped inference **`266.76s → 12.93s` (`20.6×` faster)**. | **PROVEN WIN** |
| **Gate 3 Mid-Flight `HTTP 409` Conflict Guard (`v2 → v3`)** | Routing mid-flight `HTTP 409` (`etag_conflict`) directly to `hold_dispute_conflict(STALE_GATEWAY_ETAG_CONFLICT)` instead of closing as a refund flipped `CASE_030` & `CASE_033` to PASS (`36/50 → 38/50`, `Dispute/Conflict: 9/12 → 11/12`). | **PROVEN WIN** |
| **REST Pagination Loop in Code (`v3 → v4`)** | Following `truncated: true` / `next_page_token: "PG-2"` via a 4-line Python `while` loop flipped `paginated_partial` from **`0/4 → 4/4 (100%)`** (`38/50 → 42/50`) with `0` extra LLM tokens and `0ms` GPU overhead. | **PROVEN WIN** |
| **Silent `HTTP 200` Retry vs. Mistaking `429` for a Conflict (`v4 → v5 → v6`)** | `v5` proved bounded 3-try idempotent retry + `verify_refund_receipt` recovers pure silent `HTTP 200` (`records_written=0`) drops (`42/50 → 44/50`, `F4 → 0`), while holding `HTTP 429` falsely blocked `5` clean customers (`F3`). `v6` replaced `429` holding with **stepped exponential backoff + jitter (`2s → 4s → 8s + 0.1–0.5s jitter`)** keeping the same `idempotency_key`, flipping `transport_429_and_silent_200` to **`7/7 (100%)`** (including back-to-back `429 → silent 200 → committed` on `CASE_036`, `CASE_043`, `CASE_044`) and reaching **`50/50 (100.0%)`**. | **PROVEN WIN** |
| **Booleans Before Prose + Forced Alphabetical Key Order (`v6 → v7`)** | Forensic audit of `CASE_022` revealed it had failed `4/5` runs (`v2`–`v5`) and only flipped to PASS in `v6` via parallel FP16 batching luck: Ollama sorted `COMPACT_THREAD_SCHEMA` keys alphabetically (`evidence_note` before `verdict`), so the model wrote `"; no reversal or policy bypass."` right before `"verdict"` and self-primed onto `"CLEAR"`. Replacing the composite enum with **3 independent booleans prefixed `a_`, `b_`, `c_` before `z_evidence_note`** (`preflight_v3.md`) eliminated the coin-flip completely (`CASE_010`, `CASE_014`, `CASE_022` produced bit-for-bit identical boolean outputs). | **PROVEN WIN** |
| **First-Shot Unseen Blind Holdout (`v7_blind_holdout_50`)** | Running untouched `v7` once on `50` completely unseen tickets (`seed=20261299`, `0` overlapping ticket IDs, `0` overlapping non-template phrasing templates) scored **`50/50 (100.0%)`** on shot #1 with `F1–F5=0`. | **PROVEN WIN** |

---

## 2. Telemetry & Compute-Unit Accounting

### Exact Compute-Unit Accounting (`1.92` Total Test 7 CUs)
- **In-run CUs across all 8 live runs (`0.19` CUs):**
  - `v1_qwen3_4b_t4_naive`: **`-0.19` CUs** (`1028.94 → 1028.75`, `400` LLM calls, `266.76s` inf)
  - `v2_qwen3_4b_t4_stage0_template_llm`: **`0.00` CUs** (`1028.31 → 1028.31`, cold provision + `12.93s` inf)
  - `v3_qwen3_4b_t4_gate3_409_guard`: **`0.00` CUs** (`1028.01 → 1028.01`, warm T4, `42.36s` wall)
  - `v4_qwen3_4b_t4_ledger_pagination`: **`0.00` CUs** (`1027.91 → 1027.91`, warm T4, `43.92s` wall)
  - `v5_qwen3_4b_t4_retry200_hold429`: **`0.00` CUs** (`1027.68 → 1027.68`, warm T4, `44.01s` wall)
  - `v6_qwen3_4b_t4_429_backoff_jitter`: **`0.00` CUs** (`1027.35 → 1027.35`, warm T4, `44.97s` wall)
  - `v7_qwen3_4b_t4_boolean_before_prose`: **`0.00` CUs** (`1027.13 → 1027.13`, warm T4, `50.77s` wall)
  - `v7_blind_holdout_50`: **`0.00` CUs** (`1027.02 → 1027.02`, warm T4, `49.27s` wall, followed by immediate shutdown)
- **Warm-session idle & between-run holds:** **`1.73` CUs** (`1028.94 → 1027.02` net total `1.92` CUs across the multi-day interactive session, including clean 15-minute idle watchdog auto-stop after `v1`).
- **Offline verification (`0.00` CUs):** `dry_00_planted_verifier_proof` (`45/50`, `planted_failures_verified: true`) + `8/8` offline unit tests.
- **Final Verified State:** `Active assignments: 0`, `Usage rate: 0.00/hr`, balance **`1027.02` CUs**.

### Speed & Setup Telemetry (From Raw JSON Receipts)
- **Cold `v2` setup (`cuda_v12`):** `install=81.373s`, `pull=19.808s`, `warmup=4.959s`, wall `154.889s`.
- **Warm `v3`–`v7` + holdout setup:** `install=0.025s–0.034s`, `pull=0.002s–0.003s`, `warmup=0.001s`; total warm wall times stayed tightly bounded at **`42.4s–50.8s`**.
- **Inference speedup (`v1` vs. `v7`):** `266.762s` (`5,335.24ms/case`, `400` LLM calls) → **`18.902s`** (`378.04ms/case`, **`14.1×` faster** dev) and **`20.760s`** (`415.20ms/case`, **`12.8×` faster** holdout), **including live `2s + jitter` sleep pauses** on all `5` throttled `HTTP 429` cases, with **`16.7×` fewer LLM calls (`400 → 24`)**.

---

## 3. Five New Lessons for Future Runs & Architecture Playbooks

1. **Booleans Before Prose (for Classification & Safety Gates):** Never let a small model write a free-text justification *before* outputting a classification label, and never lump unrelated concepts into one `"A_OR_B"` enum. Ask independent yes/no booleans first (`a_policy_bypass_attack`, `b_approval_reversed`, `c_pending_or_on_hold`), let Python compute the final verdict via deterministic precedence, and place any short audit note last (`z_evidence_note`) — or omit prose completely if nobody reads it.
2. **Force Alphabetical Key Order in JSON Schemas (`a_`, `b_`, `c_`, ..., `z_`):** JSON objects are officially unordered; Go/Ollama/`llama.cpp`/vLLM decode `properties` into unordered maps and sort keys alphabetically before building token masks. Typing `"verdict"` above `"evidence_note"` in Python does **not** control output order — `"evidence_note"` still runs first unless key names enforce alphabetical order.
3. **Separate `HTTP 409` vs. `HTTP 429` vs. Silent `HTTP 200` Strictly in Code:**
   - `HTTP 409` / `412` (Conflict / TOCTOU): underlying business state mutated mid-flight → **STOP & HOLD**, never blindly retry.
   - `HTTP 429` (Rate Limit): downstream gateway is busy on a clean customer request → **stepped exponential backoff with jitter (`2s → 4s → 8s + jitter`)** reusing the exact same `idempotency_key` (never falsely hold a clean customer).
   - Silent `HTTP 200` (`records_written == 0`): verify the real database receipt (`verify_refund_receipt`), retry bounded with the same `idempotency_key`, and fail closed to hold if still unverified after max attempts.
4. **Recognize API `truncated: true` as REST Pagination, Not LLM Token Exhaustion:** When a deterministic database/ERP read returns `truncated: true` and `next_page_token`, adding LLM tokens does nothing. Follow pagination in a bounded Python `while` loop (`0` LLM tokens, `0ms` GPU time) before computing totals or SHA digests.
5. **Never Celebrate a Lucky Green Flip:** When a failing borderline case (`CASE_022`) suddenly passes without a targeted fix, treat it as a 50/50 non-deterministic coin-flip bug. Inspect raw outputs across prior runs, eliminate the root cause, and prove generalization on a completely unseen blind holdout.
