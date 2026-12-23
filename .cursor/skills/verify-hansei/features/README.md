# Hansei verification map

This directory is the maintained source for verifying Hansei's user-facing behavior. Read this index before driving, then use the matching feature file as the recipe.

Hansei is not a multi-route SPA with deep links. The showcase uses in-page tabs (no URL hash). Experiment surfaces are Python CLIs that write JSON receipts under `experiments/test-0N-*/runs/<run-id>/`.

## Baseline preconditions

- Working directory is the Hansei repository root.
- Python `>=3.11` with stdlib only (`pyproject.toml` `dependencies = []`).
- `HANSEI_VERIFY_ARTIFACTS` is set (or default `/tmp/hansei-verify-$RUN_ID`) and exists.
- Doctor from [SKILL.md](../SKILL.md) has passed in this shell.
- Never drive a Colab warm session or HTTP server this run did not start.
- Live Colab requires Windows + WSL `Ubuntu-24.04` + `HANSEI_ALLOWED_COLAB_EMAIL`. Without those, mark live sub-features **BLOCKED**.

## Driving conventions

- Start every recipe from the baseline unless its preconditions say otherwise.
- Run CLIs from the repo root with the literal argv in the feature file.
- Showcase: prefer ARIA tab names and element ids from `site/index.html`.
- Restore nothing in git. Copy receipts into `$HANSEI_VERIFY_ARTIFACTS` before deleting any `/tmp` runs dir.
- CSV-gated journeys need `HANSEI_UCI_CSV_PATH` or the sibling file `../agent-loop-data/uci-498/incident_event_log.csv` relative to the repo root. If it is missing, report **BLOCKED**.

## Proof and skip reporting

- CLI proof: argv, exit code, stdout, stderr, and a second read of the written JSON.
- UI proof: real URL (`https://dadshorts.github.io/hansei/` or `http://127.0.0.1:<port>/`), screenshot with the wordmark `Hansei`, and the control you changed.
- Mutation proof: re-read the receipt or DOM after the action.
- Record the feature ID with every artifact.
- An unreachable path is **BLOCKED** with the attempted command and unmet precondition. Do not count a different path as coverage.

## Feature entry contract

Each feature file starts with an H1 and one paragraph, then exactly four H2 sections:

1. `Sub-features`
2. `How to get to it (user POV)`
3. `Driving it with python CLI` (showcase file uses `Driving it with python CLI and browser`)
4. `Gotchas`

## Features

- [Offline unit tests](./offline-unittests.md) — `python -m unittest discover` over `tests/` (0 CUs).
- [Repo hygiene](./repo-hygiene.md) — tracked dataset scan and `scripts/scan_repo_hygiene.py`.
- [Colab bridge CLI](./colab-bridge-cli.md) — `src/colab_bridge.py` `preflight` and `cleanup-orphans`.
- [Warm session](./warm-session.md) — `scripts/colab_warm.py` and idle watchdog.
- [Test 0 Colab bridge](./test-00-colab-bridge.md) — live Green 0.1 / Red 0.2 / Red 0.3 runner.
- [Test 1 ServiceNow triage](./test-01-servicenow-triage.md) — dry-run and live 50-case triage.
- [Test 2 ServiceNow migration](./test-02-servicenow-migration.md) — ledger sync dry-run and live.
- [Test 3 ServiceNow connector](./test-03-servicenow-connector.md) — read/write connector.
- [Test 4 ServiceNow cutover](./test-04-servicenow-cutover.md) — cutover control tower.
- [Test 5 cold handoff](./test-05-cold-handoff.md) — two-agent handoff (offline verified; live queued).
- [Jaeger export](./jaeger-export.md) — OTLP JSON exporters for Tests 1–5.
- [Career showcase](./career-showcase.md) — zero-CDN site, GitHub Pages, and telemetry compile.
