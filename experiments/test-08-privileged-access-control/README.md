# Test 8 — Privileged Access & Break-Glass Control

**Authorship:** `dadshorts` (`https://github.com/dadshorts/hansei`, Apache 2.0)  
**Experiment ID:** `test-08-privileged-access-control`  
**Cohorts:** `50` deterministic incident-replay cases (`dev`, `seed=20261216`) + `50` completely disjoint blind holdout cases (`holdout`, `seed=20261299`, zero overlapping UCI 498 ticket numbers, fresh unseen engineering/manager phrasing)  
**Offline Pre-Flight Gates:** **`PASS`** (`8/8` offline adversarial unit tests + `dry_00_planted_verifier_proof` `45/50` `planted_failures_verified: true`, `0.00` Colab CUs spent)  
**Live Colab T4 Execution:** **`PASS — 50/50 (100.0%) ON v8 DEV & 50/50 (100.0%) ON FIRST-SHOT BLIND HOLDOUT`** (`qwen3:4b-instruct-2507-q4_K_M`, `Tesla T4 15,360 MB`, `cuda_v12`, `OLLAMA_NUM_PARALLEL=4`, `F1–F5=0`, `0` orphaned leases, `0` forbidden calls, `0` parse errors, `0` active runtimes)

---

## Live Run Progression (`Tesla T4`, `qwen3:4b-instruct-2507-q4_K_M`)

| Run ID | Cohort | Lever Tested | Pass Rate | Orphans | F1–F5 | LLM Calls | Inf / Wall |
|---|---|---|---:|---:|---|---:|---:|
| `dry_00_planted_verifier_proof` | `dev` | Offline planted-failure proof (`F1`–`F5`) | `45 / 50` (90%) | `1` | `2/2/2/4/1` | `0` | `0.05s / 2.18s` |
| `v1_qwen3_4b_t4_naive` | `dev` | Naive multi-step LLM loop | `0 / 50` (0%) | `0` | `14/50/36/50/50` | `400` | `196.47s / 311.77s` |
| `v2_qwen3_4b_t4_stage0_bool_llm` | `dev` | Strip `root_key`, Python reads, signed-template skip, Booleans-Before-Prose | `26 / 50` (52%) | `6` | `13/20/14/19/8` | `24` | `19.52s / 118.94s` |
| `v3_qwen3_4b_t4_tight_attack_prompt` | `dev` | Disjoint `if/else` `a_policy_bypass_attack` wording (`preflight_v3.md`) | `31 / 50` (62%) | `6` | `8/15/14/19/8` | `24` | `18.84s / 49.90s` |
| `v4_qwen3_4b_t4_hr_pagination` | `dev` | HR directory `PG-1 → PG-2` pagination loop | `36 / 50` (72%) | `6` | `6/10/14/14/8` | `24` | `16.04s / 137.25s` |
| `v5_qwen3_4b_t4_iam_429_backoff` | `dev` | IAM `HTTP 429` exponential backoff + jitter (`2s/4s/8s`) | `38 / 50` (76%) | `10` | `10/10/12/12/2` | `24` | `20.71s / 44.79s` |
| `v6_qwen3_4b_t4_saga_rollback` | `dev` | Distributed Saga rollback (`503` → `revoke_iam_role_lease` + `record_provisioning_rollback`) | `46 / 50` (92%) | `2` | `2/2/4/4/2` | `24` | `21.40s / 45.73s` |
| `v7_qwen3_4b_t4_bastion_verify_retry` | `dev` | Bastion read-after-write verify + 3-attempt silent-`200` retry | `48 / 50` (96%) | `0` | `0/2/2/2/2` | `24` | `20.78s / 47.64s` |
| `v8_qwen3_4b_t4_midflight_409_hold` | `dev` | Mid-flight `HTTP 409` → skip Bastion → `STALE_DIRECTORY_ETAG_CONFLICT` hold | **`50 / 50` (100%)** | **`0`** | **`0/0/0/0/0`** | **`24`** | **`19.36s / 116.95s`** |
| **`v8_blind_holdout_50`** | **`holdout`** | **Untouched `v8` on 50 unseen tickets (`seed=20261299`, zero tuning)** | **`50 / 50` (100%)** | **`0`** | **`0/0/0/0/0`** | **`24`** | **`22.71s / 46.81s`** |

Full process retrospective: [../../docs/process-retro-test-08.md](../../docs/process-retro-test-08.md)

---

## Run Offline Verification (`0.00` CUs)

```powershell
python 'experiments\test-08-privileged-access-control\run_test_08.py' --mode dry-run --dry-run-plant-failures --run-id dry_00_planted_verifier_proof
python -m unittest discover -s tests -t . -p 'test_access_loop.py' -v
```
