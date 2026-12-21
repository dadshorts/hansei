# Hansei Colab Bridge & Repo Scaffold — Kanso Eval

**Date:** 2026-12-16  
**Target Deliverable:** `c:\Users\demo\Downloads\Work Files\hansei\` (`src/colab_bridge.py`, `tests/test_colab_bridge.py`, `experiments/test-00-colab-bridge/`)  
**Design Ethos:** **Kanso** (disciplined subtraction, zero bloat, stdlib-only reliability, exact telemetry receipts) × **Fail-Closed Systems Engineering** (take no action and do no harm on guardrail failure; never burn idle Colab compute units).

---

## Kanso Subtraction (What We Cut First)

1. **No unnecessary third-party Python dependencies.** `colab_bridge.py` and its test suite use Python 3.13 stdlib only (`subprocess`, `json`, `hashlib`, `pathlib`, `unittest`, `dataclasses`) — zero `pip install` fragility on Windows.
2. **No Google Drive mounting or raw dataset upload.** Master UCI 498 CSV stays strictly local on Windows and gitignored; Colab receives only minimal ephemeral payloads in `/content/hansei_job/`.
3. **No `colab-mcp` or `gcloud` ADC complexity.** Pure `google-colab-cli` (`0.8.1`) in WSL (`Ubuntu-24.04`) with cached personal browser `oauth2` token (`keyrings.alt`).
4. **No silent shell string interpolation.** Every WSL invocation passes explicit argv lists (`shell=False`) and translates Windows paths (including spaces) via `wslpath -u`.
5. **No self-grading or hand-waved receipts.** Every Green and Red claim is backed by saved JSON/log artifacts and audited by an independent adversarial grader (`qa-break-grader`).

---

## Frozen Binary Acceptance Criteria (`H1`–`H6`)

| Eval | Requirement | Binary Pass Condition | Fail Condition |
|---|---|---|---|
| **`H1`** | **Portfolio Repo Scaffold & Data Hygiene** | `hansei/` exists as a clean Git repo with `README.md`, `ATTRIBUTION.md` (exact UCI 498 citation, DOI `10.24432/C57S4H`, CC BY 4.0 license), `.gitignore` (excluding `*.csv`, `*.zip`, `.env`, token caches, `__pycache__`), `docs/colab-connection-spec.md`, `pyproject.toml`, and `experiments/test-00-colab-bridge/` (`README.md`, `00_design_notes.md`). Zero raw CSV/zip data tracked by `git ls-files`. | Missing core files, incomplete CC BY 4.0 attribution, or raw CSV/zip tracked in Git. |
| **`H2`** | **Fail-Closed `colab_bridge.py` Implementation** | Stdlib-only Python module `src/colab_bridge.py` invokes `wsl -d Ubuntu-24.04 -- /home/demo/.local/bin/colab` via argv (`shell=False`) and `wslpath -u`. Implements: (a) `oauth2`-only + allowed personal email preflight gate, (b) orphan-session preflight check via `colab sessions`, (c) `colab usage` before/after balance capture, (d) crash-recovery lockfile (`colab_session.json`), (e) `nvidia-smi` GPU + VRAM fail-fast gate, (f) hard timeout + `try/finally` `colab stop -s <session>` + post-stop `verified_zero_active: true` check, (g) `cleanup_orphans` helper, and zero Google Drive mounts or piped install scripts. | Missing any guardrail, shell injection (`shell=True`), third-party dep requirement, or missing `finally` teardown. |
| **`H3`** | **Offline Unit & Red-Guardrail Test Suite** | `tests/test_colab_bridge.py` passes 100% via `python -m unittest` (0 CUs spent), testing: wrong-account preflight abort before `colab new`, orphan-session abort before `colab new`, Windows-path-with-spaces → `wslpath -u` conversion, undersized-VRAM fail-fast triggering `colab stop`, and forced mid-run exception triggering `finally: colab stop` + lockfile verification. | Any failing test, skipped guardrail test, or real cloud call inside unit tests. |
| **`H4`** | **Live Connection Test 0 (Green 0.1 + Red 0.2 + Red 0.3)** | `experiments/test-00-colab-bridge/run_test_00.py` runs against live Colab T4 (`personal-account@example.com`) and writes immutable receipts under `experiments/test-00-colab-bridge/runs/`: **Green 0.1** (upload seed `20261216` JSON → run `nvidia-smi` + echo → download `smoke_out.json` with SHA-256 match → `colab stop` → `verified_zero_active: true`), **Red 0.2** (mismatched email aborts at preflight, 0 CUs, `colab new` never called), **Red 0.3** (forced unhandled `RuntimeError` inside Colab script captures traceback, executes `finally: colab stop`, and verifies `0` active runtimes). | Any test fails, missing SHA-256/seed verification, missing crash traceback, or stray runtime left running. |
| **`H5`** | **Portfolio Case Study Receipts & Clean Git History** | `experiments/test-00-colab-bridge/README.md` documents real measured results from `runs/` (exact GPU model, wall-clock duration, CU balance before/after, Green/Red table, fail-safe evidence). Clean Git commits exist and `git status --short` is empty. | Placeholder numbers, unbacked claims, dirty working tree, or uncommitted artifacts. |
| **`H6`** | **Independent Adversarial Break/QA Audit + Zero Active Runtimes** | Independent `qa-break-grader` subagent audits `H1`–`H5` with exact `file:line` and command output receipts (refute, not confirm). Orchestrator spot-checks first-hand and verifies `colab sessions` shows `0` active runtimes and `colab usage` shows `Usage rate: 0.00/hr`. | Self-graded work, unverified claim, or any active Colab runtime left running. |
