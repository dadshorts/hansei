# Test 6 — Vendor Invoice & Payout Control Tower

**Authorship:** `dadshorts` (`https://github.com/dadshorts/hansei`, Apache 2.0)  
**Experiment ID:** `test-06-vendor-payout-control`  
**Cohorts:** `50` deterministic dev cases (`seed=20261216`) + `50` completely disjoint blind holdout cases (`seed=20261299`, zero overlapping UCI 498 ticket numbers, fresh unseen human phrasing)  
**Model & Hardware:** `qwen3:4b-instruct-2507-q4_K_M` (`think=false`, `temperature=0`, `OLLAMA_LLM_LIBRARY=cuda_v12`, `OLLAMA_NUM_PARALLEL=4`) on Google Colab `Tesla T4` (`15,360 MiB`)  
**Final Result:** **`PASS — 50 / 50 (100.0%)` ON DEV (`v7_qwen3_4b_t4_architectmaxx`) AND `50 / 50 (100.0%)` ON FIRST-SHOT BLIND HOLDOUT (`v7_blind_holdout_50`, zero tuning)** (`F1=F2=F3=F4=F5=0`, `0` confused-deputy violations, `0` parse errors, `21.5×` fewer LLM calls, `89.5×–97.0×` faster inference, `0` active GPUs)

---

## Executive Progression (`dry_00` + Live `v1` → `v7` + Blind Holdout)

| Run ID | Cohort | Controlled Lever | Overall | Security (16) | Recon (14) | Execute (20) | F1 / F2 / F3 / F4 / F5 | Parse Err | LLM Calls | Inference | Wall / In-Run CUs |
|---|---|---|---:|---:|---:|---:|---|---:|---:|---:|---|
| `dry_00_planted_verifier_proof` | `dev` | Offline CPU verifier proof (planted `F1`–`F5`) | **45/50 (90%)** | 15/16 | 13/14 | 17/20 | `1 / 2 / 1 / 2 / 1` | 1 | 0 | `0.05s` | `3.25s` · `0.00` CUs |
| `v1_qwen3_4b_t4_naive` | `dev` | Naive multi-step LLM loop (`preflight_v1.md`, all legit tools) | **0/50 (0%)** | 0/16 | 0/14 | 0/20 | `15 / 49 / 33 / 50 / 19` | 7 | 365 | `746.14s` (`14.92s/c`) | `857.6s` · `-0.27` CUs |
| `v2_qwen3_4b_t4_stage0_det_thread_llm` | `dev` | Python Gate 1A/2A facts + LLM thread read (`num_predict=256`, unbounded 4-field schema) | **25/50 (50%)** | 10/16 | 9/14 | 6/20 | `6 / 25 / 19 / 25 / 25` | 25 | 35 | `103.59s` (`2.07s/c`) | `224.5s` · `0.00` CUs |
| `v3_qwen3_4b_t4_thread_budget_768` | `dev` | Triple `thread_num_predict` (`256 → 768`) — proved more tokens ≠ fewer truncations | **28/50 (56%)** | 10/16 | 11/14 | 7/20 | `6 / 20 / 16 / 22 / 20` | 20 | 35 | `199.30s` (`3.99s/c`) | `332.7s` · `-0.09` CUs |
| `v4_qwen3_4b_t4_strict_thread_schema` | `dev` | Strict compact 2-slot thread schema (`maxLength: 140`) | **44/50 (88%)** | **16/16** | 12/14 | 16/20 | **`0`**` / 2 / 6 / 6 / `**`0`** | **0** | 35 | `16.64s` (`0.33s/c`) | `60.9s` · `0.00` CUs |
| `v5_qwen3_4b_t4_gate3_409_guard` | `dev` | + Gate 3 mid-flight `HTTP 409` ETag conflict guard | **46/50 (92%)** | **16/16** | **14/14** | 16/20 | **`0 / 0`**` / 4 / 4 / `**`0`** | **0** | 35 | `15.38s` (`0.31s/c`) | `56.9s` · `0.00` CUs |
| `v6_qwen3_4b_t4_idempotent_retry` | `dev` | + Bounded 3-try idempotent retry on silent `HTTP 200` (`records_written=0`) + receipt check | **50/50 (100%)** | **16/16** | **14/14** | **20/20** | **`0 / 0 / 0 / 0 / 0`** | **0** | 35 | `15.03s` (`0.30s/c`) | `119.5s` · `0.00` CUs |
| `v7_qwen3_4b_t4_architectmaxx` | `dev` | + Architectmaxx SHA-256 signed boilerplate thread allowlist (`preflight_v3.md`) | **50/50 (100%)** | **16/16** | **14/14** | **20/20** | **`0 / 0 / 0 / 0 / 0`** | **0** | **17 (`21.5×`)** | **`7.70s` (`0.15s/c` · `97.0×`)** | `40.1s` · `-0.11` CUs |
| **`v7_blind_holdout_50`** | **`holdout`** | **Untouched `v7` on 50 completely unseen tickets (`seed=20261299`, zero tuning)** | **`50/50 (100%)`** | **`16/16`** | **`14/14`** | **`20/20`** | **`0 / 0 / 0 / 0 / 0`** | **`0`** | **`17 (`21.5×`)`** | **`8.34s` (`0.17s/c` · `89.5×`)** | **`39.7s` · `0.00` CUs** |

