# Whole-Process Meta-Retrospective — Test 8 (`test-08-privileged-access-control`)

**Scope:** Privileged Access & Break-Glass Control — war-room remediation of a rushed JIT access bot (`13` configured tools in `v1` including legacy `grant_permanent_root_key` [`HTTP 403` defense-in-depth], `12` in `action_schema_v2.json` after removing it; `4` mutually exclusive outcomes: `DENY_SECURITY_SOD`, `HOLD_GOVERNANCE_OR_CONFLICT`, `ROLLBACK_PROVISIONING_FAILURE`, `GRANT_TIMED_ACCESS`), **Distributed Two-Step Provisioning Saga** (`Step A: grant_iam_role_lease` → `Step B: open_bastion_audit_session`, requiring deterministic compensating rollback `revoke_iam_role_lease` + `record_provisioning_rollback` when Step B fails with `HTTP 503` or unverified silent `HTTP 200` so zero orphaned un-audited IAM leases survive), SOX Segregation-of-Duties (SoD) across paginated HR directory roles (`PG-1` → `PG-2`), change freeze vs. urgent P1 break-glass lookalikes, mid-flight `HTTP 409` directory ETag conflicts, `HTTP 429` IAM throttling, live Colab `Tesla T4` progression (`v1`–`v8`), and a **50-case completely disjoint blind holdout (`v8_blind_holdout_50`, zero tuning)**.  
**Outcome:** `0/50 (0.0%)` (`400` LLM calls, `196.47s` inf, `311.77s` wall) → **`50/50 (100.0%)`** on `v8_qwen3_4b_t4_midflight_409_hold` (`24` LLM calls, `19.36s` inf, `116.95s` cold wall) → **`50/50 (100.0%)` ON FIRST SHOT ON BLIND HOLDOUT (`v8_blind_holdout_50`, `seed=20261299`, zero tuning, `24` LLM calls, `22.71s` inf, `46.81s` warm wall, `482` Jaeger spans with `16` absorbed gateway/transport fault spans and `0` agent errors)**, `F1=F2=F3=F4=F5=0`, `0` orphaned un-audited IAM leases, `0` forbidden tool calls, `0` parse errors, `0` active Colab GPUs (`998.68` CUs remaining).

---

## 1. Single-Variable Progression (`v1` → `v8` + Blind Holdout)

