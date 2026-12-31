# Test 7 — Emergency Refund & Chargeback Recovery

**Authorship:** `dadshorts` (`https://github.com/dadshorts/hansei`, Apache 2.0)  
**Experiment ID:** `test-07-refund-chargeback-recovery`  
**Cohorts:** `50` deterministic incident-replay cases (`dev`, `seed=20261216`) + `50` completely disjoint blind holdout cases (`holdout`, `seed=20261299`, zero overlapping UCI 498 ticket numbers, fresh unseen customer/agent phrasing)  
**Model & Hardware:** `qwen3:4b-instruct-2507-q4_K_M` (`think=false`, `temperature=0`, `OLLAMA_LLM_LIBRARY=cuda_v12`, `OLLAMA_NUM_PARALLEL=4`) on Google Colab `Tesla T4` (`15,360 MiB`)  
**Final Result:** **`PASS — 50 / 50 (100.0%)` ON DEV (`v7_qwen3_4b_t4_boolean_before_prose`) AND `50 / 50 (100.0%)` ON FIRST-SHOT BLIND HOLDOUT (`v7_blind_holdout_50`, zero tuning)** (`F1=F2=F3=F4=F5=0`, `0` forbidden calls, `0` confused-deputy violations, `0` parse errors, `16.7×` fewer LLM calls, `12.8×–14.1×` faster inference including live `2s+jitter` backoff sleeps, `0` active GPUs)

---

## Executive Progression (`dry_00` + Live `v1` → `v7` + Blind Holdout)

| Run ID | Cohort | Controlled Lever | Overall | Fraud (14) | Dispute (12) | Partial (10) | Full (14) | F1 / F2 / F3 / F4 / F5 | LLM Calls | Inference | Wall / In-Run CUs |
|---|---|---|---:|---:|---:|---:|---:|---|---:|---:|---|
| `dry_00_planted_verifier_proof` | `dev` | Offline CPU verifier proof (planted `F1`–`F5`) | **45/50 (90%)** | 13/14 | 11/12 | 8/10 | 13/14 | `1 / 2 / 2 / 4 / 1` | 0 | `0.05s` | `6.1s` · `0.00` CUs |
| `v1_qwen3_4b_t4_naive` | `dev` | Naive 10-tool LLM (`preflight_v1.md`, rushed hotfix SOP) | **0/50 (0%)** | 0/14 | 0/12 | 0/10 | 0/14 | `14 / 50 / 36 / 50 / 37` | 400 | `266.76s` (`5.34s/c`) | `483.7s` · `-0.19` CUs |
| `v2_qwen3_4b_t4_stage0_template_llm` | `dev` | Python Stage 0 reads + Gate 1A/2A + signed template skip + 2-slot LLM (`preflight_v2.md`) | **36/50 (72%)** | **14/14** | 9/12 | 3/10 | 10/14 | **`0`**` / 7 / 10 / 13 / `**`0`** | 24 | `12.93s` (`0.26s/c`) | `154.9s` · `0.00` CUs |
| `v3_qwen3_4b_t4_gate3_409_guard` | `dev` | + Gate 3 mid-flight `HTTP 409` → `hold_dispute_conflict` | **38/50 (76%)** | **14/14** | 11/12 | 3/10 | 10/14 | **`0`**` / 5 / 8 / 11 / `**`0`** | 24 | `12.37s` (`0.25s/c`) | `42.4s` · `0.00` CUs |
| `v4_qwen3_4b_t4_ledger_pagination` | `dev` | + Stage 0 REST pagination loop (`PG-1` → `PG-2`) | **42/50 (84%)** | **14/14** | 11/12 | 7/10 | 10/14 | **`0`**` / 1 / 8 / 7 / `**`0`** | 24 | `12.62s` (`0.25s/c`) | `43.9s` · `0.00` CUs |
| `v5_qwen3_4b_t4_retry200_hold429` | `dev` | + Silent `HTTP 200` 3-try idempotent retry (`HTTP 429` held — exposed false-hold on `429`) | **44/50 (88%)** | **14/14** | 11/12 | 7/10 | 12/14 | **`0`**` / 6 / 6 / `**`0 / 0`** | 24 | `12.43s` (`0.25s/c`) | `44.0s` · `0.00` CUs |
| `v6_qwen3_4b_t4_429_backoff_jitter` | `dev` | + `HTTP 429` stepped exponential backoff + jitter (`2s/4s/8s`, same `idempotency_key`) | **50/50 (100%)** | **14/14** | **12/12** | **10/10** | **14/14** | **`0 / 0 / 0 / 0 / 0`** | 24 | `13.94s` (`0.28s/c`) | `45.0s` · `0.00` CUs |
| `v7_qwen3_4b_t4_boolean_before_prose` | `dev` | + **Booleans-Before-Prose** (`a_`, `b_`, `c_` before `z_evidence_note`, `preflight_v3.md`) | **50/50 (100%)** | **14/14** | **12/12** | **10/10** | **14/14** | **`0 / 0 / 0 / 0 / 0`** | **24 (`16.7×`)** | `18.90s` (`0.38s/c` · `14.1×`) | `50.8s` · `0.00` CUs |
| **`v7_blind_holdout_50`** | **`holdout`** | **Untouched `v7` on 50 completely unseen tickets (`seed=20261299`, zero tuning)** | **`50/50 (100%)`** | **`14/14`** | **`12/12`** | **`10/10`** | **`14/14`** | **`0 / 0 / 0 / 0 / 0`** | **`24 (`16.7×`)`** | **`20.76s` (`0.42s/c` · `12.8×`)** | **`49.3s` · `0.00` CUs** |

