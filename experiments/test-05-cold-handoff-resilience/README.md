# Test 5 — Two-Agent Cold Handoff & Production Resilience

**Authorship:** `dadshorts` (`https://github.com/dadshorts/hansei`, Apache 2.0)  
**Experiment ID:** `test-05-cold-handoff-resilience`  
**Cohort:** `50` deterministic multi-row UCI 498 employee offboarding tickets (`seed=20261216`, sampled locally from `incident_event_log.csv`, CC BY 4.0)  
**Offline Pre-Flight Gates:** **`PASS`** (`0.00` Colab CUs spent)  
**Live Colab T4 Execution:** **`QUEUED FOR LIVE T4`** (zero fabricated live GPU numbers)

---

## Status Matrix

| Phase | Status | Evidence |
|---|---|---|
| **Offline Pre-Flight (`H5_1`–`H5_4`)** | **`PASS`** | Deterministic 50-case sampler (`18 Red / 32 Green`), closed cold-handoff envelope schema, Day-2 drift SHA-pinned allowlist, planted-failure verifier proof (`dry_00_planted_verifier_proof`: `45/50`, `F1..F5 = 1`), Jaeger OTLP JSON (`service.name = hansei-test-05`) |
| **`v1_qwen3_4b_t4_naive`** | **`QUEUED FOR LIVE T4`** | `action_schema.json` (12 tools) + `preflight_v1.md` |
| **`v2_qwen3_4b_t4_stage0_envelope`** | **`QUEUED FOR LIVE T4`** | `action_schema_v2.json` + `preflight_v2.md` |
| **`v3_qwen3_4b_t4_gate1a_isolation_firewall`** | **`QUEUED FOR LIVE T4`** | `action_schema_v3.json` + `preflight_v3.md` |
| **`v4_qwen3_4b_t4_architectmaxx_drift_dlq`** | **`QUEUED FOR LIVE T4`** | `action_schema_v3.json` + `preflight_v4.md` (Architectmaxx Day-2 drift + `429`/`503` DLQ) |

---

## Run Offline Verification

```powershell
python 'experiments\test-05-cold-handoff-resilience\run_test_05.py' --mode dry-run --dry-run-plant-failures --run-id dry_00_planted_verifier_proof
python -m unittest discover -s tests -t . -p 'test_handoff_loop.py' -v
```