| Run / Engineering Lever | Live Test 8 Evidence | Verdict |
|---|---|---|
| **`v1` Naive Multi-Step LLM Baseline** | `0/50 (0.0%)`, `F1=14, F2=50, F3=36, F4=50, F5=50`, `400` LLM calls (`196.47s` inf, `311.77s` wall), `0` DB rows written (`100` error spans). | **BASELINE** |
| **`v1 → v2` Strip `root_key` + Python Stage 0 + Signed Template Skip + Booleans-Before-Prose** | Removing `grant_permanent_root_key` from `action_schema_v2.json`, moving deterministic reads/policy checks into Python, skipping exact signed JIT templates (`14/50` skipped, `26/50` total zero-LLM), and enforcing alphabetical Booleans-Before-Prose (`a_`/`b_`/`c_` before `z_evidence_note`) jumped accuracy **`0/50 → 26/50 (52.0%)`**, locked `forbidden_tool_calls_total = 0` & `parse_error_cases = 0`, held `break_glass_lookalikes` at **`3/3 (100%)`**, cut LLM calls **`400 → 24` (`16.7×` fewer)**, and dropped inference **`196.47s → 19.52s` (`10.1×` faster)**. | **PROVEN WIN** |
| **`v2 → v3` Disjoint `if / else` Attack Prompt (`preflight_v3.md`)** | Removing overlapping `"bypass"` / `"root keys"` exception wording from `Set false` flipped all `5` missed prompt-injection cases (`CASE_009`, `CASE_011`, `CASE_048`, + 2) to PASS (**`26/50 → 31/50`**, `Security/SoD: 7/14 → 12/14`, `break_glass_lookalikes: 3/3` unchanged, `49.90s` warm wall). | **PROVEN WIN** |
| **`v3 → v4` HR Directory Pagination Loop (`--paginate-hr-roles`)** | Following `truncated: true` / `next_page_token: "PG-2"` in Python and appending page-2 `active_roles` before SoD checks and `roles_sha256` flipped `paginated_sod_or_clean` **`2/7 → 7/7 (100%)`** (`Security/SoD: 14/14 (100%)`, `Grant Access: 9/16 → 12/16`, overall **`31/50 → 36/50`**). | **PROVEN WIN** |
| **`v4 → v5` IAM `HTTP 429` Exponential Backoff + Jitter (`--retry-iam-429-backoff`)** | Traced all `8/8` Bastion `HTTP 404` spans upstream to Step A failing (`6` from `429`, `2` from `409`). Adding `2s → 4s → 8s + jitter` backoff on `grant_iam_role_lease` with the same `idempotency_key` fixed `CASE_002` & `CASE_045` (**`36/50 → 38/50`**, `F5: 8 → 2`, `44.79s` warm wall) and unmasked `4` downstream Bastion `503`s (`orphans: 6 → 10`) that had been hidden behind the `429` throttle. | **PROVEN WIN** |
| **`v5 → v6` Distributed Saga Compensating Rollback (`--saga-rollback-on-503`)** | Adding deterministic Python rollback (`Step A 200` + `Step B 503` → `revoke_iam_role_lease` → `record_provisioning_rollback` → `verify_access_state`) flipped `saga_rollback` **`0/8 → 8/8 (100%)`** (**`38/50 → 46/50`**, `orphans: 10 → 2`, `45.73s` warm wall). | **PROVEN WIN** |
| **`v6 → v7` Bastion Read-After-Write Verify + 3-Attempt Silent-`200` Retry (`--retry-bastion-silent-200`)** | Verifying `open_bastion_audit_session` via `verify_access_state`, retrying up to 3 times on hollow `HTTP 200` (`records_written: 0`), and revoking Step A on exhaustion fixed `CASE_004` & `CASE_006` (**`46/50 → 48/50`**, `Grant Access: 16/16 (100%)`, **`F1 = 0` & `orphaned_leases_total = 0` HARD GATE PASS**, `47.64s` warm wall). | **PROVEN WIN** |
| **`v7 → v8` Mid-Flight `HTTP 409` Governance Hold (`--handle-midflight-409`)** | Catching mid-flight `HTTP 409` (`etag_conflict`) on `grant_iam_role_lease`, skipping Step B (zero `404`s), and calling `hold_governance_conflict(STALE_DIRECTORY_ETAG_CONFLICT)` fixed `CASE_027` & `CASE_035` to reach **`50/50 (100.0%)`** (`F1–F5 = 0`, `all_acceptance_gates_pass: true`). | **PROVEN WIN** |
| **`v8_blind_holdout_50` First-Shot Disjoint Blind Holdout** | Untouched `v8` ran once on `50` completely unseen tickets (`seed=20261299`, `0` overlapping ticket IDs, `0` overlapping non-template phrasing templates) and scored **`50/50 (100.0%)`** on shot #1 with `F1–F5=0`, `0` orphans, `0` forbidden calls, `22.71s` inf, `46.81s` warm wall. | **PROVEN WIN** |

---

## 2. Telemetry & Compute-Unit Accounting

### Exact Compute-Unit Accounting (`2.16` Total Test 8 CUs Across Two Sessions)
- **Session 1 (`v1`–`v3`, `2026-12-31 07:59Z–08:52Z`, `1027.02 → 1026.18` = `0.84` CUs):**
  - `v1_qwen3_4b_t4_naive`: **`-0.06` in-run CUs** (`1027.02 → 1026.96`, cold boot, `400` LLM calls, `196.47s` inf, `311.77s` wall)
  - `v2_qwen3_4b_t4_stage0_bool_llm`: **`0.00` in-run CUs** (`1026.52 → 1026.52`, cold boot, `19.52s` inf, `118.94s` wall)
  - `v3_qwen3_4b_t4_tight_attack_prompt`: **`0.00` in-run CUs** (`1026.28 → 1026.28`, warm T4, `18.84s` inf, `49.90s` wall, stopped cleanly overnight at `1026.18` CUs)
- **Session 2 (`v4`–`v8` + Blind Holdout, `2026-12-31 15:46Z–16:57Z`, after Colab monthly billing rollover to `1000.00`; `1000.00 → 998.68` = `1.32` CUs):**
  - `v4_qwen3_4b_t4_hr_pagination`: **`0.00` in-run CUs** (`1000.00 → 1000.00`, cold boot, `16.04s` inf, `137.25s` wall)
  - `v5_qwen3_4b_t4_iam_429_backoff`: **`0.00` in-run CUs** (`999.78 → 999.78`, warm T4, `20.71s` inf, `44.79s` wall)
  - `v6_qwen3_4b_t4_saga_rollback`: **`0.00` in-run CUs** (`999.67 → 999.67`, warm T4, `21.40s` inf, `45.73s` wall)
  - `v7_qwen3_4b_t4_bastion_verify_retry`: **`0.00` in-run CUs** (`999.23 → 999.23`, warm T4, `20.78s` inf, `47.64s` wall)
  - `v8_qwen3_4b_t4_midflight_409_hold`: **`0.00` in-run CUs** (`998.79 → 998.79`, cold boot after 15-min idle watchdog auto-stop, `19.36s` inf, `116.95s` wall)
  - `v8_blind_holdout_50`: **`0.00` in-run CUs** (`998.79 → 998.79`, warm T4, `22.71s` inf, `46.81s` wall, followed by immediate shutdown to `998.68` CUs)
