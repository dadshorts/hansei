# Jaeger export

Operators turn a completed run directory into `out/jaeger_trace.json` and optionally POST OTLP/HTTP to a local Jaeger collector.

## Sub-features

- `jaeger-t01` `python src/jaeger_exporter.py <run_dir> […]` (`service.name` default `hansei-test-01`).
- `jaeger-t02` `python src/migration_jaeger_exporter.py <run_dir> […]` (`hansei-test-02`).
- `jaeger-t03` `python src/connector_jaeger_exporter.py --run-dir DIR` (`hansei-test-03`).
- `jaeger-t04` `python src/cutover_jaeger_exporter.py --run-dir DIR` (`hansei-test-04`).
- `jaeger-t05` `python src/handoff_jaeger_exporter.py --run-dir DIR` (`hansei-test-05`).
- `jaeger-no-push` `--no-push` writes JSON without HTTP.
- `jaeger-ui` only after a successful push: `http://localhost:16686/trace/<trace_id>`.

## How to get to it (user POV)

Default OTLP endpoint for all exporters: `http://localhost:4318/v1/traces`.

```text
python src/jaeger_exporter.py <run_dir> [run_dir ...] [--service hansei-test-01] [--endpoint URL] [--no-push]
python src/migration_jaeger_exporter.py <run_dir> [run_dir ...] [--endpoint URL] [--no-push]
python src/connector_jaeger_exporter.py --run-dir DIR [--endpoint URL] [--service-name hansei-test-03] [--no-push]
python src/cutover_jaeger_exporter.py --run-dir DIR [--run-id ID] [--endpoint URL] [--service-name hansei-test-04] [--no-push]
python src/handoff_jaeger_exporter.py --run-dir DIR [--run-id ID] [--endpoint URL] [--service-name hansei-test-05] [--no-push]
```

Tests 3–5 runners also export during the run (`--push-jaeger` to POST; file write always). Tests 1–2 do not auto-export from `run_test_0N.py`.

## Driving it with python CLI

Preconditions:

- A completed run dir with `out/predictions.jsonl` and `out/verifier_report.json` (Test 4/5 CLIs read those plus `test_0N_summary.json`).
- For push: Jaeger OTLP listening on the endpoint. Otherwise use `--no-push`.

- **No-push Test 1.** From a Test 1 run dir: `python3 src/jaeger_exporter.py experiments/test-01-servicenow-triage/runs/<id> --no-push`. Exit `0`. Stdout JSON includes `jaeger_json_path`. File `out/jaeger_trace.json` exists. Default push **does** `urlopen` and will raise if Jaeger is down — always pass `--no-push` unless doctor confirmed the collector.
- **No-push Test 2.** `python3 src/migration_jaeger_exporter.py <run_dir> --no-push`. JSON includes `jaeger_ui_url` of the form `http://localhost:16686/trace/<trace_id>` even when `pushed` is false. Do not open that URL unless `pushed` is true.
- **No-push Test 3/4/5.** Use `--run-dir` and `--no-push`. Test 3/5 return `trace_path`, `pushed`, `push_error` (no `jaeger_ui_url` field in source).
- **Push (optional).** Omit `--no-push` / pass `--push-jaeger` on Test 3–5 runners. Then open the real UI URL `http://localhost:16686/trace/<trace_id>` and screenshot the waterfall. If port 16686 is closed, **BLOCKED** for the UI sub-feature; file export can still PASS.
- **Proof.** Save exporter stdout JSON and a copy of `out/jaeger_trace.json`. Quote `trace_id`, `span_count`, `pushed`.

## Gotchas

- `src/jaeger_exporter.py` `export_run(push=True)` calls `push_otlp_trace` without catching `URLError`. Test 2's exporter catches `URLError` and sets `pushed: false`. Tests 3–5 catch Exception into `push_error`.
- Never cite `http://localhost:16686/…` as visited evidence if you only wrote JSON.
- Exporters call `redact_for_artifact` so personal emails and `/home/<user>` paths must not appear in the written trace.
