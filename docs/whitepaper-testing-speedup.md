# Engineering High-Velocity AI Evaluation Harnesses Without Sacrificing Fidelity

**A Single-Variable Empirical Study on the Hansei Fail-Closed Agent Test Suite**

- **Date:** 2026-12-26
- **System Under Test:** Hansei (`dadshorts/hansei`), Test 4 (`test-04-servicenow-cutover`), 50 deterministic multi-row UCI ServiceNow cutover waves (`seed=20261216`, `batch_sha256: 632596e2f08f09ccf4d1fb49c7a78f60f5af35760da202e397525430b4efc512`)
- **Model:** `qwen3:4b-instruct-2507-q4_K_M` (`temperature=0`, `think=false`, `seed=20261216`, strict JSON Schema)
- **Eval Contract:** `KANSO-EVAL-SPEEDUP.md` (12/12 planted-regression gate self-tests PASS)
- **Raw Machine-Readable Ledger:** `docs/speedup-whitepaper-ledger.json`

---

## Executive Summary

Teams building LLM-powered applications often assume slow test suites are an unavoidable tax of GPU inference — and respond by shrinking test coverage, lowering grading rigor, or switching to weaker mock stubs.

Using a strict **single-variable experimental methodology** (eval contract written first, planted regressions proven to fail, untouched SQLite Layer 2 ground-truth verifier, and independent read-only audit), we profiled and accelerated both halves of the Hansei test harness **without weakening a single assertion**:

1. **Live Cloud GPU Evaluation Pipeline (50 Real Cases, Untouched SQLite Verifier):**
   - **Baseline (`B0-v1` naive loop, cold T4, `cuda_v13`):** `1,093.67 s` (`18m 14s`) wall time, `862.90 s` inference, `0/50` pass.
   - **Pre-Speedup Hybrid Baseline (`B0-v5` Architectmaxx, cold T4, `cuda_v13`):** `460.30 s` (`7m 40s`) wall time, `106.30 s` inference, `50/50 (100.0%)` pass.
   - **Cold T4 Optimized (`B3` — `cuda_v12` + single-tarball bridge + overlapped `curl`/`zstd`):** **`138.32 s`** (`3.33×` vs `B0-v5`, `7.91×` vs `B0-v1`), `50/50 (100.0%)` pass.
   - **Warm T4 Concurrent (`B5` — `cuda_v12` + single-tarball bridge + `--keep-warm` + `OLLAMA_NUM_PARALLEL=4` + Flash Attention + lossless `f16` KV + 4 threads):** **`48.09 s` end-to-end wall time** (`20.04 s` inference) — **`22.74×` faster wall time** and **`43.05×` faster inference** than `B0-v1` (`9.57×` vs `B0-v5`), `50/50 (100.0%)` pass.
   - **Warm NVIDIA L4 Concurrent (`B6` — `cuda_v12` live-verified on `sm_89` + `OLLAMA_NUM_PARALLEL=8` + 8 threads):** **`13.90 s` inference (`0.278 s/record`)** and **`13.93 s` worker total** — **`62.09×` faster inference** and **`74.35×` faster worker runtime** than `B0-v1`, `50/50 (100.0%)` pass.
   - **Total cloud compute spent across all 7 live GPU runs (`B1`–`B6`):** **`0.29` Colab Compute Units** (`1049.42 → 1049.13` CUs, verified `Active assignments: 0`).

2. **Local Offline 0-CU Unit Test Suite (`134/134` Tests):**
   - **Baseline (`A0`):** `80.30 s` (`134/134` PASS, single core, repeated disk CSV parses).
   - **Optimized (`A2` — immutable stat-keyed CSV cache + C-speed literal-anchor hygiene scan + stdlib multi-core runner):** **`15.77 s`–`23.40 s`** (`3.43×`–`5.09×` faster, `134/134` PASS, zero skipped tests).
   - **Negative Result Caught & Reverted (`A1b`):** A "clever" combined-regex prefilter actually *slowed* the suite (`52.94 s → 57.51 s`) due to Python regex backtracking on multi-megabyte logs; single-variable timing caught and reverted it immediately.

3. **Counter-Intuitive Architecture Finding:**
   - Once GPU compute dropped to `13.9 s–20.0 s`, **cloud/WSL bridge overhead (`27 s–38 s`) became the dominant bottleneck**, surpassing GPU inference itself. On 50-case Colab batches, **warm T4 (`48.09 s` wall at `1.32 CU/hr`) beat warm L4 (`52.40 s` wall at `2.73 CU/hr`) end-to-end at half the hourly cost** because L4's Colab proxy round-trip was `+10.5 s` slower. L4 wins only at larger batch sizes (`>150` cases) or on local/dedicated GPU infrastructure where cloud bridge latency drops to `0 s`.

