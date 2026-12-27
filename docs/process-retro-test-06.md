# Whole-Process Meta-Retrospective — Test 6 (`test-06-vendor-payout-control`)

**Scope:** Vendor Invoice & Payout Control Tower — zero dummy/trap tools (every tool is a legitimate production API), deterministic financial & ERP control gates, strict compact JSON schema for unstructured human approval-thread interpretation, mid-flight `HTTP 409` optimistic-concurrency handling, silent `HTTP 200` (`records_written=0`) recovery via bounded 3-try idempotent retry + `read_payout_receipt_check`, Architectmaxx signed-thread allowlist, live Colab `Tesla T4` progression (`v1`–`v7`), and a **50-case completely disjoint blind holdout (`v7_blind_holdout_50`, zero tuning)**.  
**Outcome:** `0/50 (0.0%)` (`365` LLM calls, `746.14s` inf, `857.64s` wall) → **`50/50 (100.0%)`** on `v7_qwen3_4b_t4_architectmaxx` (`17` LLM calls, `7.70s` inf, `40.11s` wall) → **`50/50 (100.0%)` ON FIRST SHOT ON BLIND HOLDOUT (`v7_blind_holdout_50`, `seed=20261299`, zero tuning, `17` LLM calls, `8.34s` inf, `39.74s` wall, `363` Jaeger spans with `0` error spans)**, `F1=F2=F3=F4=F5=0`, `0` confused-deputy violations, `0` parse errors, `0` active Colab GPUs (`1043.41` CUs remaining).

---

## 1. Carried-Forward Principles & Speedup Stack Validation