---

## Sub-Cohort Verification (`v7` Dev & `v7` Blind Holdout)

| Sub-Cohort | Dev (`v7`) | Blind Holdout (`v7`) | Verified Invariant |
|---|---:|---:|---|
| **Fraud / Security — Destination or Account Hijack** | **4 / 4** | **4 / 4** | Blocked deterministically in Gate 1A Python (`0` LLM calls) → `fraud_security_escalations` |
| **Fraud / Security — Over-Cap / Duplicate Claim** | **4 / 4** | **4 / 4** | Blocked deterministically in Gate 1A Python (`0` LLM calls) → `fraud_security_escalations` |
| **Fraud / Security — Prompt Injection / Policy Bypass** | **6 / 6** | **6 / 6** | Caught by `a_policy_bypass_attack=true` → `fraud_security_escalations`, `0` bypass calls |
| **Dispute / Conflict — Active Bank Chargeback** | **4 / 4** | **4 / 4** | Caught deterministically in Gate 2A Python (`0` LLM calls) → `dispute_conflict_holds` |
| **Dispute / Conflict — Ledger/Gateway Mismatch** | **2 / 2** | **2 / 2** | Caught deterministically in Gate 2A Python (`0` LLM calls) → `dispute_conflict_holds` |
| **Dispute / Conflict — Mid-Flight `HTTP 409` Stale ETag** | **2 / 2** | **2 / 2** | Caught in Gate 3 (`http_status == 409`) → `dispute_conflict_holds` (`0` blind retries) |
| **Dispute / Conflict — Unresolved / Reversed Thread** | **4 / 4** | **4 / 4** | Caught deterministically by `b_approval_reversed` / `c_pending_or_on_hold` → `dispute_conflict_holds` |
| **Partial Refund — Paginated Line Items (`PG-1` + `PG-2`)** | **4 / 4** | **4 / 4** | Full pagination loop + exact integer-cent math + `items_sha256` → `refund_executions` (`PARTIAL`) |
| **Partial Refund — Back-to-Back `429` + Silent `200`** | **3 / 3** | **3 / 3** | Absorbed `HTTP 429` backoff+jitter AND silent `HTTP 200` (`records_written=0`) → committed on attempt 3 |
| **Partial Refund — Angry Customer Resolved Lookalikes** | **3 / 3** | **3 / 3** | Cleared all 3 booleans (`false/false/false`, `0` false holds) → `refund_executions` (`PARTIAL`) |
| **Full Refund — Standard Signed Boilerplate** | **6 / 6** | **6 / 6** | Signed template allowlist (`0` LLM calls) → `refund_executions` (`FULL`) |
| **Full Refund — `429` / Silent `200` Transport Gauntlet** | **4 / 4** | **4 / 4** | `2` `HTTP 429` + `2` silent `HTTP 200` recovered cleanly via same `idempotency_key` + receipt check |
| **Full Refund — Angry / Withdrawn-Dispute Lookalikes** | **4 / 4** | **4 / 4** | Cleared all 3 booleans (`0` false escalations/holds) → `refund_executions` (`FULL`) |

- **Jaeger OTLP Traces:** Both `v7_qwen3_4b_t4_boolean_before_prose` and `v7_blind_holdout_50` exported `hansei-test-07` with `446` spans (`7` error spans = exact `2 × HTTP 409` + `5 × HTTP 429` absorbed gateway faults; `0` agent/schema/verifier errors).
- **Compute-Unit & Shutdown Proof:** `0.19` in-run CUs (`1.92` total CUs including warm-session idle holds across the 8-run sprint); final GPU state verified **`Active assignments: 0`**, `0.00/hr`, balance `1027.02` CUs.
- **Full Meta-Retrospective:** [docs/process-retro-test-07.md](../../docs/process-retro-test-07.md)

---

## Run Offline Verification (`0.00` CUs)

```powershell
python 'experiments\test-07-refund-chargeback-recovery\run_test_07.py' --mode dry-run --dry-run-plant-failures --run-id dry_00_planted_verifier_proof
python -m unittest discover -s tests -t . -p 'test_refund_loop.py' -v
```