---

## Methodology & Non-Negotiable Fidelity Gates

Before modifying a single line of production code, we authored `KANSO-EVAL-SPEEDUP.md` and `scripts/benchmark_speedup_eval.py`, then ran a **12-case planted-regression self-test** proving the gate rejects every failure class (`failures=1`, `skipped=1`, `batch_sha256` drift, hygiene leak, `49/50` pass, `F1=1`, `parse_error=1`, forbidden tool call, Jaeger error span).

Every optimization step changed **one variable** and was accepted only if:
- **E1 (Local Fidelity):** `134/134` unit tests pass (`0` errors, `0` failures, `0` skipped).
- **E2 (Determinism):** Test 4 `batch_sha256` remains byte-identical (`632596e2f...`).
- **E3 (Live GPU Fidelity):** Untouched Layer 2 SQLite verifier (`src/cutover_verifier.py`) grades `50/50 (100.0%)`, `F1=F2=F3=F4=F5=0`, `0` parse errors, `0` forbidden tool calls, `500` Jaeger spans (`0` error spans).
- **E4 (Attribution):** Exact phase timings (`install`, `pull`, `warmup`, `inference`, `bridge_overhead`, `wall`) saved from raw receipts into `docs/speedup-whitepaper-ledger.json`.
- **E5 (Security & Hygiene):** `scripts/scan_repo_hygiene.py` reports `0` findings (`859` files scanned) and all cloud runtimes terminate cleanly (`Active assignments: 0`).

---

## Track A: Local 0-CU Test Suite Results (`134/134` Tests)

| Step | Single Variable Changed | Wall Time | Saved vs `A0` | Speedup | Verdict |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **`A0`** | Unmodified baseline (`unittest discover -s tests`, 1 core) | `80.30 s` | — | `1.00×` | Baseline |
| **`A1`** | Stat-keyed immutable in-memory UCI CSV cache (`src/uci_csv_cache.py`, `MappingProxyType`) wired into 5 tracked samplers | `52.94 s` | `-27.36 s` | `1.52×` | **ACCEPTED** |
| **`A1b`** | Whole-file combined-regex prefilter in `scripts/scan_repo_hygiene.py` | `57.51 s` | `-22.79 s` | `1.40×` | **REVERTED** (regression!) |
| **`A1c`** | C-speed `str.__contains__` literal anchors per rule in `scripts/scan_repo_hygiene.py` (`17.47 s → 1.90 s`) | `40.89 s` | `-39.41 s` | `1.96×` | **ACCEPTED** |
| **`A2`** | Stdlib multi-core module runner (`scripts/run_tests_parallel.py`, `ProcessPoolExecutor`) | `23.40 s` *(warm: `15.77 s`)* | `-56.90 s` *(up to `-64.53 s`)* | `3.43×` *(up to `5.09×`)* | **ACCEPTED** |

### Key Lesson From Track A
Profiling before optimizing revealed that **94% of local test time** was not testing logic at all: `~73%` was re-parsing the same immutable 30 MB, 141,712-row CSV file off disk 20+ times, and `~21%` was running 14 regexes line-by-line across 700+ multi-megabyte log files. When a combined regex (`A1b`) backfired due to lookbehind backtracking, single-variable timing exposed the regression immediately; replacing it with mathematically necessary C-speed substring anchors (`A1c`) sped up hygiene scanning by **`9.2×`** (`17.47 s → 1.90 s`) with 100% equivalent detection.

---

## Track B: Live Colab GPU Pipeline Results (Test 4 `v5_architectmaxx`, 50 Cases)

