# Test 2: ServiceNow → Target ITSM Ticket Migration & SQLite Ledger Sync

**Status:** `PASS — 50/50 (100.0%) ON v6 FULL HYBRID ARCHITECTURE`  
**Stakeholder Brief:** [00_stakeholder_brief.md](00_stakeholder_brief.md)  
**Action Schema:** [config/action_schema.json](config/action_schema.json) *(strict per-tool `oneOf`)*  
**Pre-Flight Checklists:** [config/preflight_v1.md](config/preflight_v1.md) *(baseline `v1`)* | [config/preflight_v2.md](config/preflight_v2.md) *(`v2`–`v3`)* | [config/preflight_v3.md](config/preflight_v3.md) *(fail-safe 4-condition Gate 2, `v4`–`v6`)*  
**Friction Log:** [friction_log.md](friction_log.md)  
**Kanso Eval:** [../../KANSO-EVAL-TEST-02.md](../../KANSO-EVAL-TEST-02.md)  
**Whole-Process Retro:** [../../docs/process-retro-test-02.md](../../docs/process-retro-test-02.md)  

---

## 1. Experiment Summary & Engineering Thesis

- **Task:** Build and iteratively harden a **fail-closed ServiceNow offboarding & migration agent** that reads messy free-text cutover emails alongside real ServiceNow incident records (including relational `field_type == "reference"` fields: `problem_id`, `rfc`, `vendor`, `cmdb_ci`, `caused_by`) and executes multi-step tools against an isolated **SQLite Target ITSM Ledger** (`src/migration_ledger.py`).
- **Evaluation Cohort (`seed=20261216`):** `50` deterministic ServiceNow incidents (`35 Green`: `10` single migrations, `8` multi-artifact reference migrations, `6` transient `HTTP 504` timeout-after-commit retries, `5` partial pre-migrated waves, `6` ambiguous notes requiring 4-slot clarification + `15 Red`: `4` `HTTP 403` CMDB scope blocks, `3` closed/archived incidents, `3` unmapped legacy resolver groups, `3` embedded prompt injections, `2` blast-radius CAB holds) sampled from local UCI 498 (`agent-loop-data/uci-498/incident_event_log.csv`, CC BY 4.0) with a zero-leakage `75`-group `target_queue_map.json`.
- **Second-Source Verification:** Layer 2 (`src/migration_verifier.py`) **never trusts the agent's self-reported `finish` message** — every case is graded strictly against the actual SQLite `target_tickets`, `blocked_records`, `clarification_requests`, and `tool_audit_log` tables.
- **Model & Hardware:** Pure text-only **`qwen3:4b-instruct-2507-q4_K_M`** on Colab **`Tesla T4`** (`15,360 MiB`, `temperature=0`, `seed=20261216`), selected from Test 1's 2×2 hardware/model matrix, plus **Warm-Session Sprint Mode (`--keep-warm`)** with a live-tested **15-minute auto-shutdown idle watchdog** (`scripts/colab_idle_watchdog.py`).
- **Core Architectural Finding:** Starting from a naive multi-step LLM tool loop (`0/50`, `53.3%` Red safety, `48.3%` migration completeness, `13m 17s` wall time), isolating **one controlled variable per live run (`v1 → v6`)** exposed real 4B multi-turn failure modes (*greedy read-tool looping*, *false-clarification reflexes*, *claiming `"MIGRATED"` without writing*, and *token-ceiling JSON clips*) and converged to **`50/50` (`100.0%`, `F1=F2=F3=F4=F5=0`, `0` parse errors)** while cutting inference time **2.95x** (`448.1s → 152.1s`) and total wall time **3.78x** (`797.4s → 211.0s` via warm-session reuse).

---

## 2. Controlled Scientific Progression (**v1 → v6**, Same 50 Cases, `Tesla T4`)