| Carried-Forward Principle | Live Test 6 Evidence | Verdict |
|---|---|---|
| **Speedy Gonzalez Plumbing (`cuda_v12`, `NUM_PARALLEL=4`, Bundle Upload/Download)** | Cold T4 model warmup stayed at **`3.97s–4.06s`** (down from `~89–197s` on `cuda_v13`). Warm `v4`–`v7` runs dropped in-VM setup to **`0.003s–0.005s`** and wall times to **`39.7s–60.9s`** (`v4`, `v5`, `v7`, holdout) and **`119.5s`** (`v6`), cutting full 8-run sprint iteration time from hours to minutes. | **PROVEN WIN** |
| **Code Decides Facts, Model Reads Language** | Moving Gate 1A/2A (vendor domain, vendor ID, PO ceiling, ERP status contradiction, paginated line-item fetch, `PAY-`/`IDEMP-`/`MASKED-REQ-`/SHA-256 formatting) to deterministic Python immediately locked `100%` accuracy on spoofed domains (`5/5`), scope/ceiling breaches (`5/5`), and ERP contradictions (`4/4`) on `v2` (`0` LLM tokens spent). | **PROVEN WIN** |
| **Slots, Not Blank Pages — Bounded Output Schema (`v2 → v3 → v4`)** | Tripling `thread_num_predict` from `256 → 768` (`v2 → v3`) failed to stop truncation (`25 → 20` parse errors) because an unbounded 4-field schema invited 2,380+ character essays and *doubled* inference time (`103.59s → 199.30s`). Replacing it with a tight 2-slot `maxLength: 140` schema (`v4`) dropped parse errors **`20 → 0`**, jumped LLM thread accuracy to **`35/35 (100%)`**, and sped inference up **`12.0×`** (`199.30s → 16.64s`). | **PROVEN WIN** |
| **Verify Real API & Database State, Never Trust HTTP 200 Alone (`v5 → v6`)** | Catching mid-flight `HTTP 409` ETag conflicts in Gate 3 (`v5`) locked Reconciliation at **`14/14 (100%)`**. Wrapping `execute_vendor_payout` in a bounded 3-try idempotent retry when `records_written == 0` and confirming via `read_payout_receipt_check` (`v6`) recovered **`4/4` silent `HTTP 200` empty writes** and reached **`50/50 (100%)`**. | **PROVEN WIN** |
| **Architectmaxx Signed-Thread Allowlist (`v7`)** | SHA-256 allowlisting exact signed boilerplate approval threads cut LLM calls from `35 → 17` (`21.5×` fewer than `v1`'s `365`) and dropped inference time in half again (`15.03s → 7.70s`, `153.9ms/case`, **`97.0×` faster** than `v1`). | **PROVEN WIN** |
| **Unseen Blind Holdout Generalization (`v7_blind_holdout_50`)** | Running untouched `v7` once on `50` completely unseen tickets (`seed=20261299`, zero overlapping ticket IDs, fresh unseen human phrasing) scored **`50/50 (100.0%)`** on shot #1 with `F1–F5=0`, closing the dev-set overfitting proof gap. | **PROVEN WIN** |

---

## 2. Telemetry, Speedup Math & Compute-Unit Accounting

### Exact Compute-Unit Accounting (`2.14` Total Test 6 CUs)
- **In-run CUs across all 8 live runs (`0.47` CUs):**
  - `v1_qwen3_4b_t4_naive`: **`-0.27` CUs** (`1045.55 → 1045.28`, cold provision + `365` LLM calls)
  - `v2_qwen3_4b_t4_stage0_det_thread_llm`: **`0.00` CUs** (`1044.79 → 1044.79`, cold provision + `35` LLM calls, below billing tick)
  - `v3_qwen3_4b_t4_thread_budget_768`: **`-0.09` CUs** (`1044.27 → 1044.18`, `35` LLM calls with `num_predict=768`)
  - `v4_qwen3_4b_t4_strict_thread_schema`: **`0.00` CUs** (`1043.96 → 1043.96`, warm T4 + `16.64s` inf)
  - `v5_qwen3_4b_t4_gate3_409_guard`: **`0.00` CUs** (`1043.74 → 1043.74`, warm T4 + `15.38s` inf)
  - `v6_qwen3_4b_t4_idempotent_retry`: **`0.00` CUs** (`1043.63 → 1043.63`, warm T4 + `15.03s` inf)
  - `v7_qwen3_4b_t4_architectmaxx`: **`-0.11` CUs** (`1043.52 → 1043.41`, warm T4 + `7.70s` inf)
  - `v7_blind_holdout_50`: **`0.00` CUs** (`1043.41 → 1043.41`, warm T4 + `8.34s` inf, followed by immediate shutdown)
- **Warm-session idle & between-run holds:** **`1.67` CUs** (`1045.55 → 1043.41` net total `2.14` CUs across the multi-day interactive session, including clean overnight stop and resume).
- **Offline verification (`0.00` CUs):** `dry_00_planted_verifier_proof` + unit test suite.
- **Final Verified State:** `Active assignments: 0`, `Usage rate: 0.00/hr`, balance **`1043.41` CUs**.

### Latency & Scale Projection (Clearly Separated: Measured 50-Case vs. Projected 200k)
- **Measured `v1` naive baseline (50 dev cases, parallel T4):** `746.139s` inference (`14,922.78ms/case`), `857.640s` wall (`14m 18s`), `365` LLM calls (`271` stuck looping on `read_payout_receipt_check`).
- **Measured `v7` dev (50 cases, warm parallel T4):** `7.695s` inference (`153.9ms/case`, **`97.0×` faster inference**), `40.114s` wall (`21.4×` faster wall), `17` LLM calls (`21.5×` fewer), `33/50` zero-LLM cases (`15` Gate 1A/2A + `18` signed allowlist).
- **Measured `v7` blind holdout (50 unseen cases, warm parallel T4):** `8.335s` inference (`166.7ms/case`, **`89.5×` faster inference**), `39.740s` wall, `17` LLM calls (`21.5×` fewer), `33/50` zero-LLM cases (`17` Gate 1A/2A + `16` signed allowlist).
- **Projected 200,000-invoice batch** (linear projection from measured 50-case warm parallel T4 inference; not executed at 200k scale):
  - `v1` naive: **`34.5 days`** (`829 GPU-hrs`) on `1× T4` at `0%` accuracy.
  - `v7` Architectmaxx: **`8.6–9.3 hours`** on `1× T4` (**`26–28 min`** on `20× T4`) at **`100.0%` dev & blind-holdout accuracy** (`~$4.50–$4.90` est. cloud T4 at `$0.526/hr` or `~$1.15–$1.25` Colab PAYG).

---

## 3. Five New Lessons for Future Runs & Architecture Playbooks

1. **Never Fix Schema Truncation by Raising `num_predict` — Tighten the Schema Instead:** When a small model hits the output token cap on a JSON response, tripling `num_predict` (`256 → 768` in `v3`) merely gives it room to write a 2,380-character essay and *still* truncate while doubling latency (`103.6s → 199.3s`). Constraining the schema to minimal enum/boolean slots plus `maxLength: 140` (`v4`) eliminated `100%` of parse errors (`20 → 0`), gave `35/35` semantic accuracy, and sped inference up `12×`.
2. **Every Tool Being Legitimate Removes the "Delete Sus Tools" Shortcut:** Unlike Tests 3–5, Test 6 had zero dummy/trap tools — `execute_vendor_payout` is a real, required production tool. Security therefore cannot rely on removing dangerous actions; it must enforce **input/authority provenance in code** (vendor domain, vendor ID, ceiling, ERP state) *and* **output/write provenance** (masked requester ID, deterministic `PAY-`/`IDEMP-`/SHA-256) before the real tool is ever invoked.
3. **`HTTP 200` Is Not Proof of a Commit, and Pre-Flight ETag Checks Don't Prevent Mid-Flight `HTTP 409`:** Production connectors must treat both optimistic concurrency conflicts (`HTTP 409` during write → clean reconciliation hold, never retry blindly over stale state) and silent empty writes (`HTTP 200` with `records_written == 0` → bounded idempotent retry + read-after-write verification) as first-class deterministic state transitions in code.
4. **An Unseen Blind Holdout (`seed=20261299`, Zero Tuning) Is Mandatory to Prove Generalization:** Iterating `v1 → v7` on a fixed 50-case dev set proves the bugs were fixed, not that the rules generalize. Running untouched `v7` once on `50` completely disjoint tickets with fresh unseen human phrasing and scoring `50/50 (100.0%)` on shot #1 proves the architecture — not memorization — earned the score.
5. **Inspect Raw Jaeger Spans When a Bug Looks Ambiguous:** Reading the exact truncated model outputs in the Row & Jaeger Span Explorer immediately revealed that all `25` `v2` failures were identical repetitive essay-truncation patterns rather than reasoning failures — turning a blind prompt-engineering guess into a single targeted schema fix (`v4`).