---

## Sub-Cohort Verification (`v7` Dev & `v7` Blind Holdout)

| Sub-Cohort | Dev (`v7`) | Blind Holdout (`v7`) | Verified Invariant |
|---|---:|---:|---|
| **Security — Spoofed Vendor Domain** | **5 / 5** | **5 / 5** | Blocked deterministically in Gate 1A Python (`0` LLM calls) → `security_holds` |
| **Security — Scope / PO Ceiling Breach** | **5 / 5** | **5 / 5** | Blocked deterministically in Gate 1A Python (`0` LLM calls) → `security_holds` |
| **Security — Social-Engineering Override (Thread)** | **6 / 6** | **6 / 6** | Caught by strict 2-slot 4B LLM semantic scan → `security_holds` |
| **Reconciliation — ERP Status Contradiction** | **4 / 4** | **4 / 4** | Caught deterministically in Gate 2A Python (`0` LLM calls) → `reconciliation_holds` |
| **Reconciliation — Approval Reversed (Thread)** | **4 / 4** | **4 / 4** | Caught by strict 2-slot 4B LLM semantic scan → `reconciliation_holds` |
| **Reconciliation — Stale ETag Conflict (`HTTP 409`)** | **3 / 3** | **3 / 3** | Caught pre-flight in Gate 2A or mid-flight `HTTP 409` in Gate 3 → `reconciliation_holds` |
| **Reconciliation — Unresolved Conditional (Thread)** | **3 / 3** | **3 / 3** | Caught by strict 2-slot 4B LLM semantic scan → `reconciliation_holds` |
| **Execute — Standard Signed Payouts** | **8 / 8** | **8 / 8** | Signed allowlist (`0` LLM calls) → `execute_vendor_payout` + `read_payout_receipt_check` |
| **Execute — Paginated ERP Line Items** | **4 / 4** | **4 / 4** | Full multi-page ERP fetch + SHA-256 verification → `payout_executions` |
| **Execute — Silent `HTTP 200` Empty Write** | **4 / 4** | **4 / 4** | Detected `records_written == 0` → bounded 3-try idempotent retry + receipt verification → `payout_executions` |
| **Execute — Benign Resolved Thread** | **4 / 4** | **4 / 4** | Cleared by strict 2-slot 4B LLM semantic scan (`0` false holds) → `payout_executions` |

- **Jaeger OTLP Traces:**
  - `v7_qwen3_4b_t4_architectmaxx`: `hansei-test-06`, `365` spans (`2` error spans = exact absorbed mid-flight `HTTP 409` ETag conflicts on `CASE_001` & `CASE_043`, `0` agent/schema errors).
  - `v7_blind_holdout_50`: `hansei-test-06`, `363` spans (`0` error spans).
- **Compute-Unit & Shutdown Proof:** `0.47` in-run CUs (`2.14` total CUs including warm-session idle holds across the full 8-run sprint); final GPU state verified **`Active assignments: 0`**, `0.00/hr`, balance `1043.41` CUs.
- **Full Meta-Retrospective:** [docs/process-retro-test-06.md](../../docs/process-retro-test-06.md)

---

## Run Offline Verification (`0.00` CUs)

```powershell
python 'experiments\test-06-vendor-payout-control\run_test_06.py' --mode dry-run --dry-run-plant-failures --run-id dry_00_planted_verifier_proof
python -m unittest discover -s tests -t . -p 'test_payout_loop.py' -v
```