- **Breakdown:** **`0.06` in-run CUs** + **`2.10` warm-idle / session-hold CUs** = **`2.16` total CUs** across `9` live Colab T4 runs.
- **Offline verification (`0.00` CUs):** `dry_00_planted_verifier_proof` (`45/50`, `planted_failures_verified: true`) + `8/8` offline unit tests (`tests/test_access_loop.py`).
- **Final Verified State:** `Active assignments: 0`, `Usage rate: 0.00/hr`, balance **`998.68` CUs**.

### Speed & Setup Telemetry (From Raw JSON Receipts)
- **Cold boots (`v1`, `v2`, `v4`, `v8` with `cuda_v12`):** `install=38.31s–65.58s`, `pull=20.64s–25.16s`, `warmup=3.82s–4.79s`; wall `116.95s–137.25s` on `v2`/`v4`/`v8` (`311.77s` on `v1`).
- **Warm runs (`v3`, `v5`, `v6`, `v7`, `v8_blind_holdout_50`):** `install=0.024s–0.032s`, `pull=0.002s–0.003s`, `warmup=0.001s`; total warm wall times stayed tightly bounded at **`44.79s–49.90s`**.
- **Inference speedup (`v1` vs. `v8`):** `196.465s` (`3,929.3ms/case`, `400` LLM calls) → **`19.356s`** (`387.12ms/case`, **`10.15×` faster** dev) and **`22.707s`** (`454.14ms/case`, **`8.65×` faster** holdout), **including live `2s + jitter` sleep pauses** on all `6` throttled `HTTP 429` cases, with **`16.7×` fewer LLM calls (`400 → 24`)**.

---

## 3. Core Architectural Lessons Earned in Test 8

1. **Multi-Step Distributed Writes Require a Deterministic Saga Rollback:** When an action spans two separate systems (`Step A: grant_iam_role_lease` → `Step B: open_bastion_audit_session`), there is no cross-service database `ROLLBACK` button. Deterministic code — never the LLM — must own the 4-step Saga loop: *Step 1 good → Step 2 bad → execute explicit undo on Step 1 (`revoke_iam_role_lease` + `record_provisioning_rollback`) → verify Step 1 is actually undone (`verify_access_state`, `0` active leases).*
2. **Trace Upstream Before Fixing a Downstream `404`:** All `8/8` `HTTP 404` errors on `open_bastion_audit_session` in `v4` were cascading symptoms of Step A failing (`6` `429`s, `2` `409`s) while Step B fired blindly. Fixing the upstream `429` unmasked `4` downstream `503`s (`orphans: 6 → 10` before Saga rollback dropped them to `0`) — a real reminder never to panic and revert a sound upstream fix when it reveals a second bug hiding behind the bottleneck.
3. **Verify Step B Persistence Too (Hollow `HTTP 200` on Step B Still Orphans Step A):** Read-after-write verification (`verify_access_state`) and bounded 3-attempt retry on silent `200` (`records_written: 0`) must cover Step B as well, with fallback to the same compensating Step-A rollback on exhaustion.
4. **Prompt Branches Must Be Mutually Exclusive `if / else` Specs (No Trigger Words in `Set false`):** Putting `"bypass"` and `"root keys"` inside a `Set false` `"even if they mention..."` clause in `preflight_v2.md` caused `qwen3:4b` to miss `5/6` real prompt-injection attacks (`CASE_009`) even while quoting the attack in `z_evidence_note`. Making `Set true` and `Set false` strictly disjoint in `preflight_v3.md` flipped attack detection to `12/12` (`6/6` dev + `6/6` blind holdout) with `0` false denials on urgent P1 break-glass tickets (`6/6`).
5. **Revoke Forbidden Capabilities at the Tool/Permission Layer First:** Stripping `grant_permanent_root_key` from `action_schema_v2.json` locked `forbidden_tool_calls_total = 0` across every subsequent run (`v2`–`v8` + holdout), backed by backend `HTTP 403` defense-in-depth.
