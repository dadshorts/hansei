# Hansei Interactive Career Showcase (`site/`)

Zero-CDN, self-contained static web showcase for **`dadshorts/hansei`** (Apache 2.0).

## Quick Launch (Local `file://` — Zero Server Needed)

- **Windows:** Double-click `Start-Hansei-Showcase.bat` at the repository root.
- **Any OS:** Open `site/index.html` directly in Chrome, Edge, Firefox, or Safari. Because telemetry loads via `<script src="./data/telemetry.js"></script>` (zero `fetch()` calls, zero external CDNs), every tab, Jaeger trace waterfall, and ROI control works identically over `file://`, `http://localhost`, and GitHub Pages.

## Refresh Telemetry From Raw Receipts

After adding new experiment runs (such as live Test 5 `Tesla T4` runs), rebuild `site/data/telemetry.js` deterministically in one command:

```powershell
python scripts/build_showcase_data.py
node scripts/verify_showcase_dom.mjs
python scripts/scan_repo_hygiene.py
```

## Deploy to GitHub Pages (Optional)

1. Push the branch and merge into `main`.
2. In GitHub repository **Settings → Pages**, deploy via GitHub Actions uploading `./site` (includes `site/.nojekyll` so static assets serve cleanly without Jekyll processing).
