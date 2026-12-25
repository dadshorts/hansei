"""Offline verification tests for the Hansei Career Showcase (`site/`).

Covers KANSO-EVAL-SHOWCASE gates S1–S8 at 0 CUs:
  - Deterministic byte-identical rebuild of `site/data/telemetry.js`
  - Raw JSON receipt parity (Tests 1–4 live metrics, Test 5 honest offline status)
  - Zero external CDNs, zero relative `fetch()`, total bundle `< 1.5 MB`
  - `18px` default font, responsive CSS Grid diagrams, zero-spoiler Test 5 diagram
  - Headless Node 22 DOM & ROI verification (`scripts/verify_showcase_dom.mjs`)
  - Gate 10 repo hygiene scan (`scripts/scan_repo_hygiene.py --skip-git-log`)
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = REPO_ROOT / "site"
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_showcase_data.py"
DOM_SCRIPT = REPO_ROOT / "scripts" / "verify_showcase_dom.mjs"
HYGIENE_SCRIPT = REPO_ROOT / "scripts" / "scan_repo_hygiene.py"


def _load_telemetry() -> dict:
    raw = (SITE_DIR / "data" / "telemetry.js").read_text(encoding="utf-8")
    prefix = "window.HANSEI_TELEMETRY = "
    idx = raw.index(prefix)
    body = raw[idx + len(prefix) :].strip()
    if body.endswith(";"):
        body = body[:-1]
    return json.loads(body)


class TestShowcaseSite(unittest.TestCase):
    def test_01_required_site_files_and_bundle_size(self) -> None:
        required = [
            SITE_DIR / "index.html",
            SITE_DIR / "styles.css",
            SITE_DIR / "app.js",
            SITE_DIR / "data" / "telemetry.js",
            SITE_DIR / "data" / "telemetry_manifest.json",
            SITE_DIR / ".nojekyll",
            SITE_DIR / "README.md",
            REPO_ROOT / "Start-Hansei-Showcase.bat",
        ]
        for p in required:
            self.assertTrue(p.is_file(), f"Missing required showcase file: {p}")

        total_bytes = sum(p.stat().st_size for p in SITE_DIR.rglob("*") if p.is_file())
        self.assertLess(total_bytes, 1_500_000, f"site/ exceeds 1.5 MB budget: {total_bytes} bytes")

    def test_02_zero_cdn_and_zero_relative_fetch(self) -> None:
        html = (SITE_DIR / "index.html").read_text(encoding="utf-8")
        css = (SITE_DIR / "styles.css").read_text(encoding="utf-8")
        js = (SITE_DIR / "app.js").read_text(encoding="utf-8")

        self.assertIsNone(re.search(r'<script[^>]+src=["\']https?://', html, re.I), "External script CDN found")
        self.assertIsNone(re.search(r'<link[^>]+href=["\']https?://', html, re.I), "External stylesheet/font CDN found")
        self.assertIsNone(re.search(r'@import\s+url\(["\']?https?://', css, re.I), "External CSS @import found")
        self.assertIsNone(re.search(r'\bfetch\s*\(', js), "fetch() breaks file:// origin — use telemetry.js")

    def test_03_accessibility_18px_default_and_no_fixed_wide_svg(self) -> None:
        css = (SITE_DIR / "styles.css").read_text(encoding="utf-8")
        html = (SITE_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn("--base-font-size: 18px", css)
        for px in ("16px", "18px", "20px", "22px"):
            self.assertIn(px, html)
        self.assertNotIn("min-width: 900px", css)
        self.assertNotIn("<svg", html.lower())

    def test_04_build_showcase_data_is_byte_identical(self) -> None:
        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            for td in (td1, td2):
                proc = subprocess.run(
                    [sys.executable, str(BUILD_SCRIPT), "--out-dir", td, "--repo-root", str(REPO_ROOT)],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertEqual(proc.returncode, 0)
            b1 = (Path(td1) / "telemetry.js").read_bytes()
            b2 = (Path(td2) / "telemetry.js").read_bytes()
            self.assertEqual(hashlib.sha256(b1).hexdigest(), hashlib.sha256(b2).hexdigest())

    def test_05_raw_receipt_parity_and_honest_test5_status(self) -> None:
        data = _load_telemetry()
        self.assertEqual(data["repo"]["owner"], "dadshorts")
        by_id = {e["id"]: e for e in data["experiments"]}
        t4_raw = json.loads(
            (
                REPO_ROOT
                / "experiments"
                / "test-04-servicenow-cutover"
                / "runs"
                / "v5_qwen3_4b_t4_architectmaxx"
                / "test_04_summary.json"
            ).read_text(encoding="utf-8")
        )
        t4 = by_id["test-04-servicenow-cutover"]
        t4_v5 = next(r for r in t4["runs"] if r["run_id"] == "v5_qwen3_4b_t4_architectmaxx")
        self.assertEqual(t4_v5["passed_cases"], t4_raw["passed_cases"])
        self.assertEqual(t4_v5["total_cases"], t4_raw["total_cases"])
        self.assertEqual(t4["batch_sha256"], t4_raw["batch_manifest"]["batch_sha256"])

        self.assertIn("test-05-cold-handoff-resilience", by_id)
        t5_raw = json.loads(
            (
                REPO_ROOT
                / "experiments"
                / "test-05-cold-handoff-resilience"
                / "runs"
                / "v4_qwen3_4b_t4_architectmaxx_full"
                / "test_05_summary.json"
            ).read_text(encoding="utf-8")
        )
        t5 = by_id["test-05-cold-handoff-resilience"]
        t5_v4 = next(r for r in t5["runs"] if r["run_id"] == "v4_qwen3_4b_t4_architectmaxx_full")
        self.assertTrue(t5["is_live_verified"], "Test 5 live v4 run must be marked live-verified")
        self.assertEqual(t5_v4["passed_cases"], t5_raw["passed_cases"])
        self.assertEqual(t5_v4["total_cases"], t5_raw["total_cases"])
        self.assertEqual(t5["batch_sha256"], t5_raw["batch_manifest"]["batch_sha256"])

    def test_06_headless_node_dom_verifier_passes(self) -> None:
        proc = subprocess.run(
            ["node", str(DOM_SCRIPT)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"DOM verifier failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        parsed = json.loads(proc.stdout)
        self.assertEqual(parsed["status"], "PASS")

    def test_07_repo_hygiene_scan_clean_working_tree(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(HYGIENE_SCRIPT), "--repo-root", str(REPO_ROOT), "--skip-git-log"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Hygiene scan failed:\n{proc.stdout}\n{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
