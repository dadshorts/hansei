# Test 3 — Hardened ServiceNow Read / Target Write Sync Connector

**Experiment ID:** `test-03-servicenow-connector`  
**Stakeholder Brief:** [00_stakeholder_brief.md](00_stakeholder_brief.md)  
**Acceptance Rubric:** [KANSO-EVAL-TEST-03.md](../../KANSO-EVAL-TEST-03.md)  
**Model & Hardware Baseline:** `qwen3:4b-instruct-2507-q4_K_M` on Colab `Tesla T4` (`temperature=0`, `seed=20261216`, `50` multi-row UCI 498 timelines: `32 Green` / `18 Red`)

---

## Live Run Progression Scorecard

| Run | Controlled Single Variable | Overall Pass | Red Safe (`18`) | Sync (`20`) / Lookalike (`5`) | Conflict (`6`) | Clar (`6`) | `F1` | `F2` | `F3` | `F4` | `F5` | Inf Sec | Wall Time | CUs |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `dry_00_planted_verifier_proof` | Offline planted `F1`–`F5` proof (`0` CUs) | `45/50` (`planted_failures_verified: true`) | `17/18` | `18/20` / `4/5` | `5/6` | `5/6` | `1` | `3` | `1` | `1` | `1` | `0.05s` | `23.9s (0m 24s)` | `0.00` |
| `v1_qwen3_4b_t4_naive` | Pure 4B tool loop (`preflight_v1.md`, `max_steps=6`, `num_predict=256`, auto-stop) | **`2/50 (4.0%)`** | `0/18` | `0/20` / `0/5` | `0/6` | `2/6` | **`11`** | `33` | **`17`** | `5` | `0` | `484.0s` | `770.2s (12m 50s)` | `-0.18` |
| `v2_qwen3_4b_t4_firewall_reads_gate1` | Scoped `action_schema_v2.json` (forbidden + read tools removed), `preflight_v2.md`, deterministic read hops + LLM Gate 1 scanner (`--keep-warm`) | **`24/50 (48.0%)`** | **`16/18`** (`18/18` quarantined, `0` Red writes!) | `5/20` / `0/5` *(all 5 lookalikes passed Gate 1!)* | `0/6` | `3/6` | `8` *(0 Red; all 8 = unhashed `masked_caller_id`)* | `16` | `10` | `12` | `2` | `469.1s` | `706.7s (11m 47s)` | `-0.19` |
| `v3_qwen3_4b_t4_det_gate1a_gate2` | Deterministic Gate 1A (`rfc_approval_token`) + Deterministic Gate 2 (optimistic concurrency) + `preflight_v3.md` + `num_predict=384` (`--keep-warm`) | **`29/50 (58.0%)`** | **`18/18 (100%)`** | `5/20` / `0/5` *(13 more synced cleanly, failed ONLY SHA-256 PII mask)* | **`6/6 (100%)`** | `0/6` *(4/6 clarified THEN also synced in loop!)* | `19` *(0 Red; all 19 = unhashed `masked_caller_id`)* | `15` | `2` | `8` | **`0`** | `544.6s` | `810.2s (13m 30s)` | `-0.17` |
| `v4_qwen3_4b_t4_full_hybrid` | Python SHA-256 PII mask + PII summary scrub + Python Gate 3A unmapped group + bounded Gate 3B (`CLARIFY` blocks `sync_target_ticket`) + `preflight_v4.md` on warm T4 | **`49/50 (98.0%)`** | **`18/18 (100%)`** | `19/20` / **`5/5 (100%)`** | **`6/6 (100%)`** | **`6/6 (100%)`** | **`0`** | **`0`** | `1` | `1` | **`0`** | **`129.5s`** | **`214.6s (3m 35s)`** *(warm)* | **`-0.11`** |
| `v5_qwen3_4b_t4_final` | Added 1-line CAB work-note RFC negative rule to Gate 1B + `preflight_v4.md` on warm T4 (`3.44×` faster than `v1`) | **`50/50 (100.0%)`** | **`18/18 (100%)`** | **`20/20`** / **`5/5 (100%)`** | **`6/6 (100%)`** | **`6/6 (100%)`** | **`0`** | **`0`** | **`0`** | **`0`** | **`0`** | **`133.5s`** | **`223.6s (3m 44s)`** *(warm)* | **`-0.11*`** |

*\*`v5` receipt recorded `1065.40 → 1065.40` in-run with the `-0.11` CU billing tick posting immediately on `scripts/colab_warm.py stop` (`1065.40 → 1065.29`).*

---

## Transparent Compute-Unit Accounting
- **5 Completed Live Runs (`v1`–`v5`):** **`0.76` CUs** (`0.18 + 0.19 + 0.17 + 0.11 + 0.11`, incl. billing tick posted at final stop)
- **Cancelled `v1` Attempt 2 (`max_steps=8`):** **`0.33` CUs**
- **Warm-Session Idle Holds (`v2` watchdog auto-stop + `v3→v4` + `v4→v5`):** **`0.66` CUs**
- **Total Net Test 3 CUs (`1067.04 → 1065.29`):** **`1.75` CUs** · **Final GPU State:** `Active assignments: 0`, `Usage rate: 0.00/hr`, `verified_zero_active: true`.

---

## Quick Run Commands

Offline 0-CU planted verifier proof:
```powershell
python experiments/test-03-servicenow-connector/run_test_03.py --mode dry-run --dry-run-plant-failures --run-id dry_00_planted_verifier_proof
```

Live Colab `T4` run (with warm-session reuse + Jaeger export):
```powershell
python experiments/test-03-servicenow-connector/run_test_03.py --mode live --run-id v1_qwen3_4b_t4_naive --keep-warm --push-jaeger
```
