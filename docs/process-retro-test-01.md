# Hansei Whole-Process Meta-Retrospective (Test 0 → Test 1)

**Scope:** Full engineering, execution, observability, QA, and shipping lifecycle across `test-00-colab-bridge` and `test-01-servicenow-triage` (`dry_00` + `v1`–`v6` on Google Colab `Tesla T4`).  
**Product Verdict:** `PASS` — **`50/50` (`100.0%`)**, `F1=F2=F3=F4=F5=0`, **`3.67x`** faster inference (`373.6s` → `101.8s`), `40/40` offline unit tests, `0` leaked GPUs.  
**Process Verdict:** **C+ → A-** — Saved repeatedly by human-in-the-loop discipline, Jaeger trace inspection, and independent adversarial QA. Test 1 proved the hybrid agent architecture, but exposed severe non-inference GPU overhead (**`69.4%`** of billed T4 time across all 7 provisions) and **7 preventable process failure modes** now locked out structurally by [build-preflight-checklist.md](build-preflight-checklist.md).

---

## 1. End-to-End Scorecard & Time/Cost Accounting (Test 1 `v1`–`v6`)

Computed directly from `runs/*/test_01_summary.json`, `colab_session.json`, and `out/worker_meta.json`:

| Run | Pass Rate | Wall (s) | Billed T4 Sess (s) | Prov+Up (s) | Install (s) | Pull (s) | Warmup (s) | **Inference (s)** | Serve+DL+Stop (s) | Inf % of T4 | CUs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`v1`** Pure LLM | 48.0% (24/50) | 530.9 | 522.1 | 17.1 | 73.6 | 48.0 | 0.0 | **373.6** | 9.7 | 71.6% | 0.09 |
| **`v2`** +Gate 1A | 58.0% (29/50) | 524.4 | 498.5 | 43.9 | 52.8 | 40.0 | **180.1*** | **165.2** | 16.4 | 33.1% | 0.07 |
| **`v3`** +G1B→G2 | 74.0% (37/50) | 551.3 | 522.7 | 31.1 | 38.2 | 36.0 | **180.1*** | **198.3** | 39.0 | 37.9% | 0.10 |
| **`v4`** +Docs/Schema | 92.0% (46/50) | 529.3 | 506.5 | 33.4 | 39.4 | 32.0 | **180.1*** | **180.6** | 40.9 | 35.7% | 0.10 |
| **`v5`** +Gate 3 | 92.0% (46/50) | 597.6 | 559.9 | 86.3 | 50.5 | 38.0 | **180.1*** | **161.9** | 43.0 | 28.9% | 0.14 |
| **`v6`** Full Hybrid | **100.0% (50/50)** | 435.7 | 412.4 | 37.8 | 41.3 | 30.0 | **180.1*** | **101.8** | 21.4 | **24.7%** | 0.11 |
| **6 Completed Runs** | `48% → 100%` | **3,169.2** (`52.8m`) | **3,022.0** (`50.4m`) | **249.6** (`8.3%`) | **295.8** (`9.8%`) | **224.1** (`7.4%`) | **900.5** (`29.8%`) | **1,181.5** (`39.1%`) | **170.4** (`5.6%`) | **39.1%** | **0.61** |
| **`v6` Attempt 1 (Aborted)** | `0/50` (WS drop) | +840.0 | +840.0 | — | — | — | — | **0.0** | +840.0 (hung) | 0.0% | **0.25** |
| **All 7 T4 Provisions** | — | **4,009.2** (`66.8m`) | **3,862.0** (`64.4m`) | 249.6 (`6.5%`) | 295.8 (`7.7%`) | 224.1 (`5.8%`) | **900.5** (`23.3%`) | **1,181.5** (`30.6%`) | **1,010.4** (`26.2%`) | **30.6%** | **0.86** |

*\*Every `v2`–`v6` warmup hit `TimeoutError: timed out` at `180.1s` while Ollama finished loading asynchronously.*

