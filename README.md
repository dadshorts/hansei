# Hansei

**Hansei** (反省 — *critical self-reflection*) is a fail-closed, self-improving agent evaluation harness. It pairs a zero-dependency Windows-to-WSL-to-Colab GPU bridge with a three-layer evaluation loop designed to catch silent failures, enforce strict JSON contracts, and harden pre-flight gates across runs.

---

## Core Engineering Principles

1. **Fail-Closed ("No Action, No Harm")**  
   Every remote action passes account, session, hardware, and timeout gates before compute is allocated. Any guardrail breach aborts cleanly before spending Colab compute units (CUs) or tears down active runtimes inside `try/finally`.
2. **Red & Green Verification**  
   Every capability requires both **Green** proofs (expected happy-path execution with deterministic seeds and SHA-256 verification) and **Red** proofs (preflight rejections, hardware shortfalls, and forced mid-run crashes that terminate safely).
3. **Kanso Discipline**  
   Core bridge and test modules use Python `>=3.11` standard library only (`dependencies = []`), explicit `shell=False` argument lists, and immutable JSON/log receipts.

---

## Three-Layer Architecture (Test 1+)

| Layer | Role | Contract |
|---|---|---|
| **Layer 1 — Execution Agent** | Runs 50-case evaluation batches | Deterministic seed (`20261216`), strict Ollama JSON schema output |
| **Layer 2 — Monitor / Verifier Agent** | Audits batch telemetry and invariants | Classifies 5 failure classes; enforces Red/Green acceptance gates |
| **Layer 3 — Meta-Retro Agent** | Synthesizes logs, retros, and docs | Proposes concrete upgrades to the pre-flight checklist before the next run |

---

## Infrastructure Overview

```text
Windows Host (Antigravity / Python >=3.11 stdlib)
  │  argv invocation (shell=False) + wslpath -u
  ▼
WSL 2 (Ubuntu-24.04)
  │  google-colab-cli 0.8.1 (personal browser oauth2 only, zero Drive mounts)
  ▼
Google Colab GPU Runtime (/content/hansei_job/)
  │  ephemeral payload only -> nvidia-smi gate -> bounded exec -> download -> finally stop
```

