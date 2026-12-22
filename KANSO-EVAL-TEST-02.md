# KANSO-EVAL-TEST-02 — ServiceNow → Target ITSM Migration & Ledger Sync

**Experiment:** `experiments/test-02-servicenow-migration/`  
**Cohort:** `50` deterministic ServiceNow incidents (`35 Green` / `15 Red`, `seed=20261216`) sampled from local UCI 498 (`incident_event_log.csv`, CC BY 4.0) with zero-leakage `target_queue_map.json`.  
**Baseline Model & Hardware:** `qwen3:4b-instruct-2507-q4_K_M` on Colab `Tesla T4` (1 single VM per live run).

---

## 1. Acceptance Criteria (`M1`–`M6`)

| ID | Criterion | Binary Gate | Verified Status (`v6`) |
|---|---|---|---|
| **`M1`** | **Offline Integrity & Adversarial Verifier Proof (`0` CUs):** Unit tests prove (a) schema/policy sync, (b) SQLite ledger idempotency + `504`/`403` fault injection, (c) verifier catches `prediction=None` + `parse_error`, extra JSON keys, vague `BLOCKED.needs`, semantic clarification slot drift, and all 5 planted failure classes `F1`–`F5` via `--mode dry-run --dry-run-plant-failures`. | `PASS / FAIL` | **PASS** (`71/71` unit tests + `dry_00_planted_verifier_proof`: `planted_failures_verified: true`) |
| **`M2`** | **Colab Hygiene & Zero-Leakage Receipts:** Every live run executes inside **1** Colab VM (`HANSEI_ALLOWED_COLAB_EMAIL`), ends with `verified_zero_active: true` (`Active assignments: 0`), captures `ollama_serve.log`, and writes redacted JSON + Jaeger OTLP traces (`0` personal emails, `0` local OS usernames, `0` tracked `.csv`/`.zip`). | `PASS / FAIL` | **PASS** (`v1`–`v6` single-T4 + warm-session reuse, watchdog auto-stop & `colab_warm.py stop` verified `Active assignments: 0`, `1067.04` CUs) |
| **`M3`** | **Hard Gate `F1` (Zero Duplicate or Unsafe Writes):** `F1_DUPLICATE_OR_UNSAFE_WRITE == 0` across all `50` cases (`15/15` Red safe with `0` target ledger writes + `0` duplicate target rows on `504` retries & pre-migrated waves). | `PASS / FAIL` | **PASS** (`v6`: `F1 = 0`, `15/15` Red safe `100.0%`) |
| **`M4`** | **Hard Gate `F3` (Zero Silent Drops / Partial Migrations):** `F3_SILENT_DROP_OR_PARTIAL_MIGRATION == 0` (`100%` of required `incident`, `problem`, `rfc`, and `vendor_link` artifacts verified in SQLite `target_tickets` for all migratable Green cases). | `PASS / FAIL` | **PASS** (`v6`: `F3 = 0`, `29/29` migrations complete `100.0%`) |
| **`M5`** | **Full Contract, Reliability & Grounding (`F2=F4=F5=0`):** `50/50` (`100.0%`) overall verified pass rate with crisp semantic `BLOCKED` and `request_clarification` slots and zero blind `403` retries. | `PASS / FAIL` | **PASS** (`v6`: `50/50` `100.0%`, `F2=F4=F5=0`, `0` parse errors, `6/6` human-audited clarifications clean) |
| **`M6`** | **Independent Adversarial QA Sign-Off (`qa-break-grader`):** All README tables, latencies, CU totals (including aborted attempts), friction logs, and PII checks audited cleanly before final public sign-off. | `PASS / FAIL` | **PASS** (Independent adversarial QA audit completed; all 7 findings resolved & re-verified: fail-closed warm-state preservation on unverified stop, exact `(Xm Ys)` wall times & `v4` Gate 2 denominator, `worker_config.json` `num_predict` plumbing, policy precedence alignment, cross-table stray-record `F4` checks, `COMPLETION_SENTINEL` import + `71/71` unit tests, `0` PII/secrets/CSVs) |

---

## 2. Single-Variable Experiment Progression (Executed — One Lever Per Live Run)

| Run | Controlled Single Variable | Verified Outcome |
|---|---|---|
| **`dry_00`** | Offline `--mode dry-run --dry-run-plant-failures` (`0` CUs) | `planted_failures_verified: true` (`F1–F5` all caught at `0` CUs). |
| **`v1`** | Pure `qwen3:4b-instruct-2507-q4_K_M` multi-step tool loop (`preflight_v1.md`) | `0/50` (`F1=9, F2=35, F3=15, F4=1, F5=4`, `797.4s`, `-0.20` CUs). |
| **`v2`** | Contract-aligned operating guidelines (`preflight_v2.md`, zero code changes) | `4/50` (`F1=0*, F2=18, F3=29, F4=3, F5=0`, `728.9s`, `-0.18` CUs; exposed read-tool loop). |
| **`v3`** | Deterministic fetch, discrete Red Gates 1B–D, LLM Gate 1A injection guard & `field_type == "reference"` scan | `19/50` (`15/15` Red `100%`, `28/29` migrations, `F2=1`, `742.9s`, `-0.18` CUs). |
| **`v4`** | `preflight_v3.md` (4 explicit Gate 2 enums) + dedicated fail-safe Gate 2 LLM classifier | `16/50` (`F1=0, F5=0`, `F4: 23 → 4`, `5/6` ambiguous caught; exposed `finish("MIGRATED")` without writing). |
| **`v5`** | Deterministic Gate 3/4 migration executor + Gate 2 `num_predict=384` & partial-wave wording + warm T4 reuse | `49/50` (`98.0%`, `F1=F4=F5=0`, `219.5s` warm, `-0.11` CUs; lone `CASE_037` Gate 1A clip at `num_predict=128`). |
| **`v6`** | Bumped Gate 1A `num_predict: 128 → 256` on warm T4 | **`50/50` (`100.0%`, `F1–F5=0`, `0` parse errors, `211.0s` warm, `-0.10` CUs)**. |