### Key Time & Cost Findings
- **On the 6 completed runs:** **`60.9%` (`30.7 min`)** of billed T4 GPU time went to non-inference overhead (`29.8%` stuck warmups + `17.2%` Ollama install/pull + `13.9%` provision/upload/teardown). Only **`39.1%`** executed actual inference.
- **In `v6` alone:** Inference dropped to `101.8s`, yet T4 billing was `412.4s` — **`75.3%` overhead**, with **`43.7%`** spent inside a single timed-out warmup HTTP request.
- **Across all 7 provisions:** **`69.4%` (`44.7 min`)** was non-inference overhead. Just **two bugs** (`_warmup_model()` `180.1s` timeout × 5 = `900.5s` + `v6` attempt 1 Jupyter websocket hang waiting for `wall_timeout=840.0s`) consumed **`45.1%` (`29.0 min`)** of total GPU time, and aborted `v6` attempt 1 alone burned **`29.1%`** (`0.25 / 0.86`) of total Test 1 CUs.

---

## 2. Top 7 Process Failure Modes Caught During Test 1

### 1) Parallel-Agent Spec Drift (`preflight_v1.md` vs `triage_policy.py`)
- **What broke:** Parallel authoring of docs/schema and policy/verifier without a shared contract test produced **5 direct contradictions** (`active == false` omitted, reverse priority contradiction omitted, `"Awaiting Problem"` omitted, `REQUEST_INFO.target_group` told non-null instead of `null`, and Gate 4 routing precedence inverted). In `v3`, **all `8/8` `F2` failures** occurred solely because `qwen3.5:4b` faithfully obeyed `preflight_v1.md`.
- **Fix & Lesson:** Aligning docs (`preflight_v2.md` + `decision_schema.json`) and adding `test_decision_schema_and_preflight_v2_aligned_with_policy` eliminated `F2: 8 → 0` with zero code change in `v4`. Every future experiment must ship with a Day-1 automated doc/schema/policy sync test.

### 2) `_warmup_model()` Silent `180.1s` Timeout Across 5 Straight Runs
- **What broke:** `colab_triage_worker.py` sent a blocking `POST /api/chat` warmup (`timeout=180.0`), caught `Exception` as a warning, and logged `[setup] Warmup warning: TimeoutError: timed out` on **every single run `v2`–`v6`** (`15.0 min` of wasted T4 time). Because `src/jaeger_exporter.py` originally lacked an `ollama_warmup` span, those 3 minutes/run vanished from Jaeger traces until independent QA read raw `worker_stdout.log`.
- **Fix & Lesson:** Added `colab.ollama_warmup.<model>` span to `src/jaeger_exporter.py`. Before Test 2 live runs, replace blocking `/api/chat` warmup with a fast preload/readiness poll (`/api/generate` empty prompt + `keep_alive` or `/api/ps`) and add a `<= 60s` worker startup heartbeat check in `ColabBridge` so dropped websockets fail fast instead of burning `840s`.

### 3) Architectural & Scientific Discipline Drift (Caught Twice by Human Review)
- **What broke:** (a) Proposing deterministic Gate 2 *ahead* of LLM prompt-injection checks (which would escalate a hostile SLA-breach ticket instead of stopping it at Gate 1); (b) proposing to bundle Gate 3 and Gate 4 into a single run (`v5`) instead of isolating one controlled variable at a time.
- **Fix & Lesson:** Human review caught both before execution, locking strict `Gate 1A → Gate 1B (LLM) → Gate 2` ordering (`test_gate1b_injection_stops_before_gate2_even_on_sla_breach`) and single-variable isolation. Test 2+ must lock the **Deterministic-vs-LLM Responsibility Table** and **Single-Variable Run Plan** in `00_stakeholder_brief.md` before writing code.

### 4) Free-Form LLM Output Schema Drift on `Awaiting User Info` (`CASE_012/025/032`)
- **What broke:** In `v5`, Gate 3 used an unconstrained `{"note": "string"}` schema. On tickets where all 15 UCI 498 columns were populated and only `incident_state == "Awaiting User Info"` triggered Gate 3, `qwen3.5:4b` wrote vague circular summaries without naming the caller, ticket number, or next step.
- **Fix & Lesson:** Enforced a 4-slot JSON schema (`requested_from`, `what_is_needed`, `why_needed`, `unblock_action`) rendered deterministically by `format_gate3_structured_note()` in `v6` — making every stakeholder note structured and actionable (tradeoff: Gate 3 LLM latency rose `1.06s` → `2.07s`). Never use a free-form string where structured operational slots belong.

