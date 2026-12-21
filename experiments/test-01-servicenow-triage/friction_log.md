# Test 1 Practice-Run Friction Log

**Experiment:** `test-01-servicenow-triage`  
**Policy:** Append-only operational ledger recording real environment, transport, tooling, and model-execution friction observed during prep and live runs. Never backfill or fabricate entries.

---

## Carried-Forward Baseline & Environment Friction

### Friction #1 — WSL 2 Cold Start Latency (~13s After Idle or Restart)
- **Category:** Host → WSL 2 Bridge (`Ubuntu-24.04`)
- **Observed Behavior:** The first `wsl -d Ubuntu-24.04 --exec ...` call after Windows boot or WSL idle suspension incurs an ~13-second VM initialization penalty before `colab` executes.
- **Impact:** Can eat into tight subprocess timeouts if preflight `whoami` / `sessions` / `usage` calls share a short fixed budget.
- **Mitigation:** Keep preflight timeout margins >= 30s on the first WSL invocation and avoid unnecessary WSL restarts between batch steps.

### Carried-Forward Lesson A — `wsl --exec` vs `--` (Windows Backslash Stripping)
- **Source:** Test 0 v1 (`runs/20261217T050844Z/test_00_summary.json`)
- **Finding:** Passing `--` to `wsl.exe` invokes the Linux default shell and strips `\` backslashes from Windows paths before `wslpath -u` sees them.
- **Rule for Test 1:** All WSL bridge calls use `wsl -d Ubuntu-24.04 --exec <bin> ...` with `shell=False` and explicit argument arrays.

### Carried-Forward Lesson B — Single-VM 50-Case Batching & Proxy Recycling Guard
- **Source:** Test 0 v2/v3/v4 (`runs/20261217T051138Z`, `20261217T051405Z`, `20261217T051812Z`)
- **Finding:** Rapidly cycling 8+ `colab new` / `colab stop` allocations within ~10 minutes triggers Colab's per-account `HTTP 503` throttle, and sequential provisions < 7s apart can hit recycling HTTPS proxies.
- **Rule for Test 1:** Provision **1** Colab `T4` VM, run all 50 cases inside that single session, maintain `probe_retries=5` x `4.0s` warm-up on `nvidia-smi`, preserve the last 500 chars (tail) of `stderr`/`stdout` in compact error snippets, and always tear down via `finally: colab stop`.

### Carried-Forward Lesson C — Non-Piped Ollama `.tar.zst` Installation
- **Source:** `KANSO-EVAL-TEST-01.md` & `docs/colab-connection-spec.md`
- **Finding:** Piped shell installers (`curl ... | sh`) violate Hansei's no-piped-install and `shell=False` rules and obscure download/extraction failures.
- **Rule for Test 1:** Inside the Colab runtime, fetch `https://ollama.com/download/ollama-linux-amd64.tar.zst` via Python `urllib.request` and unpack with `tar --zstd -xf` (`shell=False`).

---

## Test 1 Dry-Run & Live Run Friction Entries (v1 → v6)

