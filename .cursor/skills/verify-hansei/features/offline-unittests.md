# Offline unit tests

The offline suite is the zero-CU user path that proves bridge guardrails, warm-session watchdog, experiment loops, and showcase static contracts without allocating Colab.

## Sub-features

- `unittest-discover` runs every `tests/test_*.py` module.
- `unittest-bridge-watchdog` runs the CSV-free subset used by doctor.
- `unittest-csv-gated` runs sampler/verifier/dry-run tests that need local UCI 498.
- `unittest-showcase` runs `tests/test_showcase_site.py` (needs Node for the DOM verifier).

## How to get to it (user POV)

- From the repo root, as documented in `README.md`: `python -m unittest discover -s tests -v`.
- Equivalent top-level pinning used in experiment READMEs: `python -m unittest discover -s tests -t . -v`.
- Single module: `python -m unittest tests.test_colab_bridge -v`.

## Driving it with python CLI

Preconditions:

- Doctor import check printed `__HANSEI_JOB_OK__`.
- Cwd is the repository root.

- **Doctor subset.** Run `python3 -m unittest tests.test_colab_bridge tests.test_warm_watchdog -v`. Copy the transcript to `$HANSEI_VERIFY_ARTIFACTS/unittest-bridge-watchdog.txt`. On Windows, exit `0` with 18 + 16 `ok`. On POSIX, `test_04_windows_path_with_spaces_wslpath_translation` and `test_13_windows_backslashes_and_spaces_passed_verbatim_via_exec` are **BLOCKED** (they expect `wslpath -u` `/mnt/c/...`; Linux `abspath` prefixes cwd). All other tests in those modules must still be `ok`.
- **Full discover.** Run `python3 -m unittest discover -s tests -t . -v`. Exit code `0` when CSV and Node preconditions hold. README Test 5 status names **127** tests (`23` handoff + `7` showcase + `18` bridge + `12` connector + `14` cutover + `10` migration + `27` triage + `16` watchdog). Record the `Ran N tests` line.
- **CSV-gated skip.** If `../agent-loop-data/uci-498/incident_event_log.csv` is missing, classes decorated with `@unittest.skipUnless(... CSV ...)` skip. That is **BLOCKED** for those sub-features, not FAIL, as long as skipped tests print `skipped`.
- **Showcase module.** Run `python3 -m unittest tests.test_showcase_site -v`. Exit `0` requires `node` on `PATH` (`test_06_headless_node_dom_verifier_passes` shells out to `scripts/verify_showcase_dom.mjs`).
- **Proof.** Save the full unittest stdout/stderr and the `Ran N tests in …` / `OK` footer. Do not claim 127/127 if skips occurred.

## Gotchas

- `tests/test_triage_loop.py` resolves CSV via `parents[2] / "agent-loop-data/..."`. `tests/test_*_loop.py` for Tests 2–5 use `REPO_ROOT.parent / "agent-loop-data/..."`. Both are the sibling of the repo, not a file inside git.
- Showcase `test_06` fails if Node is absent — that is FAIL of the showcase module, not of bridge tests.
- Unittest spends 0 CUs. A hang of many minutes is FAIL, not a live Colab run.
- Do not "fix" POSIX `wslpath` failures by editing `src/colab_bridge.py` during verification. They are an OS precondition, not a map defect.