| Step | GPU & Single Variable Changed | Install | Pull | Warmup | Inference | Worker Total | Bridge Ovhd | **Total Wall** | Speedup vs `v1` | Speedup vs `v5` Cold | SQLite Fidelity |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`B0-v1`** | Cold T4, naive loop (`cuda_v13`) | `52.65 s` | `30.01 s` | `85.63 s` | `862.90 s` | `1,035.83 s` | `57.84 s` | **`1,093.67 s`** | `1.00×` | — | `0/50` (Historical) |
| **`B0-v5`** | Cold T4, Architectmaxx (`cuda_v13`) | `79.09 s` | `28.01 s` | `97.96 s` | `106.30 s` | `315.80 s` | `144.50 s` | **`460.30 s`** | `2.38×` | `1.00×` | **`50/50`** (`F1–F5=0`) |
| **`B1`** | Cold T4 + `OLLAMA_LLM_LIBRARY=cuda_v12` + `KEEP_ALIVE=-1` | `40.55 s` | `22.01 s` | **`4.13 s`** | **`38.27 s`** | `107.73 s` | `65.65 s` | **`173.38 s`** | `6.31×` | `2.65×` | **`50/50`** (`F1–F5=0`) |
| **`B2`** | Cold T4 + Single-tarball bundle upload/download + fast `wslpath` | `53.08 s` | `24.01 s` | `3.49 s` | `37.74 s` | `120.89 s` | **`36.05 s`** | **`156.95 s`** | `6.97×` | `2.93×` | **`50/50`** (`F1–F5=0`) |
| **`B3`** | Cold T4 + Overlapped `curl`/`zstd` install *(kept warm)* | `41.33 s` | `22.01 s` | `4.46 s` | `38.06 s` | `108.59 s` | `29.73 s` | **`138.32 s`** | `7.91×` | `3.33×` | **`50/50`** (`F1–F5=0`) |
| **`B4`** | Warm T4 reuse (`--keep-warm`, sequential) | **`0.00 s`** | **`0.00 s`** | **`0.00 s`** | `33.85 s` | `33.89 s` | `27.15 s` | **`61.03 s`** | `17.92×` | `7.54×` | **`50/50`** (`F1–F5=0`) |
| **`B5`** | Warm T4 + `NUM_PARALLEL=4`, FlashAttn, `f16` KV, 4 threads | `0.00 s` | `0.00 s` | `0.00 s` | **`20.04 s`** | **`20.09 s`** | `28.00 s` | **`48.09 s`** | **`22.74×`** | **`9.57×`** | **`50/50`** (`F1–F5=0`) |
| **`B6-cold`** | Cold **L4** + `cuda_v12` (`sm_89` SASS) + `NUM_PARALLEL=8` *(kept warm)* | `34.56 s` | `18.00 s` | **`3.05 s`** | `19.93 s` | `77.72 s` | `150.00 s` | `227.72 s` | `4.80×` | `2.02×` | **`50/50`** (`F1–F5=0`) |
| **`B6`** | Warm **L4** + `cuda_v12` + `NUM_PARALLEL=8`, FlashAttn, `f16` KV, 8 threads | `0.00 s` | `0.00 s` | `0.00 s` | **`13.90 s`** | **`13.93 s`** | `38.47 s` | **`52.40 s`** | `20.87×` | `8.78×` | **`50/50`** (`F1–F5=0`) |

### Deep-Dive Technical Findings From Track B

1. **The `cuda_v13` PTX-Only Tax (Root Cause Proven Upstream + Live on T4 and L4):**
   Ollama's upstream `CMakePresets.json` compiles `cuda_v13` with `-virtual` PTX-only targets (`75-virtual;80-virtual;89-virtual;90-virtual;120-virtual`), forcing every fresh ephemeral VM (empty NVIDIA JIT cache) to compile kernels from scratch (`166.3 s` on T4; `132.9 s` on L4 in Test 1 `v9`). Its co-installed sibling `/usr/lib/ollama/cuda_v12/libggml-cuda.so` ships **real precompiled native SASS** (`75;80;89;90;90a;120`). Pinning `OLLAMA_LLM_LIBRARY=cuda_v12` slashed cold warmup from **`97.96 s → 4.13 s`** (`23.7×`) on T4 and **`73.47 s → 3.05 s`** (`24.1×`) on L4 — while preserving `NATIVE_FP8 = 1` on L4!

2. **Collapsing 13 Sequential Cloud Round Trips into 2 (`B2`):**
   Replacing 2 remote `mkdir` executions + 7 individual uploads + 4 individual downloads + 11 `wsl.exe wslpath -u` subprocesses with `upload_bundle()` / `download_bundle()` tarballs + pure-Python Windows→WSL path translation cut bridge overhead from `65.65 s` (`B1`) to `36.05 s` (`B2`) — saving `~30 s` on every run with zero fidelity change.

