---
name: verify-hansei
description: Drive and prove Hansei's Python CLI evaluation harness, experiment runners, and zero-CDN career showcase. Use when verifying Hansei behavior, a change under src/, experiments/, scripts/, tests/, or site/, or before claiming a run PASS/FAIL/BLOCKED.
---

# Verify Hansei

Hansei is a fail-closed, stdlib-only Python evaluation harness (Python `>=3.11`, `dependencies = []`) plus a static career showcase. Users touch CLIs, unittest, JSON receipts, and the showcase UI. There is no application API server.

This skill is for the next agent, not a human. Read the [feature map](features/README.md) before driving. Prove the mapped entry points; do not substitute an internal setter or a different path and call the feature verified.

## Launch

Hansei has two launch modes. Pick the one the feature file names.

### CLI / experiment / unittest (no long-lived server)

From the repository root, with `PYTHONPATH` unset (imports are `src.*` with cwd = repo root):

```bash
python3 -c "import sys; assert sys.version_info >= (3, 11)"
python3 -c "from src.colab_bridge import ColabBridge, COMPLETION_SENTINEL; print(COMPLETION_SENTINEL)"
```

Ready when that print is `__HANSEI_JOB_OK__`. Each drive then starts its own short-lived process (`python -m unittest …`, `python src/colab_bridge.py …`, `python experiments/…/run_test_0N.py …`). Do not keep a leftover Python process.

### Career showcase (static web)

The committed site is `site/index.html` (zero CDN, zero `fetch()`). Two equivalent user URLs exist:

- Production: `https://dadshorts.github.io/hansei/`
- Local HTTP (preferred for screenshots; `file://` also works per `site/README.md`):

```bash
python3 -m http.server "${HANSEI_SHOWCASE_PORT:-8765}" --bind 127.0.0.1 --directory site
```

Ready when `curl -fsS "http://127.0.0.1:${HANSEI_SHOWCASE_PORT:-8765}/"` returns HTML containing `id="tab-overview"` and `Hansei`. Record the real URL you opened (GitHub Pages or `http://127.0.0.1:<port>/`), never only a workspace path.

Windows users can also double-click `Start-Hansei-Showcase.bat`, which runs `start "" "%~dp0site\index.html"` (`file://`).

### Live Colab (Windows + WSL only)

Live `--mode live` runners and `python src/colab_bridge.py preflight` require:

- Windows host with WSL distro `Ubuntu-24.04` (`HANSEI_WSL_DISTRO`, default)
- `google-colab-cli` as `HANSEI_WSL_COLAB_BIN` (default `colab`)
- `HANSEI_ALLOWED_COLAB_EMAIL` (personal oauth2 account)

This Linux cloud environment has no `wsl`. Treat live Colab as **BLOCKED** unless those gates actually pass doctor. Do not invent CU telemetry.

### Isolation

- Offline unittest and dry-run experiment runners may run in parallel if each uses a unique `--run-id` / `--runs-dir`.
- Warm Colab state is shared at repo-root `.colab_warm_session.json` and `.colab_warm_last_stop.json`. **Refuse to double-drive** a warm session you did not start. Do not `stop` a session whose `session_name` you did not provision in this run.
- Showcase: bind `127.0.0.1` on a port you chose; do not kill someone else's listener.

## Doctor

Run this read-only check **before the first drive**, on every fresh shell, and after any failed drive. An instance that fails doctor is not worth driving.

