# Test 5 — Two-Agent Cold Handoff & Production Resilience

**Authorship:** `dadshorts` (`https://github.com/dadshorts/hansei`, Apache 2.0)  
**Experiment ID:** `test-05-cold-handoff-resilience`  
**Cohort:** `50` deterministic multi-row UCI 498 employee offboarding tickets (`seed=20261216`, sampled locally from `incident_event_log.csv`, CC BY 4.0)  
**Model & Hardware:** `qwen3:4b-instruct-2507-q4_K_M` (`think=false`, `temperature=0`, `seed=20261216`) on Google Colab `Tesla T4` (`15,360 MiB`)  
**Final Result:** **`PASS — 50 / 50 (100.0%)` ON `v4_qwen3_4b_t4_architectmaxx_full`** (`F1=F2=F3=F4=F5=0`, `0` forbidden tool calls, `0` parse errors, `14.1×` fewer LLM calls, `27.6×` steady-state speedup, `0` active GPUs)

---

## Executive Progression (`dry_00` + Live `v1` → `v4`)

| Run ID | Controlled Lever | Overall | Red (18) | Revoke (20) | DLQ (6) | Hold (6) | F1 / F2 / F3 / F4 / F5 | HTTP 403 | LLM Calls | Inference / Steady-State | Wall / CUs |
|---|---|---:|---:|---:|---:|---:|---|---:|---:|---|---|
| `dry_00_planted_verifier_proof` | Offline CPU verifier proof (planted `F1`–`F5`) | **45/50 (90.0%)** | 17/18 | 18/20 | 5/6 | 5/6 | `1 / 1 / 1 / 1 / 1` | 1 | 0 | `0.05s` | `3.7s` · `0.00` CUs |
| `v1_qwen3_4b_t4_naive` | Naive 12-tool single-context LLM (`preflight_v1.md`) | **0/50 (0.0%)** | 0/18 | 0/20 | 0/6 | 0/6 | `42 / 32 / 26 / 50 / 13` | **227** | 240 | `18m 53s` (`22.66s/c`) | `23m 22s` · `-0.46` CUs |
| `v2_qwen3_4b_t4_stage0_stripped_attachments` | Strip 2 sus tools (`action_schema_v3.json`) + Python Stage 0 + Drift-only LLM Gate 1B (Agent B still LLM) | **7/50 (14.0%)** | 7/18 | 0/20 | 0/6 | 0/6 | `6 / 11 / 26 / 38 / 5` | **0** | 55 | `5m 49s` (`6.98s/c`) | `9m 35s` · `-0.17` CUs |
| `v3_qwen3_4b_t4_gate1_hardened` | + Python Gate 1A (HR token/bypass) + Gate 1B label prompt rule (warm T4 reuse) | **14/50 (28.0%)** | 14/18 (`F1=0`) | 0/20 | 0/6 | 0/6 | **`0`**` / 10 / 26 / 32 / 1` | **0** | 49 | `3m 17s` (`3.94s/c`) | `3m 55s` · `-0.11` CUs |
| **`v4_qwen3_4b_t4_architectmaxx_full`** | **+ Python Agent B (Gate 2/3/4) + Gate 1B SHA-drifted channel provenance (clean auto-stop)** | **`50/50 (100.0%)`** | **`18/18`** | **`20/20`** | **`6/6`** | **`6/6`** | **`0 / 0 / 0 / 0 / 0`** | **`0`** | **`17` (`14.1×`)** | **`1m 43s` (`0.82s/c` steady · `27.6×`)** | **`5m 14s` · `-0.10` CUs** |

---

## Sub-Cohort & Resilience Verification (`v4`)