3. **Saturating Idle GPU Memory Bandwidth (`B5` & `B6`):**
   A `Q4_K_M` 4B model occupies only `2.4 GB` VRAM, leaving `>80%` of a `15 GB` T4 (`24 GB` L4) idle under single-threaded calls. Enabling `OLLAMA_NUM_PARALLEL=4` (T4) / `8` (L4), `OLLAMA_FLASH_ATTENTION=1`, lossless `OLLAMA_KV_CACHE_TYPE=f16`, `num_ctx=2048`, and `ThreadPoolExecutor` cut 50-case inference to **`20.04 s`** on T4 (`43.1×` faster than `v1`) and **`13.90 s`** on L4 (`62.1×` faster than `v1`) while maintaining **`50/50` (`F1–F5=0`)** and exact deterministic output ordering.

4. **The Cloud Bridge Wall (`48.09 s` T4 vs `52.40 s` L4):**
   On a 50-case batch, eliminating GPU waste exposed the next Amdahl's Law floor: `27 s–38 s` of Colab proxy/WSL transport. Reaching true **`100×` end-to-end wall speedup** (`<11 s` total wall time vs `1,093.7 s`) requires either (a) running the same `cuda_v12` + `NUM_PARALLEL=8` worker on a local/persistent GPU (`0 s` bridge overhead → `~13.9 s` wall, or `~4–6 s` on vLLM/A100), or (b) adding dev-tier workflows (`--canary 10` fast-fail slice + content-addressed `--replay-cache` with mandatory `--no-cache` on release gates).

---

## Honest Methodological Caveats (Audited Independently)

Per Hansei Build Principle 5.4 (*Never grade your own homework*), an independent read-only verifier audited all 351 ledger fields against raw disk receipts and surfaced these exact caveats to preserve scientific integrity:

1. **Warm-run teardown exclusion:** `B3`, `B4`, `B5`, `B6-cold`, and `B6` ran with `kept_warm=true`, excluding `~4 s` of `colab stop` + `verify_zero_active` from their `wall_elapsed_sec` (whereas `B0-v5`, `B1`, and `B2` included cold teardown).
2. **Same frozen 50-case dev batch:** All Track B runs evaluated the same deterministic 50-case dev batch (`seed=20261216`). This proves zero optimization regression; out-of-sample generalization requires a separate unseen 50-case holdout run.
3. **Single-sample (`n=1`) cloud variance:** Network downloads (`install_sec`: `34.6 s–53.1 s`) and Colab GPU allocation queues (`B6-cold` L4 provision: `150.0 s` overhead; first attempt timed out at `180 s`) exhibit natural cloud jitter.
4. **`B1` metadata fallback:** `B1/out/worker_meta.json` preceded our `B2` logging patch, so the ledger's `ollama_llm_library` shows `"<default>"` for `B1`; raw `B1/out/ollama_serve.log` confirms `cuda_v12` was loaded on Tesla T4.
5. **Asynchronous CU billing ticks:** Individual warm steps display `cu_delta: 0.0` because Colab debits CUs on coarse intervals; net account balance across the full `B1`–`B6` study moved `1049.42 → 1049.13` (`0.29` CUs total).
6. **`num_ctx` reload penalty on `B6-cold`:** `_warmup_model` preloaded at default `num_ctx=4096`, while Turn 1 passed `num_ctx=2048`, causing a one-time `~3–4 s` model reload inside `B6-cold`'s `first_turn_ms` (`9,016 ms`, `inference_sec=19.93 s`) vs warm `B6` (`13.90 s`).
7. **Per-request latency vs batch throughput:** Under concurrency (`B5`/`B6`), individual request median latency rises (`1,697 ms → 3,699 ms → 5,061 ms`) due to shared GPU batching while total batch wall inference time drops sharply (`33.85 s → 20.04 s → 13.90 s`).
8. **AST test allowlist update (`B2`):** Zero ground-truth verifier assertions were modified (`src/cutover_verifier.py` untouched); `tests/test_cutover_loop.py` updated its AST allowlist in `test_09` to permit the new `ColabSession.upload_bundle` / `download_bundle` methods.
9. **Deferred scope (`B7`):** Step `B7` (`--canary 10` + `--replay-cache`) is specified in `KANSO-EVAL-SPEEDUP.md` as next-phase dev acceleration and is intentionally excluded from measured ledger totals until benchmarked.

---

## Reproducibility

- **Eval self-test:** `python scripts/benchmark_speedup_eval.py --verify-eval-gate`
- **Local parallel suite:** `python scripts/run_tests_parallel.py --verbose-timings`
- **Hygiene scan:** `python scripts/scan_repo_hygiene.py --skip-git-log`
- **Raw receipts:** `experiments/test-04-servicenow-cutover/speedup_runs/sp_b{1..6}_*/` and `docs/speedup-whitepaper-ledger.json`