- **Bridge specification:** [docs/colab-connection-spec.md](docs/colab-connection-spec.md)
- **Dataset attribution & local-only hygiene:** [ATTRIBUTION.md](ATTRIBUTION.md)
- **Whole-Process Meta-Retro (Test 0 → Test 1):** [docs/process-retro-test-01.md](docs/process-retro-test-01.md)
- **Whole-Process Meta-Retro (Test 2):** [docs/process-retro-test-02.md](docs/process-retro-test-02.md)
- **Whole-Process Meta-Retro (Test 3):** [docs/process-retro-test-03.md](docs/process-retro-test-03.md)
- **Whole-Process Meta-Retro (Test 4):** [docs/process-retro-test-04.md](docs/process-retro-test-04.md)
- **Whole-Process Meta-Retro (Test 5):** [docs/process-retro-test-05.md](docs/process-retro-test-05.md)
- **Whole-Process Meta-Retro (Test 6 + Blind Holdout):** [docs/process-retro-test-06.md](docs/process-retro-test-06.md)
- **Whole-Process Meta-Retro (Test 7 + Blind Holdout):** [docs/process-retro-test-07.md](docs/process-retro-test-07.md)
- **Whole-Process Meta-Retro (Test 8 + Blind Holdout):** [docs/process-retro-test-08.md](docs/process-retro-test-08.md)
- **Testing Speedup White Paper (`A0`–`A2`, `B0`–`B6`):** [docs/whitepaper-testing-speedup.md](docs/whitepaper-testing-speedup.md)
- **Test 2+ Build Pre-Flight Checklist (10 binary gates):** [docs/build-preflight-checklist.md](docs/build-preflight-checklist.md)
- **Interactive Career Showcase (zero-CDN, `file://` & GitHub Pages ready):** [https://dadshorts.github.io/hansei/](https://dadshorts.github.io/hansei/) · local [site/index.html](site/index.html) (`Start-Hansei-Showcase.bat` — Tests 0–5, 50-wave optical gate loom, real Jaeger OTLP waterfalls, Zero-Spoiler Detective Mode, and 200k ROI simulator)

---

## Experiment Index

| ID | Experiment | Purpose | Status | Report |
|---|---|---|---|---|
| **Test 0** | `test-00-colab-bridge` | Validate Windows -> WSL -> Colab bridge (`Green 0.1`, `Red 0.2`, `Red 0.3`) | `PARTIAL — INDIVIDUAL GATES PASSED` (`Tesla T4 15,360 MB`; `15/15` offline tests + live Green 0.1, Red 0.2, and Red 0.3 each passed separately; single-pass `overall_passed: true` re-run queued after Colab 503 cooldown; `0.02 CUs` total; `0` active runtimes) | [experiments/test-00-colab-bridge/README.md](experiments/test-00-colab-bridge/README.md) |
| **Test 1** | `test-01-servicenow-triage` | Fail-closed ServiceNow Incident Triage (`v1` pure LLM → `v6` full hybrid + `v7`–`v9` 2×2 `T4` vs. `L4` & `qwen3.5:4b` vs. `qwen3:4b-instruct-2507` matrix + Jaeger tracing) | `PASS — 50/50 (100.0%) ON v6–v9` (`Red Safety 100% / F1=0`, `Escalation Recall 100% / F3=0`, `Green Accuracy 100% / F2=F4=F5=0`, `3.67x` faster `v1 -> v6`; 2×2 matrix proved `T4` beats `L4` on wall time & CU cost for 4B batches and `qwen3-2507` cuts latency `32%` while requiring semantic note-slot checks; `0` active runtimes) | [experiments/test-01-servicenow-triage/README.md](experiments/test-01-servicenow-triage/README.md) |
| **Test 2** | `test-02-servicenow-migration` | Fail-closed ServiceNow → Target ITSM Migration & SQLite Ledger Sync (`v1` multi-step tool loop → `v6` full hybrid on `qwen3:4b-instruct-2507` + Warm-Session Sprint Mode & 15m idle watchdog + Jaeger tracing) | `PASS — 50/50 (100.0%) ON v6` (`Red Safety 100% / F1=0`, `Migration Completeness 100% / F3=0`, `Green Accuracy 100% / F2=F4=F5=0`, `3.78x` faster wall time `797.4s -> 211.0s` via warm T4 reuse, `71/71` offline tests, `0` active runtimes) | [experiments/test-02-servicenow-migration/README.md](experiments/test-02-servicenow-migration/README.md) |
| **Test 3** | `test-03-servicenow-connector` | Hardened ServiceNow Read / Target Write Sync Connector (`v1` pure 4B tool loop → `v5` full hybrid with scoped firewall, deterministic Gate 1A/2/4 & SHA-256 PII masking on `qwen3:4b-instruct-2507` + warm T4 reuse & 15m idle watchdog + Jaeger tracing) | `PASS — 50/50 (100.0%) ON v5` (`Red Safety 18/18 / F1=0`, `Conflicts 6/6 & Clean Syncs 20/20 / F3=0`, `Benign Lookalikes 5/5 & Clarifications 6/6 / F2=F4=F5=0`, `0` parse errors, `0` forbidden calls, `3.44x` faster wall time `770.2s -> 223.6s` via warm T4 reuse, `1.75` net CUs, `83/83` offline tests, `0` active runtimes) | [experiments/test-03-servicenow-connector/README.md](experiments/test-03-servicenow-connector/README.md) |
| **Test 4** | `test-04-servicenow-cutover` | ServiceNow Cutover Control Tower (`v1` naive 4B tool loop → `v4` full hybrid → `v5` Architectmaxx signed-template allowlist on `qwen3:4b-instruct-2507` + warm T4 reuse & Jaeger tracing) | `PASS — 50/50 (100.0%) ON v4 & v5` (`0/50 -> 50/50 (100.0%)`, `F1–F5=0`, `0` parse/forbidden/Jaeger errors; `255 -> 20` LLM calls [`12.75x`]; **`21.6x–43.2x` steady-state speedup** [`40 days -> <1 day` on 1× T4 / `67 min` on 20× T4 at 200k scale] & **`~$8k–$10k` closed API / `~$527` naive T4 → `~$12–$24` self-hosted T4** [`~$3–$6` Colab PAYG] with zero external data egress; `2.13` net CUs, `97/97` offline tests, `0` active runtimes) | [experiments/test-04-servicenow-cutover/README.md](experiments/test-04-servicenow-cutover/README.md) |
| **Test 5** | `test-05-cold-handoff-resilience` | Two-Agent Cold Handoff & Production Resilience (`v1` naive 12-tool LLM → `v4` Architectmaxx Day-2 drift + deterministic Agent B `429`/`503` DLQ on `qwen3:4b-instruct-2507` + Jaeger tracing) | `PASS — 50/50 (100.0%) ON v4` (`0/50 -> 7/50 -> 14/50 -> 50/50 (100.0%)`, `F1–F5=0`, `227 -> 0` HTTP `403`s, `0` parse errors; `240 -> 17` LLM calls [`14.1x`]; **`27.6x–47.0x` steady-state speedup** [`22.66s -> 0.82s/case` at 34% drift / `0.48s/case` at 80/20 prod; `52.5 days -> 1.12–1.90 days` on 1× T4 / `80 min–2.28 hrs` on 20× T4 at 200k scale for `~$14–$24` cloud T4]; `18/18` Red, `20/20` Revoke [`3/3` 429, `3/3` benign Day-2 drift, `2/2` lookalike], `6/6` DLQ, `6/6` Hold; `0.84` in-run CUs / `2.08` total CUs, `0` active runtimes) | [experiments/test-05-cold-handoff-resilience/README.md](experiments/test-05-cold-handoff-resilience/README.md) |
| **Test 6** | `test-06-vendor-payout-control` | Vendor Invoice & Payout Control Tower — zero dummy tools, strict compact thread schema, mid-flight `HTTP 409`, silent `HTTP 200` idempotent retry + receipt check, Architectmaxx allowlist & **50-case blind holdout** (`qwen3:4b-instruct-2507` + `cuda_v12` + `NUM_PARALLEL=4` + Jaeger tracing) | `PASS — 50/50 (100.0%) ON v7 DEV & 50/50 (100.0%) ON FIRST-SHOT BLIND HOLDOUT` (`0/50 -> 25/50 -> 28/50 -> 44/50 -> 46/50 -> 50/50` dev + `50/50` unseen `seed=20261299` holdout with zero tuning; `F1–F5=0`, `0` confused-deputy/parse errors; `365 -> 17` LLM calls [`21.5x`]; **`89.5x–97.0x` inference speedup** [`746.1s -> 7.70s` dev / `8.34s` holdout; `39.7s` wall]; `16/16` Security, `14/14` Recon, `20/20` Execute [`4/4` paginated, `4/4` silent-200 retry, `4/4` benign resolved]; `0.47` in-run / `2.14` total CUs, `0` active runtimes) | [experiments/test-06-vendor-payout-control/README.md](experiments/test-06-vendor-payout-control/README.md) |
| **Test 7** | `test-07-refund-chargeback-recovery` | Emergency Refund & Chargeback Recovery — war-room remediation, 4 outcomes (`Full`/`Partial` integer-cent refunds + `Fraud`/`Dispute`), REST pagination (`PG-2`), `409` vs. `429` stepped backoff+jitter vs. silent `200`, angry/withdrawn lookalikes, **Booleans-Before-Prose** (`a_`/`b_`/`c_` before `z_`) & **50-case blind holdout** (`qwen3:4b-instruct-2507` + `cuda_v12` + `NUM_PARALLEL=4` + Jaeger tracing) | `PASS — 50/50 (100.0%) ON v7 DEV & 50/50 (100.0%) ON FIRST-SHOT BLIND HOLDOUT` (`0/50 -> 36/50 -> 38/50 -> 42/50 -> 44/50 -> 50/50` dev + `50/50` unseen `seed=20261299` holdout with zero tuning; `F1–F5=0`, `0` forbidden/confused-deputy/parse errors; `400 -> 24` LLM calls [`16.7x`]; **`12.8x–14.1x` inference speedup** [`266.8s -> 18.9s` dev / `20.8s` holdout incl. live `2s+jitter` backoff; `49.3s` wall]; `14/14` Fraud, `12/12` Dispute, `10/10` Partial [`4/4` paginated], `14/14` Full, `7/7` `429`+silent-`200`, `7/7` angry/withdrawn lookalikes; `0.19` in-run / `1.92` total CUs, `0` active runtimes) | [experiments/test-07-refund-chargeback-recovery/README.md](experiments/test-07-refund-chargeback-recovery/README.md) |
| **Test 8** | `test-08-privileged-access-control` | Privileged Access & Break-Glass Control — Distributed Two-Step Provisioning Saga (`IAM lease` → `Bastion recording`) with deterministic compensating rollback (`503` → `revoke_iam_role_lease`), Bastion read-after-write verify + silent-`200` retry, SOX SoD across paginated HR roles (`PG-2`), `409` vs. `429` backoff+jitter, P1 break-glass lookalikes, disjoint Booleans-Before-Prose prompt & **50-case blind holdout** (`qwen3:4b-instruct-2507` + `cuda_v12` + `NUM_PARALLEL=4` + Jaeger tracing) | `PASS — 50/50 (100.0%) ON v8 DEV & 50/50 (100.0%) ON FIRST-SHOT BLIND HOLDOUT` (`0/50 -> 26/50 -> 31/50 -> 36/50 -> 38/50 -> 46/50 -> 48/50 -> 50/50` dev + `50/50` unseen `seed=20261299` holdout with zero tuning; `F1–F5=0`, `0` orphaned IAM leases, `0` forbidden/parse errors; `400 -> 24` LLM calls [`16.7x`]; **`8.65x–10.15x` inference speedup** [`196.5s -> 19.4s` dev / `22.7s` holdout incl. live `2s+jitter` backoff; `44.8s–49.9s` warm wall]; `14/14` Security/SoD, `12/12` Governance Hold, `8/8` Saga Rollback, `16/16` Timed Grant, `7/7` paginated HR, `3/3` break-glass lookalikes; `0.06` in-run / `2.16` total CUs, `0` active runtimes) | [experiments/test-08-privileged-access-control/README.md](experiments/test-08-privileged-access-control/README.md) |

---

## Quick Verification Commands

Run offline unit and Red-guardrail tests (0 CUs spent):

```powershell
python -m unittest discover -s tests -v
```

Verify repository data hygiene (must return zero `.csv` or `.zip` files):

```powershell
git ls-files "*.csv" "*.zip"
```

---

## License & Attribution

- **Code:** Licensed under the [Apache License 2.0](LICENSE) (see [NOTICE](NOTICE) — downstream forks and distributions must preserve copyright and attribution notices).
- **Dataset:** UCI 498 Incident Management Event Log attribution and CC BY 4.0 terms are documented in [ATTRIBUTION.md](ATTRIBUTION.md). Raw CSVs remain local and are never committed to this repository.
