# Hansei Build Pre-Flight Checklist (Test 2+ Engineering Gates)

**Derived from:** [process-retro-test-01.md](process-retro-test-01.md) (Test 0 → Test 1 Whole-Process Meta-Retrospective)  
**Rule:** Every gate below is **binary (`YES` / `NO`)**. Any `NO` blocks advancing to the next phase unless explicitly waived in writing.

---

## Phase A — Before Writing Code

- [ ] **Gate 1 — Deterministic-vs-LLM Responsibility Boundary Locked:** `00_stakeholder_brief.md` includes an explicit table classifying every gate/subtask as **Deterministic (Python)** vs **Probabilistic (LLM)**, with security/injection gates strictly ordered *ahead* of action gates.
- [ ] **Gate 2 — Single-Variable Experiment Plan Frozen:** `KANSO-EVAL-TEST-0N.md` maps each planned live run (`v1, v2, ...`) to **one** controlled lever (no multi-variable bundling without explicit approval), and enforces structured JSON slots for any operational text output (no unconstrained `{"note": "string"}` where specific fields are required).

---

## Phase B — Before Spending 1 Colab Compute Unit

- [ ] **Gate 3 — Day-1 Schema/Doc/Policy Sync Unit Test:** An automated offline unit test asserts alignment between `config/decision_schema.json`, `config/preflight_v*.md`, and `src/*_policy.py` (required keys, enums, `additionalProperties: false`, nullability, and gate precedence).
- [ ] **Gate 4 — Adversarial Verifier Edge-Case Tests Pass (`0` CUs):** Offline unit tests explicitly prove the verifier catches: (a) `prediction=None` with `parse_error` (preserving the root error AND flagging critical missed-action classes), (b) unexpected extra JSON keys, (c) cross-field contract violations, and (d) all planted failure classes `F1`–`Fn` via `--dry-run --dry-run-plant-failures`.
- [ ] **Gate 5 — CLI, Env-Var & Write-Time Redaction Hardened:** Runner scripts use `argparse.ArgumentParser(allow_abbrev=False)`, read account/binary paths strictly from env vars (`HANSEI_ALLOWED_COLAB_EMAIL`, `HANSEI_WSL_COLAB_BIN`), and **redact/omit** personal email and absolute local user paths when writing JSON summaries and Jaeger traces.
- [ ] **Gate 6 — Fast T4 Startup (`cuda_v12`), Non-Timing-Out Model Preload & Startup Heartbeat:** Before launching `ollama serve`, set `OLLAMA_KEEP_ALIVE=-1` and — **strictly on Tesla T4 GPUs only** (`"t4" in gpu_name.lower()`, never blindly on L4) — set `OLLAMA_LLM_LIBRARY=cuda_v12` to bypass `cuda_v13` Turing (`sm_75`) PTX JIT compilation (~166–197s → ~5s cold model load). Model preload completes cleanly in `< 30s` with `0` `TimeoutError` warnings, and `ColabBridge` fails fast (`<= 60s` startup heartbeat) if a Colab Jupyter websocket drops before worker output begins.
- [ ] **Gate 7 — Warm Preflight & Zero-Orphan Check:** Immediately before `colab new`, verify `colab whoami` (fresh personal browser `oauth2` token, `timeout >= 30s`), `colab sessions` (`0` active), and `colab usage` (`Active assignments: 0`).

---

## Phase C — Before Committing & Pushing to GitHub

- [ ] **Gate 8 — Script-Generated Telemetry & Re-Exported Traces:** All README/friction-log tables (pass rates, rounded `avg_latency_ms`, apples-to-apples speedups, **all** CUs including aborted attempts, and setup vs inference %) are computed directly from raw `runs/*/test_*_summary.json` + `worker_meta.json`, and `jaeger_trace.json` is re-exported after any `jaeger_exporter.py` change.
- [ ] **Gate 9 — Independent Adversarial QA Sign-Off:** An independent `qa-break-grader` subagent audits every `KANSO-EVAL` criterion (`T1`–`T6`), CLI flags, math, friction-log honesty, and `verified_zero_active: true` receipts with zero unresolved findings.
- [ ] **Gate 10 — Automated Pre-Commit PII, Secret & Dataset Hygiene Gate (`0` Matches):** Automated scan across **both** the working tree and `git log -p` confirms `0` personal emails, `0` local OS usernames/paths, `0` API keys/tokens/client IDs, and `0` tracked raw datasets (`git ls-files "*.csv" "*.zip"` empty).
