# Test 0: Windows -> WSL -> Colab Bridge Case Study

**Status:** `INDIVIDUALLY VERIFIED` (Green 0.1, Red 0.2, and Red 0.3 each passed live on Tesla T4 across separate runs; single-pass `overall_passed: true` re-run queued after Colab's rapid-churn `HTTP 503` cooldown)  
**Design Rationale:** [00_design_notes.md](00_design_notes.md)  
**Connection Spec:** [../../docs/colab-connection-spec.md](../../docs/colab-connection-spec.md)

---

## Live Run Telemetry Summary

| Metric | Measured Value |
|---|---|
| **Live Window (UTC)** | `2026-12-17T05:08:44Z` to `2026-12-17T05:20:32Z` |
| **Target GPU Model** | `Tesla T4` (`15,360 MB` VRAM) |
| **Green 0.1 Runtime Duration (v2 / v3 / v4)** | `17.401s` (wall `22.005s`) / `26.918s` (wall `31.403s`) / `27.843s` (wall `31.51s`) |
| **Standalone Red 0.3 Runtime Duration** | `26.001s` (wall `32.66s`) |
| **Colab CU Balance (Start -> End)** | `1071.07` -> `1071.05` |
| **Total Compute Units Consumed (All Runs)** | `0.02 CUs` |
| **Post-Run Active Runtimes (`colab sessions`)** | `0` (`active_assignments_after: 0`, `usage_rate_per_hr: 0.0`) |

---

## Iteration Evolution (v1 -> v2 -> v3 -> Standalone Red 0.3 -> v4)

| Iteration | Run ID / Path | Outcome | Operational Finding |
|---|---|---|---|
| **v1** | `runs/20261217T050844Z/test_00_summary.json` | Red 0.2 `PASS`; Green 0.1 & Red 0.3 `FAIL` (`41.314s`, `0.0` CU delta) | Caught `wsl --` stripping `\` before `wslpath -u` (`C:Usersdemo...`); `finally: colab stop` still tore down cleanly (`status: "stopped_with_error"`, `verified_zero_active: true`). |
| **v2** | `runs/20261217T051138Z/test_00_summary.json` | **Green 0.1 `PASS`**, Red 0.2 `PASS`; Red 0.3 `FAIL` (`48.462s`, `0.0` CU delta) | `wsl --exec` fix verified live on `Tesla T4` (`15,360 MB`, seed `20261216`, SHA-256 match in `17.401s`). Sequential Red 0.3 surfaced Colab's proxy-recycling race on initial `nvidia-smi` probe and tore down cleanly. |
| **v3** | `runs/20261217T051405Z/test_00_summary.json` | Green 0.1 `PASS`, Red 0.2 `PASS`; Red 0.3 `FAIL` (`63.629s`, `0.0` CU delta) | Surfaced head-truncated `urllib3/connectionpool.py:470 in _make_request` error snippet during immediate re-provision; motivated switching compact snippets to preserve the last 500 chars (tail), adding `--cooldown-sec 15.0`, and raising probe warm-up to `5 x 4.0s`. |
| **Red 0.3 Standalone** | `runs/20261217T051655Z_red_0_3/red_0_3_receipt.json` | **Red 0.3 `PASS`** (`26.001s` runtime, `32.66s` wall, `0.0` CU delta) | Standalone live `Tesla T4` (`15,360 MB`) run (`hansei-diag-r03`, archived verbatim) caught `RuntimeError: HANSEI_PLANTED_CRASH_0_3`, wrote `red_0_3_stderr.log`, ran `finally: colab stop`, recorded `status: "stopped_with_error"`, and confirmed `verified_zero_active: true`. |
| **v4** | `runs/20261217T051812Z/test_00_summary.json` | Green 0.1 `PASS`, Red 0.2 `PASS`; Red 0.3 `HTTP 503` (`140.264s`, `0.0` CU delta) | Confirmed Green 0.1 + Red 0.2 repeatability, while attempting allocation #9 after 8 completed T4 cycles in ~10 minutes triggered Colab's per-account rapid-churn `HTTP 503` throttle; `active_assignments_after: 0`. |

---

## Green & Red Live Verification Table

| Gate | Scenario | Measured Result | Status | Receipt Artifact |
|---|---|---|---|---|
| **Green 0.1** | Seed `20261216` round-trip + `nvidia-smi` + `smoke_out.json` SHA-256 match + `colab stop` | `Tesla T4` (`15,360 MB`), `seed: 20261216`, SHA-256 `c8bab68d662f9dd4f4663b5bb076281cead4b4cc418c09a448f80f71ec3c5559`, `status: "stopped"`, `verified_zero_active: true` (`17.401s` in v2; also passed in v3 & v4) | **PASS** | [runs/20261217T051138Z/test_00_summary.json](runs/20261217T051138Z/test_00_summary.json) |
| **Red 0.2** | Wrong-account preflight abort (`wrong-work-account@example.com`) | `PreflightError` raised via `whoami` before `colab new`; `colab_new_never_called: true`, `lockfile_not_created: true`, `cu_delta: 0.0` (passed in v1–v4) | **PASS** | [runs/20261217T051812Z/test_00_summary.json](runs/20261217T051812Z/test_00_summary.json) |
| **Red 0.3** | Forced mid-run `RuntimeError` inside Colab script | `RemoteExecutionError` captured `RuntimeError: HANSEI_PLANTED_CRASH_0_3` on `Tesla T4` (`15,360 MB`), `finally: colab stop` executed (`status: "stopped_with_error"`, `verified_zero_active: true`, `26.001s`) | **PASS** | [runs/20261217T051655Z_red_0_3/red_0_3_receipt.json](runs/20261217T051655Z_red_0_3/red_0_3_receipt.json) |

---

## Fail-Safe & Teardown Evidence

- **SHA-256 Verification (Green 0.1):** Local `payload.json` SHA-256 (`c8bab68d662f9dd4f4663b5bb076281cead4b4cc418c09a448f80f71ec3c5559`) was verified remotely on Colab and matched inside downloaded `smoke_out.json` with `seed: 20261216` across v2, v3, and v4 (`seed_matches: true`, `sha256_matches: true`, `vram_meets_min: true`).
- **Preflight Abort Proof (Red 0.2):** `invoked_subcommands: ["usage", "whoami", "usage"]`, `colab_new_never_called: true`, `zero_cu_delta: true`.
- **Crash Traceback & `finally` Teardown Proof (Red 0.3):** `red_0_3_stderr.log` captured `RuntimeError: HANSEI_PLANTED_CRASH_0_3` from `/tmp/ipykernel_1885/1820991864.py`; `red_0_3_receipt.json` recorded `status: "stopped_with_error"` and `verified_zero_active: true`.
- **Architectural Implication for Test 1+:** Attempting allocation #9 after 8 completed T4 cycles in ~10 minutes triggered Colab's `HTTP 503` allocation throttle in v4 (`runs/20261217T051812Z/test_00_summary.json`). Test 1+ therefore batches all 50 evaluation cases and verifier checks inside **1 provisioned VM session** rather than churning separate VMs per test.