```bash
RUN_ID="${HANSEI_VERIFY_RUN_ID:-$(date -u +%Y%m%dT%H%M%SZ)}"
ART="${HANSEI_VERIFY_ARTIFACTS:-/tmp/hansei-verify-$RUN_ID}"
mkdir -p "$ART"
python3 -c "import sys; v=sys.version_info; print(f'python={v.major}.{v.minor}.{v.micro}'); raise SystemExit(0 if v>=(3,11) else 1)" | tee "$ART/doctor-python.txt"
python3 -c "from src.colab_bridge import COMPLETION_SENTINEL; print(COMPLETION_SENTINEL)" | tee "$ART/doctor-import.txt"
git ls-files "*.csv" "*.zip" | tee "$ART/doctor-git-ls-files.txt"
python3 scripts/scan_repo_hygiene.py --skip-git-log | tee "$ART/doctor-hygiene.json"
python3 -m unittest tests.test_colab_bridge tests.test_warm_watchdog -v | tee "$ART/doctor-unittest.txt"
```

Run those two modules in full. On Windows, require exit `0`. On POSIX, `test_04_windows_path_with_spaces_wslpath_translation` and `test_13_windows_backslashes_and_spaces_passed_verbatim_via_exec` assert `wslpath -u` `/mnt/c/...` while `os.path.abspath` prefixes the Linux cwd — classify those two as **BLOCKED** (wrong OS), and require every other test in the two modules to be `ok`. Do not edit product code to make POSIX look like Windows.

Require:

| Check | Pass signal |
|---|---|
| Python | `>=3.11` |
| Import | stdout exactly `__HANSEI_JOB_OK__` |
| Tracked datasets | `git ls-files "*.csv" "*.zip"` is empty |
| Hygiene | JSON `"status": "clean"` and `"finding_count": 0`, exit `0` |
| Offline bridge/watchdog tests | 0 CUs. Windows: 18+16 `ok`. POSIX: the two `wslpath` tests BLOCKED; remaining bridge + all 16 watchdog `ok`. |

Optional (report, do not fail doctor):

```bash
test -f "${HANSEI_UCI_CSV_PATH:-$(python3 -c 'from pathlib import Path; print(Path.cwd().parent / "agent-loop-data" / "uci-498" / "incident_event_log.csv")')}" && echo csv_present || echo csv_missing
command -v wsl || true
command -v node || true
test -n "${HANSEI_ALLOWED_COLAB_EMAIL:-}" && echo email_configured || echo email_unset
```

- CSV missing → experiment dry-run/live runners and CSV-gated unittest classes are **BLOCKED**; continue with bridge/watchdog/showcase static tests.
- No `wsl` / no allowed email → live Colab and `preflight` are **BLOCKED**.
- No `node` → `node scripts/verify_showcase_dom.mjs` is **BLOCKED**; browser drive of the showcase can still proceed.

For a local showcase server, doctor also requires `curl -fsS` of the URL you launched, with `Hansei` in the body.

## Drive

There is no `control-*` helper. Drive with the repo's own CLIs from the repo root, `allow_abbrev=False` on Test 1–5 / warm / hygiene parsers.

- **Unittest:** `python3 -m unittest discover -s tests -t . -v` (README also documents `python3 -m unittest discover -s tests -v`).
- **Bridge CLI:** `python3 src/colab_bridge.py preflight|cleanup-orphans …` (there is no `src/__main__.py`; do not use `python -m src.colab_bridge`).
- **Warm session:** `python3 scripts/colab_warm.py status|touch|stop` and `python3 scripts/colab_idle_watchdog.py --once`.
- **Experiments:** `python3 experiments/test-0N-…/run_test_0N.py` with flags from that feature file.
- **Jaeger exporters:** `python3 src/<exporter>.py` with `--no-push` unless a Jaeger OTLP endpoint at `http://localhost:4318/v1/traces` is actually up.
- **Showcase compile:** `python3 scripts/build_showcase_data.py` (writes `site/data/telemetry.js`).
- **Showcase headless:** `node scripts/verify_showcase_dom.mjs` (expects JSON `"status": "PASS"` on stdout).
- **Showcase UI:** browser against the real URL from Launch. Stable handles are tab `role="tab"` names (`Overview`, `Experiments`, `Traces`, `Architecture`, `Playbook`, `Receipts`) and ids in `site/index.html` (`tab-overview`, `btn-hero-traces`, `btn-mode-detective`, `roi-volume`, `trace-search`).

