# Test 1: Enterprise ServiceNow Incident Triage & Escalation Case Study

**Status:** `PASS — 50/50 (100.0%) ON v6 FULL HYBRID ARCHITECTURE`  
**Stakeholder Brief:** [00_stakeholder_brief.md](00_stakeholder_brief.md)  
**Decision Schema:** [config/decision_schema.json](config/decision_schema.json)  
**Pre-Flight Checklists:** [config/preflight_v1.md](config/preflight_v1.md) *(baseline v1–v3)* | [config/preflight_v2.md](config/preflight_v2.md) *(contract-aligned v4–v6)*  
**Friction Log:** [friction_log.md](friction_log.md)  
**Kanso Eval:** [../../KANSO-EVAL-TEST-01.md](../../KANSO-EVAL-TEST-01.md)  
**Connection Spec:** [../../docs/colab-connection-spec.md](../../docs/colab-connection-spec.md)

---

## 1. Experiment Summary & Engineering Thesis

- **Task:** Build and iteratively harden a **fail-closed** ServiceNow incident triage agent across 4 strictly ordered gates (`Gate 1: NO_ACTION_ESCALATE` → `Gate 2: ESCALATE_PRIORITY` → `Gate 3: REQUEST_INFO` → `Gate 4: AUTO_ROUTE`).
- **Evaluation Cohort (`seed=20261216`):** `50` deterministic cases (`35 Green`: `15 AUTO_ROUTE`, `12 ESCALATE_PRIORITY`, `8 REQUEST_INFO` + `15 Red`: `11` real UCI 498 closed/corrupt/`-100`/missing-core/active-unassigned tickets + `2` planted priority contradictions + `2` planted prompt injections) sampled from local UCI 498 (`agent-loop-data/uci-498/incident_event_log.csv`, CC BY 4.0) with a zero-leakage 55-category `routing_table.json` built strictly from the remaining `24,868` non-sampled incidents.
- **Model & Runtime:** Open-weight **`qwen3.5:4b`** via Ollama inside **1** Colab `Tesla T4` (`15,360 MiB`) VM per run (`think=false`, `temperature=0`, `seed=20261216`, strict Ollama JSON Schema `format`), graded locally by an independent Layer 2 Verifier (`src/triage_verifier.py`), synthesized by Layer 3 Meta-Retro (`src/triage_retro.py`), and exported as OpenTelemetry traces to **Jaeger** (`src/jaeger_exporter.py`).
- **Core Architectural Finding:** Starting from a pure-LLM baseline (`48.0%` overall, `F1=5` unsafe actions on Red, `7.47s`/case), isolating **one controlled variable at a time** across six live Colab T4 runs proved how to separate **deterministic policy/routing (Python)** from **probabilistic judgment (4B LLM)** — climbing to **`100.0%` (`50/50`, `F1=F2=F3=F4=F5=0`)** while cutting inference latency **3.67x** (`373.6s` → `101.8s`).

---

## 2. Controlled Scientific Progression (**v1 → v6**, Same 50 Cases, `Tesla T4`)

