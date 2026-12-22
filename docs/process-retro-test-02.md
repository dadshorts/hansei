# Whole-Process Meta-Retrospective — Test 2 (`test-02-servicenow-migration`)

**Scope:** Build, live Colab T4 execution (`v1`–`v6`), Warm-Session Sprint Mode + 15-Minute Auto-Shutdown Watchdog, and Jaeger OTLP observability across Hansei Test 2.  
**Outcome:** `0/50 (0.0%)` → **`50/50 (100.0%)`**, `F1=F2=F3=F4=F5=0`, `0` parse errors, `71/71` offline unit tests PASS, `0` active Colab GPUs (`1067.04` CUs remaining).

---

## 1. Did Our Test 1 Meta-Retro Fixes Pay Off in Test 2?

| Test 1 Meta-Retro Upgrade | Live Test 2 Evidence | Verdict |
|---|---|---|
| **`60s` Startup Heartbeat + WS-Drop Fast-Fail (`ColabBridge`)** | Caught `RuntimeError: Connection was lost.` on `v1` attempt 1 in `1m 43s` and stopped VM cleanly with **`0.00` CUs spent** (vs. `840s` / `0.25` CUs burned in Test 1 `v6` attempt 1). | **PROVEN WIN** |
| **Fail-Closed VRAM / Proxy Error Stop (even under `--keep-warm`)** | Caught Colab `europe-west4` `SSLError` on `v3` attempt 1, ran `colab stop`, set `kept_warm: false`, **`0.00` CUs spent**. | **PROVEN WIN** |
| **Write-Time PII/Path Redaction (`redact_for_artifact`)** | Every Test 2 JSON summary, verifier report, and Jaeger trace redacted personal email (`<redacted-email>`) and local user path (`C:\Users\<user>`) on write — zero post-hoc scrubbing needed. | **PROVEN WIN** |
| **Pure Text-Only Default Model (`qwen3:4b-instruct-2507-q4_K_M` on `T4`)** | Confirmed `0` vision `mmproj`, working KV prompt caching, `62–65 tok/s` decode, and spotless 6/6 human-audited Gate 2 clarification notes once Gate 2 was separated and given `num_predict=384`. | **PROVEN WIN** |
| **Warm-Session Sprint Mode (`--keep-warm`) + 15-Min Idle Watchdog** | Slashed total wall time from **`13m 17s` (`v1`) → `3m 31s` (`v6`) (`3.78x` faster)** with `install=0.002s`, `pull=2.002s`, `warmup=0.003s`! Watchdog live-tested automatic shutdown at `904.5s` idle (`stopped_by: "idle_watchdog"`, `verified_zero_active: true`). | **PROVEN WIN** |

---

## 2. Telemetry & Compute-Unit Accounting (100% Transparent)

- **6 Completed Live Runs (`v1`–`v6`) CU Delta:** **`0.87` CUs** (`0.20 + 0.18 + 0.18 + 0.10 + 0.11 + 0.10`)
- **Total Net CUs Across Entire Test 2 Session (`1069.28 → 1067.04`):** **`2.24` CUs**, broken down transparently:
  - `0.87` CUs — 6 completed live runs (`v1`–`v6`)
  - `0.71` CUs — 3 aborted/timed-out `v1` schema/timeout/sentinel attempts (`0.25 + 0.31 + 0.15`)
  - `0.66` CUs — warm-session idle holds between runs (including `0.33` CUs during the full 15-minute live watchdog auto-shutdown test after `v3` + `0.22` CUs between `v4`→`v5` + minor billing lag)
- **Overhead Ratio Improvement (Test 1 Cold vs. Test 2 Warm):**
  - Test 1 overall non-inference overhead: **`69.4%`** of billed GPU time.
  - Test 2 cold `v1` non-inference overhead: **`43.8%`** (`349.3s / 797.4s`).
  - Test 2 warm `v6` non-inference overhead: **`27.9%`** (`58.9s / 211.0s` — almost purely `wsl` upload/download + local verification; in-VM setup was **`2.0s` total**!).

---

## 3. Five New Engineering Lessons for Test 3+

1. **Per-Tool `oneOf` Schemas Beat Flat Nullable Argument Bags on 4B Models:** A 17-key nullable `tool_args` schema forced `qwen3-4b` to emit ~256 tokens of `null` padding on every turn (`4.5s`/step + mid-JSON truncation). Discriminated `oneOf` branches cut step size ~4×.
2. **Never Let a 4B Model Orchestrate Deterministic Reads or Own `finish`:**
   - In `v2`, allowing `check_target_ledger` in a multi-turn `temp=0` loop caused a greedy 5× read-polling loop (`F3=29`).
   - In `v4`, allowing `finish` alongside `migrate_record` caused the 4B model to claim `finish("MIGRATED")` with **zero SQLite writes** (classic *"done without proof"*).
   - **Rule for Test 3+:** Restrict 4B LLMs strictly to **bounded classification & text-synthesis gates** (e.g. prompt-injection detection, ambiguity classification, structured drafting); keep tool execution, idempotency keys, `504`/`403` state machines, and `finish` verification in deterministic Python.
3. **Never Put Vague Words Inside a Prompt Gate:** Writing `"If migration_note is vague..."` in `preflight_v2.md` caused `23/29` false clarifications. Replacing `"vague"` with 4 explicit enum conditions + a negative rule in `preflight_v3.md` immediately stabilized Gate 2 (`6/6` clean catches, `0` false stops in `v5`–`v6`).
4. **Right-Size `num_predict` Ceilings Before Live Runs:** Both `v4` (`CASE_018` at `num_predict=224`) and `v5` (`CASE_037` at `num_predict=128`) had single-case JSON clips. Standardize `num_predict >= 256` for binary/short JSON gates and `>= 384` for 4-slot note drafters (zero latency penalty when replies stop early at `}`).
5. **Pre-Flight Check Sentinel Names & Windows Daemon Lifecycles:** Always import `COMPLETION_SENTINEL` from `src/colab_bridge.py` (never re-declare a custom sentinel string), and launch long-lived Windows watchdogs as managed daemons (`IsDaemon: true`) rather than relying on child processes surviving a short-lived command's Job Object.