| ID | Phase | Observed Friction | Root Cause | Resolution / Status |
|---|---|---|---|---|
| **T1-DRY** | Dry-Run (`0` CUs, `dry_00_planted_verifier_proof`) | Zero transport friction; all 5 planted failure classes (`F1`–`F5`) caught on first run (`planted_failures_verified: true`). | Offline stdlib execution decoupled cleanly from Colab bridge. | **RESOLVED** — Standard mandatory pre-flight gate before every live GPU spend. |
| **T1-LIVE-V1a** | Live v1 (`v1_qwen35_4b_t4`) | `CASE_001` timed out at `120.1s` (`TimeoutError: timed out`), and `triage_verifier.py` masked the root cause as `Invalid prediction field type: NoneType` without counting the missed `F3` escalation. | First Ollama call paid cold VRAM load + JSON grammar compilation penalty inside the 120s case timeout; verifier checked `prediction` before `parse_error` and returned early before `F3`. | **FIXED** — Added 1-token `_warmup_model()` before `CASE_001` (`parse_errors: 1 → 0` in v2–v6) and hardened `src/triage_verifier.py` to surface `parse_error` first and flag `F3` on unparsed escalations (`test_verifier_surfaces_parse_error_and_flags_f3_on_timeout`). |
| **T1-LIVE-V1b** | Live v1–v3 (`preflight_v1.md`) | Parallel subagent authoring created 5 doc/schema spec-drift contradictions between `preflight_v1.md` / `decision_schema.json` and `triage_policy.py` / `triage_verifier.py` (most notably `REQUEST_INFO.target_group` and `AUTO_ROUTE` group precedence), alongside the `triage_verifier.py` `parse_error` masking bug (`T1-LIVE-V1a`). | Independent parallel writers interpreted two edge contracts differently without a shared schema-alignment unit test. | **FIXED** — Created `config/preflight_v2.md`, aligned `decision_schema.json` & `00_stakeholder_brief.md` to a single source of truth, and added `test_decision_schema_and_preflight_v2_aligned_with_policy` (`F2: 8 → 0` in v4). |
| **T1-LIVE-V2a** | Live v2–v6 (`_warmup_model`) | `_warmup_model()` printed `Warmup warning: TimeoutError: timed out` at `180.1s` on all 5 live runs (`v2`–`v6`), adding ~3 minutes of wall time per run (~15 min GPU overhead total) even though it prevented `CASE_001` from timing out. Previously hidden in Jaeger because `jaeger_exporter.py` had no `ollama_warmup` span. | First cold VRAM model load on Colab T4 hit the 180s HTTP client timeout while Ollama finished loading asynchronously in the background. | **LOGGED & OBSERVABILITY FIXED** — Added explicit `colab.ollama_warmup.<model>` span to `src/jaeger_exporter.py`; kept logged as an open optimization target for Test 2+ (e.g., `/api/generate` preload or streaming keep-alive probe). |
| **T1-LIVE-V2b** | Local Observability (Jaeger v2.23.0) | Launching Jaeger via `cmd /c start_jaeger.cmd` caused the detached child to exit when the shell job object terminated. | Windows shell job object kills child processes on command exit unless launched directly as a daemon. | **FIXED** — Launched `jaeger.exe` directly as a managed daemon on `16686`/`4318`; pushed all 6 live traces + dry-run proof (`src/jaeger_exporter.py`). |
| **T1-LIVE-V4** | Live v4 (`v4_qwen35_4b_docs_schema_aligned`) | Even with 100% aligned `preflight_v2.md`, `qwen3.5:4b` still overrode existing `assignment_group` on 4 `AUTO_ROUTE` tickets (`CASE_008`, `014`, `015`, `047`) and fabricated `Group 72` on `CASE_008` (`F5`). | Small 4B models suffer context distraction when a 55-category JSON lookup table sits in the system prompt. | **FIXED** — Moved deterministic Gate 4 routing lookup into Python in v6 (`F4: 4 → 0`, `F5: 1 → 0`, `0` heavy 55-category LLM calls). |
| **T1-LIVE-V5a** | Live v5 preflight (`2026-12-21T09:50Z`) | First v5 attempt aborted fail-closed (`PreflightError: colab whoami timed out`, `0` CUs spent). | Cold OAuth2 token refresh inside WSL took ~27s, hitting the tight preflight timeout; running `colab whoami` refreshed the token (`Expires in: 59m`) and the immediate retry succeeded cleanly. | **MITIGATED** — Fail-closed preflight prevented wasted GPU allocation; keep OAuth token warm or allow >= 30s preflight timeout. |
| **T1-LIVE-V5b** | Live v5 (`v5_qwen35_4b_gate3_python_llm_note`) | Free-form `{"note": "string"}` Gate 3 prompt produced vague ticket summaries on `Awaiting User Info` tickets (`CASE_012`, `025`, `032`) where all 15 UCI 498 columns were populated. | UCI 498 omits ServiceNow `work_notes`/`comments`, and an unstructured string schema allowed generic summary fallback. | **FIXED** — Enforced a strict 4-slot JSON schema (`requested_from`, `what_is_needed`, `why_needed`, `unblock_action`) rendered deterministically in v6 (`format_gate3_structured_note`). |
| **T1-LIVE-V6a** | Live v6 attempt 1 (`2026-12-21T10:33Z`) | `colab_cli` dropped its Jupyter kernel websocket (`RuntimeError: Connection was lost.`) during its own `/content` setup line before `colab_triage_worker.py` started, hanging until `wall_timeout=840.0s` (`-0.25` CUs). | Transient Colab backend Jupyter kernel disconnect during `exec` initialization. | **MITIGATED BY DESIGN** — Fail-closed `wall_timeout` + `finally: colab stop` cleanly stopped the VM (`verified_zero_active: true`, `active_assignments: 0`). Immediate retry (`v6` attempt 2) completed in `7m 16s` with `50/50` (`100.0%`). Startup heartbeat (`60s` max silence + instant abort on `"Connection was lost."`) added to `src/colab_bridge.py` (`test_16`, `test_17`). |
| **T1-LIVE-V7** | Live v7 model swap (`2026-12-21T17:46Z`, `qwen3:4b-instruct-2507-q4_K_M`) | 1) Pure text-only model still took `86.95s` server load + `60.7s` Call #1 prompt eval on a fresh T4 (though steady-state sped up `32%` to `1.37s`/case with working KV cache). 2) Passed automated `50/50`, but human audit caught silent Gate 3 slot drift on 3 `Awaiting User Info` tickets (`requested_from="Awaiting User Info"`, `unblock_action="INC#"`). | 1) Fresh-VM Colab Tesla T4 (`sm_75`) CUDA/1-thread cold-init overhead is hardware-bound, not solely vision `mmproj`. 2) Gate 3 schema checked non-empty strings, not semantic slot constraints. | **LOGGED FOR TEST 2+** — Keep `v6` (`qwen3.5:4b`) as quality champion and `v7` as documented speed/cost vs. silent-drift case study (`-67s` wall, `-36%` CUs, 1-slot semantic regression). Add semantic slot assertions (not just non-empty checks) to future verifiers. |
