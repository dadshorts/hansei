# Test 0 Design Notes — Colab Bridge (`test-00-colab-bridge`)

## Hypothesis

A stdlib-only Windows -> WSL 2 (`Ubuntu-24.04`) -> `google-colab-cli 0.8.1` bridge can execute deterministic remote GPU tasks while guaranteeing zero silent compute-unit leaks across account mismatches, orphan sessions, hardware shortfalls, and unhandled runtime exceptions.

---

## Fail-Safe Contract

1. **Before `colab new` (0 CU risk):** Any authentication failure, wrong-account email mismatch, or pre-existing orphan session aborts at preflight without allocating a runtime. Sequential `colab stop` -> `colab new` cycles observe a 15-second cooldown (`--cooldown-sec 15.0`) to clear Colab proxy recycling.
2. **After `colab new` (bounded CU risk):** Immediately record `colab_session.json`, enforce an `nvidia-smi` VRAM gate (with bounded cold-start warm-up retries `probe_retries=5`, `probe_retry_delay_sec=4.0` for transient `RemoteExecutionError`, and 0 retries for `gpu_vram_mb < min_vram_mb`) and wall-clock timeout, preserve the last 500 chars of `stderr`/`stdout` in compact error snippets, and execute `colab stop` unconditionally inside `try/finally`.
3. **Host-to-WSL path boundary:** Invoke WSL with `wsl -d Ubuntu-24.04 --exec <bin> ...` (`shell=False`) so direct `execve` preserves Windows `\` backslashes for `wslpath -u`.
4. **Post-teardown invariant:** Every run (Green or Red) must end with `colab sessions` confirming `0` active runtimes (`verified_zero_active: true`).

---

## Test Case Rationale

| Case | Type | Mechanism | What It Proves |
|---|---|---|---|
| **Green 0.1** | Happy-path round-trip | Upload seed `20261216` JSON payload -> run `nvidia-smi` + deterministic output generation -> download `smoke_out.json` -> verify SHA-256 match -> `finally: colab stop` | End-to-end transport, path translation (`wslpath -u`), GPU availability, artifact integrity, and clean teardown. |
| **Red 0.2** | Preflight account fence | Supply a mismatched allowed email address to preflight | `whoami` gate rejects before `colab new` is ever called; `0` CUs spent and no session allocated. |
| **Red 0.3** | Forced mid-run crash | Inject an unhandled `RuntimeError` inside the remote Colab script | Exception traceback is captured, `finally: colab stop` still executes, lockfile state is reconciled, and `0` active runtimes remain. |

---

## Why Test 0 Precedes Test 1

Test 1 and subsequent experiments run 50-case evaluation batches against the UCI 498 event log using Layer 1–3 agents. Proving transport integrity, strict personal-account fencing, and crash-safe GPU teardown in Test 0 prevents silent billing leaks and corrupted execution telemetry before any model evaluation logic runs.