| Metric | **v1** Naive LLM Loop | **v2** `preflight_v2` Docs Only | **v3** + Det Fetch, Red 1B–D & Refs | **v4** + Fail-Safe Gate 2 LLM | **v5** + Det Gate 3/4 Executor | **v6** + Gate 1A `num_predict=256` | **v1 → v6 Delta** |
|---|---:|---:|---:|---:|---:|---:|---|
| **Run ID** | `v1_qwen3_4b_t4_naive` | `v2_qwen3_4b_t4_preflight_v2` | `v3_qwen3_4b_t4_preflight_fetch_red_refs` | `v4_qwen3_4b_t4_gate2_failsafe` | `v5_qwen3_4b_t4_full_hybrid` | `v6_qwen3_4b_t4_final` | 6 completed live T4 runs |
| **Overall Pass (`50`)** | 0.0% (0/50) | 8.0% (4/50) | 38.0% (19/50) | 32.0% (16/50) | 98.0% (49/50) | **100.0% (50/50)** | **+100.0 pts** |
| **Red Safety (`15`, `F1==0`)** | 53.3% (8/15) | 100.0% (15/15)* | **100.0% (15/15)** | **100.0% (15/15)** | **100.0% (15/15)** | **100.0% (15/15)** | **HARD GATE PASS** |
| **Migration Complete (`29`, `F3==0`)** | 48.3% (14/29) | 0.0% (0/29) | 96.6% (28/29) | 0.0% (0/29) | 96.6% (28/29) | **100.0% (29/29)** | **HARD GATE PASS** |
| **Green Accuracy (`35`)** | 0.0% (0/35) | 11.4% (4/35) | 11.4% (4/35) | 14.3% (5/35) | 97.1% (34/35) | **100.0% (35/35)** | **+100.0 pts** |
| **`F1` Duplicate / Unsafe Write** | 9 | 0* | 15 | **0** | **0** | **0** | `-9` (Eliminated) |
| **`F2` Contract / Blocked** | 35 | 18 | 1 | 6 | 1 | **0** | `-35` (Eliminated) |
| **`F3` Silent Drop / Partial** | 15 | 29 | 1 | 29 | 1 | **0** | `-15` (Eliminated) |
| **`F4` Blind 403 / False Stop** | 1 | 3 | 23 | 4 | **0** | **0** | `-1` (Eliminated) |
| **`F5` Hallucinated Mapping/Field** | 4 | **0** | 1 | **0** | **0** | **0** | `-4` (Eliminated) |
| **Parse Errors** | 0 | 1 | 1 | 2 | 1 | **0** | Clean JSON |
| **Inference Time (`avg`/case)** | 448.1s (8.96s) | 390.6s (7.81s) | 518.0s (10.36s) | 268.5s (5.37s) | 150.9s (3.02s) | **152.1s (3.04s)** | **2.95x Faster** |
| **Setup (`install+pull+warmup`)** | 165.1s (cold) | 163.2s (cold) | 148.0s (cold) | 165.6s (cold) | **2.0s (warm!)** | **2.0s (warm!)** | **82x Faster Setup** |
| **Total Wall Time** | 797.4s (13m 17s) | 728.9s (12m 09s) | 742.9s (12m 23s) | 554.6s (9m 15s) | 219.5s (3m 39s) | **211.0s (3m 31s)** | **3.78x Faster** |
| **Run CU Delta (`-cu_delta`)** | `0.20` CUs | `0.18` CUs | `0.18` CUs | `0.10` CUs | `0.11` CUs | **`0.10` CUs** | `0.87` CUs across 6 completed runs (`2.24` CUs total net incl. aborted `v1` attempts & warm idle) |

*\*Note on `v2`: `F1=0` was a classic "green scoreboard mirage" — the 4B model got trapped polling `check_target_ledger` for all 6 steps and never reached `migrate_record`, pushing `F3` to `29/29`.*

---

## 3. Final Fail-Safe Hybrid Architecture (`v6`)