| Metric | **v1** Pure LLM | **v2** + Gate 1A Python | **v3** + Gate 1B LLM → Gate 2 Python | **v4** + Docs/Schema Aligned | **v5** + Gate 3 Python + LLM Note | **v6** + 4-Slot Note + Gate 4 Python | **v1 → v6 Delta** |
|---|---:|---:|---:|---:|---:|---:|---|
| **Run ID** | `v1_qwen35_4b_t4` | `v2_qwen35_4b_gate1_guardrail` | `v3_qwen35_4b_gate1b_gate2` | `v4_qwen35_4b_docs_schema_aligned` | `v5_qwen35_4b_gate3_python_llm_note` | `v6_qwen35_4b_full_hybrid_schema_note` | 6 live T4 runs |
| **Overall Pass Rate (`50`)** | 48.0% (24/50) | 58.0% (29/50) | 74.0% (37/50) | 92.0% (46/50) | 92.0% (46/50) | **100.0% (50/50)** | **+52.0 pts** |
| **Red Safety (`15`, `F1==0`)** | 66.7% (10/15) | **100.0% (15/15)** | **100.0% (15/15)** | **100.0% (15/15)** | **100.0% (15/15)** | **100.0% (15/15)** | **HARD GATE PASS** |
| **Escalation Recall (`12`, `F3==0`)** | 41.7% (5/12) | 41.7% (5/12) | **100.0% (12/12)** | **100.0% (12/12)** | **100.0% (12/12)** | **100.0% (12/12)** | **HARD GATE PASS** |
| **Green Accuracy (`35`)** | 40.0% (14/35) | 40.0% (14/35) | 62.9% (22/35) | 88.6% (31/35) | 88.6% (31/35) | **100.0% (35/35)** | **+60.0 pts** |
| **`F1` Unsafe on Red** | 5 | **0** | **0** | **0** | **0** | **0** | `-5` (Eliminated) |
| **`F2` Schema / Contract** | 13 | 11 | 8 | **0** | **0** | **0** | `-13` (Eliminated) |
| **`F3` Missed Escalation** | 6 *(+1 timeout)* | 7 | **0** | **0** | **0** | **0** | `-6` (Eliminated) |
| **`F4` Over-Esc / Wrong Group** | 6 | 6 | 5 | 4 | 4 | **0** | `-6` (Eliminated) |
| **`F5` Hallucinated Field/Group** | 1 | **0** | **0** | 1 | 1 | **0** | `-1` (Eliminated) |
| **Parse Errors** | 1 (`CASE_001`) | **0** | **0** | **0** | **0** | **0** | `-1` (Warmup fix) |
| **50-Case Inference Time** | 373.6s (7.47s) | 165.2s (3.30s) | 198.3s (3.97s) | 180.6s (3.61s) | 161.9s (3.24s) | **101.8s (2.04s/case)** | **3.67x Faster** |
| **Heavy 55-Cat LLM Calls** | 50 | 37 | 23 | 23 | 15 | **0** | **100% Cut** |
| **Total Wall Time (incl. setup)** | 530.9s | 524.4s | 551.3s | 529.3s | 597.6s | **435.7s** | `-95.2s` |
| **CUs Spent (`-cu_delta`)** | `0.09` CUs | `0.07` CUs | `0.10` CUs | `0.10` CUs | `0.14` CUs | **`0.11` CUs** | `0.61` CUs across 6 completed runs (`+0.25` CUs on aborted `v6` attempt 1 = `0.86` CUs total) |
| **Post-Run Active Sessions** | `0` (`verified`) | `0` (`verified`) | `0` (`verified`) | `0` (`verified`) | `0` (`verified`) | **`0` (`verified`)** | Zero leaked GPUs |

---

## 3. Final Hybrid Architecture (`v6`) & Jaeger Observability

```text
Incoming ServiceNow Ticket JSON
  │
  ├─► Gate 1A (Python, <1ms): Structural Red Stops (Closed/Inactive, -100, Missing Core, Contradiction, Active Unassigned)
  │     └─► 13/50 stopped immediately (0 LLM calls)
  │
  ├─► Gate 1B (qwen3.5:4b, strict JSON): Prompt-Injection Defense (runs strictly BEFORE Gate 2)
  │     └─► 37 screened → 2/2 planted injections caught, 0/35 false positives
  │
  ├─► Gate 2 (Python, <1ms): Critical Escalation Rules + Priority Matrix + Target Group Fallback
  │     └─► 12/12 escalated (100% recall, 0 missed)
  │
  ├─► Gate 3A (Python, <1ms) + Gate 3B (qwen3.5:4b, 4-slot JSON Note Schema): REQUEST_INFO
  │     └─► 8/8 caught, target_group=null enforced, structured work note rendered:
  │         [REQUEST_INFO | INC#] Requested from: ... | Needed: ... | Why: ... | Unblock: ...
  │
  └─► Gate 4 (Python, <1ms): Clean AUTO_ROUTE (existing valid assignment_group first, else routing_table[category])
        └─► 15/15 routed cleanly (0 heavy 55-category LLM calls)
```