Prefer those names over coordinates. Treat every command in a feature file as literal.

## Evidence

Proof artifacts live in `$HANSEI_VERIFY_ARTIFACTS` (default `/tmp/hansei-verify-$RUN_ID`). Cleanup must not delete this directory.

Standards:

- Exercise the **user path** in the feature file (CLI flags, browser tabs), not library calls that skip argparse / Layer 2.
- Capture the **action and the resulting state**: command + argv, exit code, stdout, stderr, and a second read of the written receipt (`test_0N_summary.json`, `verifier_report.json`, `.colab_warm_session.json`, `jaeger_trace.json`).
- **Real URLs and outputs only.** Cite `https://dadshorts.github.io/hansei/`, `http://127.0.0.1:<port>/`, or `http://localhost:16686/trace/<trace_id>` when those services were actually opened. Never present a workspace path such as `/agent/repos/hansei/site/index.html` or a box-only `/tmp/...` path as if it were the user-facing URL. Copy receipt JSON into `$HANSEI_VERIFY_ARTIFACTS` and quote the fields you asserted.
- Screenshots: required for showcase UI proof (page identity `Hansei`, active tab, and the mutated control). Optional for Jaeger UI only if you actually pushed OTLP and opened `http://localhost:16686/trace/<id>`.
- Dry-run is 0 CU and must not call `ColabBridge`. Confirm by absence of `colab_session.json` / `colab_session.lock.json` with a live `status`, and `gpu` / `colab_receipt.mode` fields in the summary. Do not trust the flag name alone.
- Mocks are allowed only inside `tests/` (FakeRunner). Production runners must hit the real sampler/verifier/bridge.

## Cleanup

- Kill only the `python3 -m http.server` you started (the PID you recorded). Never `pkill -f http.server` or `pkill python`.
- Do not `colab_warm.py stop` unless this run created the warm session.
- Leave experiment `runs/` receipts that already exist in git; if you created a throwaway `--runs-dir` under `/tmp`, you may delete that runs dir **after** copying summaries into `$HANSEI_VERIFY_ARTIFACTS`.
- Evidence in `$HANSEI_VERIFY_ARTIFACTS` survives teardown.

## Verdict rules

Every mapped sub-feature is one of:

| Verdict | When |
|---|---|
| **PASS** | Doctor passed; the feature's commands were run; the observable end state in the feature file was met; evidence (stdout/JSON/screenshot/URL) is in `$HANSEI_VERIFY_ARTIFACTS`. |
| **FAIL** | The journey ran and the end state was wrong (nonzero exit when the feature requires 0, missing `planted_failures_verified`, hygiene findings, DOM verifier not `PASS`, showcase tab missing copy, live run without `verified_zero_active: true`). |
| **BLOCKED** | Doctor or a named precondition failed (no CSV, no WSL, no `HANSEI_ALLOWED_COLAB_EMAIL`, no Node, Jaeger down when `--push-jaeger` was required, shared warm session). Record the exact command attempted and the unmet gate. Do not mark the feature PASS via a different entry point. |

- **Defaults + real data (RUNTIME gate):** FAIL any PR without a pasted smoke run using default config (no test env overrides), real data, and the real runtime. Fixture-only tests are not proof.
- **Fix-round gate (FIXPASS):** On every fix round, FAIL if the diff removes or loosens a guard or test without naming it in the PR description, and FAIL unless at least one test covers the stated rule beyond the exact example in the fix list.

`Test 3`, `Test 4`, and `Test 5` `main()` always `return 0` after a successful function return. **Exit code 0 is not a pass.** Read `planted_failures_verified`, `all_acceptance_gates_pass`, and `failure_class_counts` in `test_0N_summary.json`.

Do not report a skipped live Colab path as verified by dry-run.

## Feature map

Maintained recipes: [features/README.md](features/README.md). Keep the map honest with `/maintain-verification-skill`.
