# KANSO-EVAL-SPEEDUP — Hansei Testing Speedup Evaluation Contract

> **Purpose:** Measure single-variable speedup optimizations across both the local 0-CU unit-test suite (Track A) and the live Google Colab GPU evaluation pipeline (Track B) while proving **zero fidelity loss** against untouched ground-truth verifiers. All receipts feed the Speedup White Paper Ledger (`docs/speedup-whitepaper-ledger.json`).

---

## 1. Frozen Benchmark Targets

| Track | Target | Frozen Fingerprint / Pass Criteria |
| :--- | :--- | :--- |
| **Track A (Local 0-CU)** | Full Hansei unit test suite (`tests/test_*.py`) | `134/134` tests PASS, `0` errors, `0` failures, `0` skipped; Test 4 `batch_sha256 == 632596e2f08f09ccf4d1fb49c7a78f60f5af35760da202e397525430b4efc512` |
| **Track B (Live Colab GPU)** | Test 4 (`test-04-servicenow-cutover`) `v5_architectmaxx`, 50 UCI waves (`seed=20261216`, `qwen3:4b-instruct-2507-q4_K_M`, `temp=0`, `think=false`) | `50/50 (100.0%)` via untouched Layer 2 SQLite verifier (`src/cutover_verifier.py`); `F1=F2=F3=F4=F5=0`; `0` parse errors; `0` forbidden tool calls; `500` Jaeger spans (`0` error spans) |

---

## 2. Five Non-Negotiable Acceptance Gates (Fail-Closed)

An optimization step is **ACCEPTED** into the white-paper ledger ONLY if ALL 5 gates pass:

- **Gate E1 (Local Fidelity Lock):** All `134` unit tests pass with zero assertion edits and zero skipped tests.
- **Gate E2 (Determinism Lock):** `batch_sha256` matches the frozen baseline, `dry-run` scores `50/50`, and `--dry-run-plant-failures` scores `45/50` with `F1–F5 >= 1` (proving the grader still fails when failures are planted).
- **Gate E3 (Live GPU Fidelity Lock — Track B):** Live run on real Colab GPU scores `50/50 (100.0%)`, `F1–F5 = 0`, `parse_error_cases = 0`, `forbidden_tool_calls_total = 0`, `all_acceptance_gates_pass = true`.
- **Gate E4 (Single-Variable Attribution):** Exactly ONE optimization variable changes per step. Every step logs exact measured phase timings (`install_sec`, `pull_sec`, `warmup_sec`, `inference_sec`, `worker_total_sec`, `bridge_overhead_sec`, `wall_elapsed_sec`, `cu_delta`) and links to its raw receipt file on disk.
- **Gate E5 (Security & Cleanup Lock):** `python scripts/scan_repo_hygiene.py` reports `0` findings; every Colab run ends with verified `Active assignments: 0` (or explicit `kept_warm` with active idle watchdog during chained warm steps, followed by verified `0` active at experiment end).

---

## 3. Single-Variable Experiment Ladder

### Track A — Local 0-CU Test Suite
| Step | Single Variable Changed | Target Metric |
| :--- | :--- | :--- |
| **`A0`** | Unmodified baseline (`unittest discover -s tests`) | Baseline wall-clock seconds (`~65.8 s`) + per-module breakdown |
| **`A1`** | Shared `mtime+size`-keyed in-memory UCI CSV row cache (`src/uci_csv_cache.py`) | Eliminate 20× repeated disk parse of 141,712-row CSV |
| **`A2`** | Stdlib parallel module runner (`scripts/run_tests_parallel.py`) | Parallelize across CPU cores while preserving `unittest discover` compatibility |

### Track B — Live Colab GPU Pipeline (Test 4 `v5_architectmaxx`, 50 Cases)
| Step | Single Variable Changed | Target Metric |
| :--- | :--- | :--- |
| **`B0-v1`** | Historical baseline: Test 4 `v1` naive cold T4 (`cuda_v13`) | `1,093.7 s` (`0/50`) — already recorded on disk |
| **`B0-v5`** | Historical baseline: Test 4 `v5` Architectmaxx cold T4 (`cuda_v13`) | `460.3 s` (`50/50`, `warm=98.0 s`, `inf=106.3 s`, `ovhd=144.5 s`) — already recorded on disk |
| **`B1`** | `OLLAMA_LLM_LIBRARY=cuda_v12` + `OLLAMA_KEEP_ALIVE=-1` on fresh cold T4 | Cold `warmup_sec` + Turn 1 JIT elimination (`-160 s` target) |
| **`B2`** | Single-tarball upload/download + pure-Python Windows→WSL path translation | `bridge_overhead_sec` reduction (`-50–80 s` target) |
| **`B3`** | Parallel cold Ollama setup (`apt-get zstd` overlapped with `curl` download) | Cold `install_sec` reduction (`-35–55 s` target) |
| **`B4`** | Warm T4 session reuse (`--keep-warm`) | `install_sec + pull_sec + warmup_sec -> 0.0 s` |
| **`B5`** | Concurrent GPU batching (`OLLAMA_NUM_PARALLEL=4`, `OLLAMA_FLASH_ATTENTION=1`, lossless `f16` KV cache, `num_ctx=2048`, `ThreadPoolExecutor(4)`) on warm T4 | Steady `inference_sec` reduction (`38 s -> ~10–15 s` target) |
| **`B6`** | Warm **L4** (`cuda_v12` + `OLLAMA_NUM_PARALLEL=8` + `ThreadPoolExecutor(8)`) | Verify `L4 + cuda_v12` live AND measure peak warm L4 wall + inference speed |
| **`B7`** | Dev iteration workflow: `--canary 10` stratified fast-fail slice + content-addressed `--replay-cache` (with `--no-cache` mandatory on final gate) | Dev iteration feedback loop under `5 s` without weakening full 50-case release gate |

---

## 4. Verifier Self-Test (Planted Failure Check)

Before accepting any optimization step, `scripts/benchmark_speedup_eval.py --verify-eval-gate` MUST confirm that injecting a synthetic failure (e.g., `passed_cases=49` or `F1=1` or mismatched `batch_sha256`) causes the eval gate to return `ACCEPTED = False`.