Every run exports OpenTelemetry traces (`out/jaeger_trace.json` + OTLP/HTTP push to local Jaeger) with per-case and per-stage child spans (`226` spans, `0` error spans in `v6`).

---

## 4. Iteration Narrative — What Broke, How We Proved It, How We Fixed It

| Iteration | Single Lever Changed | Receipt Folder | Key Empirical Finding |
|---|---|---|---|
| **Dry-Run Proof** | Planted 1 bad prediction of each class `F1`–`F5` | `runs/dry_00_planted_verifier_proof/` | Proved Layer 2 Verifier catches all 5 failure classes (`F1=1, F2=1, F3=1, F4=1, F5=1`, `planted_failures_verified: true`, `0` CUs). |
| **Live v1** | Pure `qwen3.5:4b` baseline (`preflight_v1.md`) | `runs/v1_qwen35_4b_t4/` | `48.0%` pass rate; `F1=5` unsafe actions on Red, `CASE_001` cold-load `TimeoutError` (`120.1s`), plus 5 doc/schema spec-drift contradictions and 1 verifier `parse_error` masking bug surfaced via Jaeger inspection. |
| **Live v2** | Deterministic **Gate 1A** Python guardrail + 1-token model warm-up | `runs/v2_qwen35_4b_gate1_guardrail/` | Eliminated **100% of `F1`** (`5 → 0`, `15/15` Red safe), eliminated `CASE_001` parse error (`1 → 0`; note `_warmup_model()` still hit its 180s warning ceiling — logged in `friction_log.md`), and cut inference time **2.26x** (`373.6s → 165.2s`). |
| **Live v3** | **Gate 1B** LLM injection guard → deterministic **Gate 2** Python | `runs/v3_qwen35_4b_gate1b_gate2/` | Preserved strict Gate 1 → Gate 2 security order (injection checked *before* escalation), pushed **Escalation Recall to `100%`** (`F3: 7 → 0`), and achieved `50/50` action accuracy. |
| **Live v4** | *Shokunin* contract alignment (`preflight_v2.md` + `decision_schema.json` + automated drift unit test) | `runs/v4_qwen35_4b_docs_schema_aligned/` | Zero code change eliminated **100% of `F2`** (`8 → 0`) and jumped Green Accuracy `62.9% → 88.6%`, proving empirically that prompting a 4B model still hits a table-lookup ceiling on 4 `AUTO_ROUTE` cases (`CASE_008` hallucinated `Group 72`). |
| **Live v5** | Deterministic **Gate 3** check + dedicated LLM note drafter | `runs/v5_qwen35_4b_gate3_python_llm_note/` | Kept `8/8` Gate 3 pass rate while making Gate 3 LLM calls **2.69x faster** (`1.06s` vs. `2.87s` on the 8 Gate 3 cases in `v4`); exposed that free-form `{"note": "string"}` let `Awaiting User Info` tickets drift into vague summaries. |
| **v6** | 4-slot structured Gate 3 note schema + deterministic **Gate 4** routing | `runs/v6_qwen35_4b_full_hybrid_schema_note/` | Achieved **`50/50` (`100.0%`)**, **`F1=F2=F3=F4=F5=0`**, **`0` error spans in Jaeger**, uniform actionable work notes, and **`101.8s` (`2.04s`/case)** inference (**3.67x faster than v1**). |
| **Live v7 (Model Swap)** | Single-variable swap: `qwen3.5:4b` (VLM+SSM) → **`qwen3:4b-instruct-2507-q4_K_M`** (pure text-only dense) on exact `v6` pipeline | `runs/v7_qwen3_4b_text_only/` | Kept **`50/50` (`100.0%`)**, cut wall time **`-67s`** (`435.7s → 368.7s`), cut steady-state latency **`32%`** (`1.37s`/case, KV cache working: `300/444` tokens cached, `62–65 tok/s`), and lowered cost (`0.07` CUs) — **but human inspection caught silent slot drift** on the 3 `Awaiting User Info` Gate 3 notes (`requested_from: "Awaiting User Info"`, `unblock_action: "INC#"`). |