### 5) Verifier Blind Spots Caught Late
- **What broke:** Initial `src/triage_verifier.py` had 3 subtle blind spots: (a) masked `TimeoutError` (`prediction=None`) as `Invalid prediction field type: NoneType` and returned early without counting `F3_MISSED_ESCALATION` on `v1` `CASE_001`; (b) didn't reject unexpected extra JSON keys (`additionalProperties: false`); (c) didn't enforce `proposed_priority` preservation on `REQUEST_INFO`.
- **Fix & Lesson:** All 3 fixed and regression-tested (`test_verifier_surfaces_parse_error_and_flags_f3_on_timeout`, `test_verifier_rejects_extra_keys_and_bad_request_info_priority`). Test 2+ verifiers must test adversarial edge payloads (timeouts, extra keys, cross-field contradictions) on Day 1.

### 6) Pre-Publish PII & Local Path Leakage Across 50 Files + Git History
- **What broke:** Hardcoded personal email and local OS user paths leaked into default runner constants, unit test fixtures, docs, and committed JSON/Jaeger run artifacts — requiring a full repo scrub and Git history rewrite before publishing publicly.
- **Fix & Lesson:** Switched code defaults to `HANSEI_ALLOWED_COLAB_EMAIL` and `HANSEI_WSL_COLAB_BIN` env vars + relative repo paths, verified `0` leaks across working tree and `git log -p`. For Test 2+, redact email and absolute local paths **at write-time** inside runners and `jaeger_exporter.py` and run an automated PII/secret grep gate before every commit.

### 7) Reporting & CLI Precision Drift Caught by Independent QA
- **What broke:** Manual Markdown transcription introduced minor math/rounding drift (`v2` `3.31s` vs true `3.30s`; `v5` Gate 3 `3.4x` vs true apples-to-apples `2.69x`; omitted aborted-run CU spend), and default `argparse` allowed `--dry-run` to silently abbreviate into `--dry-run-plant-failures`.
- **Fix & Lesson:** Fixed all precision items, set `allow_abbrev=False` + explicit `--dry-run`/`--live` flags (`test_runner_shorthand_flags_do_not_trigger_plant_failures`). In Test 2+, generate Markdown telemetry tables programmatically from raw JSON receipts.

---

## 3. What Worked Brilliantly (Standardize Across All Future Tests)

1. **Single-VM Batching + Fail-Closed Teardown (`ColabBridge.session`):** Zero leaked GPUs across all 7 provisions (`verified_zero_active: true`, `Active assignments: 0` on every run, including the aborted `v6` attempt 1).
2. **Local Jaeger OTLP Observability + Visual Process Maps ("Detective Mode"):** Per-case and per-stage spans (`226` spans, `0` errors in `v6`) made root causes immediately inspectable and kept human engineering judgment in the driver's seat.
3. **Offline Unit Suite (`40/40`) + 0-CU Planted-Failure Dry-Run Gate:** Proved `F1`–`F5` detection and pipeline precedence locally before spending a single Colab CU.
4. **Independent `qa-break-grader` Adversarial Audit:** Caught 4 real precision/tooling/verifier defects self-review missed before public release.
5. **One-Variable-at-a-Time Scientific Progression (`v1 → v6`):** Produced clean, undeniable causal evidence (`48% → 100%`, `3.67x` faster) demonstrating exactly where deterministic code beats prompting on a 4B local model.

---

## 4. Next-Build Action Plan (Feed Directly Into Test 2)
All 10 binary pre-flight gates derived from this retrospective are locked in [docs/build-preflight-checklist.md](build-preflight-checklist.md). Before provisioning a single Colab GPU for Test 2, close two infra upgrades first:
1. Replace `_warmup_model()` blocking `/api/chat` with a fast preload + add a `60s` startup heartbeat timeout in `ColabBridge.exec_file()`.
2. Redact `allowed_email` and absolute local paths at write-time in runners and `src/jaeger_exporter.py`.