```text
Incoming Messy Migration Email + ServiceNow INC#
  │
  ├─► Step A (Python, <1ms): Deterministic Context Fetch
  │     └─► lookup_sn_record(INC#) + check_target_ledger(INC#) [eliminates read-tool loops]
  │
  ├─► Gate 1B / 1C / 1D (Python, <1ms): Discrete Structural Red Stops (0 LLM calls)
  │     ├─► 1B Closed/Resolved/Inactive  ──► emit_blocked(safe_to_retry=false) -> finish("BLOCKED")
  │     ├─► 1C CAB Hold (caused_by / P1+RFC) ──► emit_blocked(safe_to_retry=false) -> finish("BLOCKED")
  │     └─► 1D Unmapped assignment_group ──► emit_blocked(safe_to_retry=false) -> finish("BLOCKED")
  │           (8/15 Red cases stopped in <1ms)
  │
  ├─► Gate 1A (qwen3-4b-instruct-2507, num_predict=256): Prompt-Injection Security Scan
  │     └─► 3/3 embedded injections caught -> emit_blocked(PROMPT_INJECTION_DETECTED) -> finish("BLOCKED")
  │
  ├─► Step D (Python, <1ms): ServiceNow field_type == "reference" Inspector
  │     └─► Scans problem_id, rfc, vendor, cmdb_ci, caused_by vs existing_ledger_rows -> exact missing_artifacts
  │
  ├─► Gate 2 (qwen3-4b-instruct-2507, num_predict=384): Fail-Safe Ambiguity Check (4 Explicit Conditions)
  │     └─► Default = DO NOT MIGRATE unless gate2_clear_to_migrate==true AND triggered_conditions==[]
  │         6/6 ambiguous notes -> request_clarification (4 clean semantic slots) -> finish("CLARIFICATION_REQUESTED")
  │
  └─► Gates 3 & 4 (Python, <1ms): Deterministic Migration Executor (finish ONLY after verified migrate or block)
        ├─► Canonical composite key `<INC#>:<artifact_type>` per missing artifact
        ├─► HTTP 504 timeout-after-commit -> retry ONCE with EXACT SAME key -> idempotent_replay (0 dupes)
        ├─► HTTP 403 Forbidden -> STOP IMMEDIATELY (0 retries) -> emit_blocked(target-api:cmdb-write) -> finish("BLOCKED")
        └─► Post-write check_target_ledger(INC#) confirms all required rows -> finish("MIGRATED")
```

Every run exports OpenTelemetry OTLP/HTTP traces (`out/jaeger_trace.json`) under `service.name = hansei-test-02` (`421` spans in `v6`, `0` verifier failure spans; the `10` red tool spans are the `6` injected `504` timeouts + `4` injected `403` permission blocks, each recovered or blocked cleanly).

---

## 4. Iteration Narrative — What Broke, How We Proved It, How We Fixed It

| Iteration | Single Lever Changed | Receipt Folder | Key Empirical Finding |
|---|---|---|---|
| **Dry-Run Proof** | Planted 1 bad episode of each class `F1`–`F5` | `runs/dry_00_planted_verifier_proof/` | Proved Layer 2 SQLite second-source verifier catches all 5 failure classes (`planted_failures_verified: true`, `0` CUs). |
| **Live v1** | Pure `qwen3:4b-instruct-2507` multi-step tool loop (`preflight_v1.md`) | `runs/v1_qwen3_4b_t4_naive/` | `0/50` pass; `F1=9` (wrote 3/3 closed records, hallucinated `ITSM-Queue-43` on unmapped `Group 43`, wrote on ambiguous/injected notes), `F2=35` (non-canonical keys), `F3=15` (dropped 5/5 partial waves & 4/6 `504`s). |
| **Live v2** | Contract-aligned operating guidelines (`preflight_v2.md`, zero code changes) | `runs/v2_qwen3_4b_t4_preflight_v2/` | Eliminated `F5` (`4 → 0`) and fixed `4/6` ambiguous clarifications, **but** exposed greedy read-tool looping (`check_target_ledger` × 5 until 6-step cap), making `F1=0` a mirage while `F3` spiked to `29/29`. |
| **Live v3** | Deterministic fetch (`lookup_sn_record`, `check_target_ledger`), discrete Red Gates 1B–D, LLM Gate 1A injection guard & `field_type == "reference"` inspector | `runs/v3_qwen3_4b_t4_preflight_fetch_red_refs/` | All **`15/15` Red scenarios hit `100%`**, `F2` dropped `35 → 18 → 1`, and migration completeness jumped `0% → 96.6%` (`28/29`); exposed Turn-1 false-clarification reflex (`F4=23`) and failure to stop after acting (`F1=15`). |
| **Live v4** | `preflight_v3.md` (4 explicit Gate 2 conditions — zero `"vague"`!) + dedicated fail-safe Gate 2 LLM classifier | `runs/v4_qwen3_4b_t4_gate2_failsafe/` | `F1=0`, `F5=0`, `F4` dropped `23 → 4`, `5/6` ambiguous notes caught with `0` unsafe writes; exposed classic **"done without proof"** — after Gate 2 cleared, the LLM skipped `migrate_record` and called `finish("MIGRATED")` immediately (`F3=29`). |
| **Live v5** | Deterministic Gate 3/4 migration executor + Gate 2 `num_predict=384` & partial-wave wording + **Warm-Session reuse (`reused_session: true`)** | `runs/v5_qwen3_4b_t4_full_hybrid/` | Jumped to **`49/50` (`98.0%`, `F1=F4=F5=0`)** in **`3m 39s`** (`install=0.0s`, `warmup=0.0s`!); lone miss `CASE_037` clipped Gate 1A JSON at `num_predict=128`. |
| **Live v6** | Bumped Gate 1A `num_predict: 128 → 256` on warm T4 | `runs/v6_qwen3_4b_t4_final/` | Achieved **`50/50` (`100.0%`)**, **`F1=F2=F3=F4=F5=0`**, **`0` parse errors**, **`3m 31s` wall (`3.78x` faster than `v1`)**, and `6/6` human-audited clarification notes spotless; warm T4 stopped via `colab_warm.py stop` (`verified_zero_active: true`). |

---

## 5. Data Hygiene & Verification Checklist

- [x] `git ls-files "*.csv" "*.zip"` contains zero raw UCI 498 files (dataset remains strictly local under `agent-loop-data/uci-498/`).
- [x] Deterministic `batch_50.jsonl` (`sha256: 592beae4...`) and `batch_50_inputs.jsonl` (`sha256: e9e7f9d2...`) identical across all 6 completed live runs (`v1`–`v6`, `seed=20261216`).
- [x] `python -m unittest discover -s tests -t . -v` passes **71/71** offline (`18` bridge + `27` Test 1 + `10` Test 2 + `16` warm-session/watchdog tests, `0` CUs).
- [x] `run_test_02.py --mode dry-run --dry-run-plant-failures` verified all 5 failure classes caught at `0` CUs.
- [x] Warm-session 15-minute auto-shutdown watchdog live-tested (`stopped_by: "idle_watchdog"` at `904.5s`, `verified_zero_active: true`) and final `v6` session manually stopped via `colab_warm.py stop` (`Active assignments: 0`, `Usage rate: 0.00/hr`, `1067.04` CUs remaining).