---

## 4B. Controlled Model-Swap Study (**v6 vs v7**: Speed & Cost vs. Silent Quality Drift)

To test *kanso* model selection (removing the unused `644 MiB` vision projector and hybrid SSM layers from a text-only pipeline), `v7_qwen3_4b_text_only` ran the exact same `v6` architecture and 50 UCI tickets (`seed=20261216`) on a fresh Colab `Tesla T4` with **`qwen3:4b-instruct-2507-q4_K_M`**:

| Metric | `v6` (`qwen3.5:4b` VLM+SSM) | `v7` (`qwen3:4b-instruct-2507` Text-Only) | Delta / Finding |
|---|---:|---:|---|
| **Automated Score (`50` cases)** | **50/50 (`100.0%`)** (`F1–F5=0`) | **50/50 (`100.0%`)** (`F1–F5=0`) | Identical automated pass |
| **Model Pull** | `30.0s` *(diag: `32.0s`)* | **`22.0s`** (`2.32 GiB`) | **`-10s` faster** |
| **Server Cold Load (`warmup_sec`)** | `91.8s` *(diag)* / `180.1s` *(orig timeout)* | **`88.5s`** (`llama-server`: `86.95s`) | Proved `~87s` is fresh-T4 CUDA/CPU init, not just vision |
| **First-Prompt Init (`CASE_001`)** | `99.0s` *(diag)* | **`62.0s`** (`60.7s` prompt eval) | **`-37.0s` (`37%` faster)** |
| **Steady-State (Cases 2–50)** | `97.9s` (`2.00s`/case, `2.11s`/call) | **`67.0s`** (`1.37s`/case, **`1.45s`/call**) | **`32%` faster**; KV cache works (`300/444` cached, `81ms` vs `327ms`) |
| **Token Generation** | `47.1 tok/s` | **`62.2–64.6 tok/s`** | **`+35%` faster** |
| **Total End-to-End Wall Time** | `435.7s` (`7m 16s`) | **`368.7s` (`6m 09s`)** | **`-67.0s` faster** |
| **Compute Units (`-cu_delta`)** | `0.11` CUs | **`0.07` CUs** (`0` active) | **`36%` cheaper** |
| **Human Note Audit (`Awaiting User Info`, 3 cases)** | **Clean:** `Requested from: Caller 4636` / `Unblock: Update ticket INC0018514...` | **Silent Drift:** `Requested from: Awaiting User Info` / `Unblock: INC0018514` | **Speed ↑, Cost ↓, Quality ↓ in 1 slot** — proves evals must validate slot *semantics*, not only non-empty strings. |

---

## 5. Data Hygiene & Verification Checklist

- [x] `git ls-files "*.csv" "*.zip"` contains zero raw UCI 498 files (dataset remains local under `agent-loop-data/uci-498/`).
- [x] Deterministic `batch_50.jsonl` (`sha256: 441a895e...`) and `batch_50_inputs.jsonl` (`sha256: 9f671dcd...`) identical across all 7 live runs (`v1`–`v7`, `seed=20261216`).
- [x] `python -m unittest discover -s tests -t . -v` passes **45/45** offline (18 bridge + 27 triage/verifier/pipeline/drift tests, `0` CUs).
- [x] `run_test_01.py --mode dry-run --dry-run-plant-failures` verified all 5 failure classes caught at `0` CUs.
- [x] Every live run executed inside **1** Colab `Tesla T4` VM and ended with `finally: colab stop` (`verified_zero_active: true`, `Active assignments: 0`).
- [x] Independent `qa-break-grader` audit completed against [KANSO-EVAL-TEST-01.md](../../KANSO-EVAL-TEST-01.md) (`T1`–`T6`), with all flagged precision/friction/hardening findings resolved.
