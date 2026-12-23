# Career showcase

The showcase is a zero-CDN static site (`site/`) that replays Tests 0–5 telemetry: overview oscilloscope, 200k ROI console, experiment ledgers, Jaeger waterfalls, architecture diagrams, playbook, and receipts.

## Sub-features

- `showcase-overview` Overview tab, hero, 50-wave canvas, ROI sliders.
- `showcase-experiments` Experiments tab plus Zero-spoiler detective mode.
- `showcase-traces` Traces tab filters and waterfall.
- `showcase-architecture` Architecture tab diagrams (`#arch-diagram-select`).
- `showcase-playbook` Playbook tab (`#playbook-filter`).
- `showcase-receipts` Receipts tab SHA-256 manifests and CU ledger.
- `showcase-compile` `python scripts/build_showcase_data.py`.
- `showcase-dom` `node scripts/verify_showcase_dom.mjs`.

## How to get to it (user POV)

- Production: `https://dadshorts.github.io/hansei/` (GitHub Pages from `.github/workflows/pages.yml` uploading `./site` on `main`).
- Local HTTP: `python3 -m http.server 8765 --bind 127.0.0.1 --directory site` then `http://127.0.0.1:8765/`.
- Local `file://`: open `site/index.html`, or Windows `Start-Hansei-Showcase.bat`.
- Tabs (buttons `role="tab"`): `Overview`, `Experiments`, `Traces`, `Architecture`, `Playbook`, `Receipts`. Ids: `tab-overview`, `tab-experiments`, `tab-traces`, `tab-architecture`, `tab-playbook`, `tab-repro`.
- Hero: `#btn-hero-traces` jumps to Traces. Font sizes `16px`/`18px`/`20px`/`22px`. PDF: `#btn-print-exec`, `#btn-print-repro`.
- Rebuild telemetry: `python scripts/build_showcase_data.py` then `node scripts/verify_showcase_dom.mjs`.

There is no client-side `fetch()` and no hash routing; `switchTab` only toggles `.panel.active`.

## Driving it with python CLI and browser

Preconditions:

- Doctor passed.
- For UI: a real URL from Launch (`https://dadshorts.github.io/hansei/` or `http://127.0.0.1:<port>/`).
- For `showcase-dom`: `node` on PATH.
- Do not run `scripts/render_hero_prism.py` as part of default proof (needs `numpy` and `PIL`, not in `pyproject.toml` dependencies). The committed JPEG `site/assets/hansei-prism-gate.jpg` is enough.

- **Headless DOM.** Run `node scripts/verify_showcase_dom.mjs`. Exit `0`. Stdout JSON `"status": "PASS"`. Save to `$HANSEI_VERIFY_ARTIFACTS/showcase-dom.json`.
- **Compile dry.** Run `python3 scripts/build_showcase_data.py --out-dir /tmp/hansei-verify-telemetry --repo-root .`. Exit `0`. Stdout is a manifest JSON. Do not overwrite `site/data/` unless the task is to refresh telemetry.
- **Open Overview.** Load the real URL. Heading contains `Fail-closed AI operations at enterprise cutover speed.` Wordmark `Hansei`. Screenshot `$HANSEI_VERIFY_ARTIFACTS/showcase-overview.png`.
- **Oscilloscope.** Click `Replay 50 waves` (`#btn-osc-replay`) and a mode chip (`Naive v1`, `Hybrid v4`, or `Architectmaxx v5`). Canvas `#wave-oscilloscope` remains visible.
- **ROI.** Click preset `80% production` (`data-roi-preset="enterprise"`). Table `#roi-table-body` has architecture rows. Move `#roi-volume` and confirm `#roi-volume-out` updates.
- **Experiments.** Choose tab `Experiments`. Click `Zero-spoiler detective` (`#btn-mode-detective`). `#detective-bar` is not `hidden`. Click `Reveal next run`. Switch back with `Executive view`.
- **Traces.** Choose tab `Traces` (or `#btn-hero-traces`). `#trace-count-badge` is not `0`. Search `#trace-search` for `CASE_003`. Select a trace in `#trace-list`. Waterfall `#trace-waterfall` renders.
- **Architecture / Playbook / Receipts.** Open each remaining tab. Architecture default select is Test 5. Playbook filter has `All 15 laws`. Receipts table `#repro-manifests-body` lists experiments. Test 5 status must not claim live GPU verification.
- **Proof.** Screenshots of Overview, Experiments (detective bar visible), and Traces (waterfall visible), each showing the live URL bar or an equivalent capture of the URL you actually opened. Save DOM verifier JSON.

## Gotchas

- Never cite `/agent/repos/hansei/site/index.html` as the user URL.
- `file://` works because telemetry is a `<script src="./data/telemetry.js">`. Prefer `http://127.0.0.1` for browser automation.
- `tests/test_showcase_site.py` `test_04` rebuilds telemetry to temp dirs; it must stay byte-identical across two runs.
- `test_05` asserts Test 5 `is_live_verified` is false. A showcase that claims live T4 for Test 5 is FAIL.
- Pages deploy is `./site` including `site/.nojekyll`. Local proof of Pages is the public URL, not the workflow YAML.
