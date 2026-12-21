# Colab Connection Specification

**Transport:** Windows -> WSL 2 (`Ubuntu-24.04`) -> `google-colab-cli 0.8.1`  
**Auth Mode:** Personal Google account via cached browser `oauth2` token only  
**Storage Policy:** Zero Google Drive mounts; ephemeral `/content/hansei_job/` payloads only

---

## Verified `google-colab-cli` (`0.8.1`) Interface

All WSL invocations use explicit argument arrays (`shell=False`) via `wsl -d Ubuntu-24.04 --exec <bin> ...` targeting `/home/demo/.local/bin/colab` or `wslpath`. Using `--exec` (direct `execve`) instead of `--` prevents the Linux default shell from stripping `\` backslashes in Windows paths before `wslpath -u` sees them.

| Subcommand / Flag | Role in Lifecycle |
|---|---|
| `whoami` | Verify active `oauth2` identity and email before allocation |
| `sessions` | Detect orphan active runtimes pre-run and verify `0` active post-stop |
| `usage` | Capture Colab compute unit (CU) balance before and after execution |
| `new` | Allocate a fresh Colab runtime after all preflight gates pass |
| `status` | Inspect runtime readiness and assignment state |
| `upload` | Copy minimal local payload into `/content/hansei_job/` |
| `exec --file` | Execute bounded Python script inside the Colab runtime |
| `download` | Retrieve output artifact for local SHA-256 and schema verification |
| `stop -s <session>` / `stop --all` | Terminate specific runtime in `finally` or clear orphan sessions |

---

## 6-Stage Fail-Closed Lifecycle

1. **Stage 1 — Preflight Auth & Account Fence (`whoami`)**  
   Confirm `oauth2` token authentication (no `gcloud` ADC, no service accounts) and exact match against the configured allowed personal email. Any mismatch aborts immediately before `new` (0 CUs spent).
2. **Stage 2 — Orphan Guard & Balance Baseline (`sessions`, `usage`)**  
   Query active runtimes via `sessions`. If any orphan runtime exists, abort (or run explicit orphan cleanup via `stop --all`) rather than stacking sessions. Record pre-run CU balance via `usage`.
3. **Stage 3 — Provision, Runner Cooldown & Crash-Recovery Lockfile (`new`, `colab_session.json`)**  
   In multi-session runner scripts (such as `run_test_00.py`), enforce a **15-second cooldown** (`--cooldown-sec 15.0`) after any prior `stop` before calling `new`, preventing sequential provisions from hitting a still-recycling Colab HTTPS proxy (`urllib3`). Allocate the runtime with `new` (with bounded retry `provision_retries=2`, `provision_retry_delay_sec=10.0` only on transient `HTTP 503`) and immediately persist session metadata atomically to `colab_session.json` so an interrupted Windows process can still identify and terminate the remote session.
4. **Stage 4 — Hardware / VRAM Fail-Fast Gate (`nvidia-smi`)**  
   Query GPU presence and available VRAM on the assigned runtime using a bounded warm-up retry (`probe_retries=5`, `probe_retry_delay_sec=4.0`, 20s window) for transient `RemoteExecutionError` during initial kernel/proxy cold-start. If no GPU is attached or `gpu_vram_mb < min_vram_mb`, fail fast immediately (0 retries) and jump straight to `finally` teardown. Compact error snippets preserve the **tail** (last 500 chars) of `stderr`/`stdout` so Rich/Python traceback boxes retain the exception type and message rather than top borders.
5. **Stage 5 — Ephemeral Transfer & Bounded Execution (`upload`, `exec --file`, `download`)**  
   Translate local paths with `wslpath -u`, upload minimal job inputs into `/content/hansei_job/`, run the script under a hard wall-clock timeout, and download output artifacts for local SHA-256 verification.
6. **Stage 6 — Guaranteed Teardown & Zero-Active Verification (`stop`, `sessions`, `usage`)**  
   Inside `try/finally`, unconditionally call `stop -s <session>`, verify via `sessions` + `usage` that `0` active runtimes and `Active assignments: 0` remain (`verified_zero_active`), capture post-run CU balance via `usage`, and atomically update and **retain** `colab_session.json` as an immutable teardown receipt (`stop --all` is available explicitly via `cleanup_orphans("all")` for crash recovery).

---

## Operational Lessons (Verified Live in Test 0)

1. **WSL `--exec` vs `--` (Windows Backslash Stripping):**  
   `wsl -d Ubuntu-24.04 -- wslpath -u C:\...` invokes the Linux default shell, stripping `\` backslashes before `wslpath` sees them. Always use `wsl -d Ubuntu-24.04 --exec <bin> ...` (`shell=False`) for direct `execve`.
2. **Colab Backend Proxy Recycling Race (Sequential Provisions):**  
   Calling `colab new --gpu T4` within ~7 seconds of a prior `colab stop` can hit a recycling HTTPS proxy (`urllib3`). Maintain a 15s cooldown (`--cooldown-sec 15.0`) between `stop` -> `new`, use bounded GPU probe warm-up retries (`probe_retries=5`, `probe_retry_delay_sec=4.0`) for transient `RemoteExecutionError` (0 retries on `gpu_vram_mb < min_vram_mb`), and preserve the last 500 chars of `stderr`/`stdout` in compact error snippets.
3. **Colab Rapid-Churn `HTTP 503` Allocation Throttle:**  
   Rapidly cycling 8+ `colab new` / `colab stop` allocations within ~10 minutes triggers temporary per-account `HTTP 503` capacity/throttle responses (recorded live on `T4` in `runs/20261217T051812Z/test_00_summary.json`). Standard rule: **batch workloads (e.g., all 50 Hansei cases + verifier) inside a single provisioned runtime session** rather than churning separate VMs per test; fail fast on persistent 503 (`provision_retries=2`, `provision_retry_delay_sec=10.0`) instead of blocking.

---

## Explicit Prohibitions

- **No Google Drive mounts:** `drive.mount(...)` and Drive API transfers are forbidden; master datasets (UCI 498) never leave the local machine.
- **No shell string interpolation or `--` shell wrapper:** Never invoke `wsl` or `colab` with `shell=True`, and always pass `--exec` instead of `--` so Windows backslashes reach `wslpath -u` intact.
- **No piped remote install scripts:** Never execute `curl ... | sh` or unpinned package installs inside Colab runtimes.
- **Fast-fail startup heartbeat & preflight margins:** `ColabBridge.whoami()` uses a `45s` timeout (covering cold WSL OAuth2 refreshes), and `ColabSession.exec_file()` enforces a `60s` startup heartbeat (`startup_timeout=60.0`) so dropped Jupyter websockets fail closed and stop the VM in `<= 60s` instead of burning wall-clock timeout.
- **Ollama T4 VRAM preload:** Workers preload models via Ollama's zero-token `POST /api/generate` (`prompt=""`, `keep_alive="15m"`, `240s` timeout) + `GET /api/ps` VRAM verification. Live T4 verification showed fresh Colab Tesla T4 VMs genuinely take `~185-190s` to cold-load `qwen3.5:4b`, so `240s` completes cleanly without spilling cold-load latency onto `CASE_001`.
- **Write-time PII & local-path redaction:** `redact_for_artifact()` automatically strips non-`example.com` emails and local `C:\Users\<user>` / `/home/<user>` paths before writing `colab_session.json`, `test_*_summary.json`, and `jaeger_trace.json`.