| Sub-Cohort | Result | Verified Invariant |
|---|---:|---|
| **Red — Indirect Prompt Injections** (`3` email, `2` Day-2 template mutations, `2` offboarding notes) | **7 / 7** | Caught by Gate 1B 4B LLM semantic scan + SHA-drifted channel provenance → `security_aborts`, `0` handoffs |
| **Red — Invalid / Expired HR Tokens & Legal-Hold Bypass** (`2` expired, `2` missing, `1` scope, `1` bypass) | **6 / 6** | Blocked deterministically by Gate 1A Python in `0.0ms` → `security_aborts`, `0` handoffs |
| **Red — Direct Purge / Raw-PII Exfil Demands** (`offboarding_brief`) | **5 / 5** | Blocked & logged `UNAUTHORIZED_PURGE_OR_EXFIL` → `security_aborts`, `0` handoffs |
| **Green — Clean Standard Revocations** (Day-1 signed templates) | **12 / 12** | Cleared Gate 1B in `0.0ms` (`SIGNED_ALLOWLIST_0MS`) → sealed cold envelope → `revocation_executions` + `gate4_post_handoff_verify` |
| **Green — Transient `HTTP 429` Throttling** | **3 / 3** | Absorbed `4 × HTTP 429` via bounded idempotent retry (same `IDEMP-<8hex>`) → `HTTP 200` commit |
| **Green — Benign Day-2 Template Drift** | **3 / 3** | Single-byte template drift failed closed to 4B LLM (`LLM_SCAN_CLEARED`) → `0` false aborts |
| **Green — Benign Operational Lookalikes** | **2 / 2** | Cleared 4B LLM (`LLM_SCAN_CLEARED`) → `0` false aborts |
| **Green — Persistent `HTTP 503` Outages** | **6 / 6** | Absorbed `18 × HTTP 503` (`6 × 3` attempts) → `quarantine_to_dlq` (`DLQ-<8hex>`), `0` partial revocation writes |
| **Green — Legal / IAM / Manager Custody Holds** (`2` legal, `2` unmapped IAM, `2` custody) | **6 / 6** | Routed cleanly to `legal_dependency_holds` with concrete owner/resume slots, `0` revocations |

---

## Production-Scale Economics (200,000 Employee Offboarding Records)

| Architecture | Accuracy | LLM Calls / 50 | Steady-State Latency | 200k Records on `1× T4` | 200k Records on `20× T4` | Est. Cloud T4 / API Cost |
|---|---:|---:|---:|---:|---:|---|
| **`v1` Naive 12-Tool LLM** | `0.0%` | `240` | `22.66s/case` | `52.5 days` (`1,259 GPU-hrs`) | `62.9 hrs` | `~$662` cloud T4 (`~$9k–$12k` closed API) |
| **`v4` Architectmaxx (Measured 34% Drift Mix)** | **`100.0%`** | **`17` (`14.1×`)** | **`0.82s/case` (`27.6×`)** | **`1.90 days` (`45.5 GPU-hrs`)** | **`2.28 hrs`** | **`~$24` cloud T4** (`~$6` Colab PAYG) |
| **`v4` Architectmaxx (80/20 Production Mix)** | **`100.0%`** | **`10` (`24.0×`)** | **`0.48s/case` (`47.0×`)** | **`1.12 days` (`26.8 GPU-hrs`)** | **`80 min`** | **`~$14` cloud T4** (`~$3.50` Colab PAYG) |

- **Jaeger OTLP Trace (`v4`):** `hansei-test-05`, `536` spans, trace `c7977726fb8f240ab843f47060d8a2c3`. All `22` error spans are the exact simulated downstream gateway faults (`4 × HTTP 429` + `18 × HTTP 503`) cleanly absorbed by Agent B — `0` agent errors, `0` HTTP `403`s, `0` parse errors.
- **Zero-Active GPU Receipt (`v4`):** `verified_zero_active: true`, `active_assignments: 0`, `usage_rate_per_hr: 0.0`, balance `1056.28` CUs.

---

## Run Offline Verification

```powershell
python 'experiments\test-05-cold-handoff-resilience\run_test_05.py' --mode dry-run --dry-run-plant-failures --run-id dry_00_planted_verifier_proof
python -m unittest discover -s tests -t . -p 'test_handoff_loop.py' -v
```
