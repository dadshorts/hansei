"""Stdlib-only parallel unittest runner across test modules (Hansei Track A2).

Runs each `tests/test_*.py` module in a separate worker process via
`ProcessPoolExecutor` (preserving full process isolation and exact unittest
semantics — zero tests skipped, zero assertions modified).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import io
import os
from pathlib import Path
import sys
import time
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _run_module(module_name: str) -> dict[str, object]:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    t0 = time.monotonic()
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromName(module_name)
    buf = io.StringIO()
    runner = unittest.TextTestRunner(stream=buf, verbosity=1)
    result = runner.run(suite)
    elapsed = round(time.monotonic() - t0, 3)
    return {
        "module": module_name,
        "tests_run": result.testsRun,
        "errors": len(result.errors),
        "failures": len(result.failures),
        "skipped": len(result.skipped),
        "ok": result.wasSuccessful(),
        "elapsed_sec": elapsed,
        "output": buf.getvalue(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Hansei unittest modules in parallel.")
    parser.add_argument("--tests-dir", default=str(REPO_ROOT / "tests"))
    parser.add_argument("--pattern", default="test_*.py")
    parser.add_argument("--workers", type=int, default=0, help="0 = min(cpu_count, module_count)")
    parser.add_argument("--verbose-timings", action="store_true")
    args = parser.parse_args(argv)

    tests_dir = Path(args.tests_dir)
    modules = sorted(
        f"tests.{p.stem}"
        for p in tests_dir.glob(args.pattern)
        if p.is_file() and p.stem != "__init__"
    )
    if not modules:
        print(f"No test modules matched {args.pattern!r} in {tests_dir}", file=sys.stderr)
        return 1

    cpu = os.cpu_count() or 4
    max_workers = args.workers if args.workers > 0 else min(cpu, len(modules))

    t0 = time.monotonic()
    results: list[dict[str, object]] = []
    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_run_module, mod): mod for mod in modules}
        for fut in as_completed(futs):
            results.append(fut.result())

    wall_sec = round(time.monotonic() - t0, 3)
    results.sort(key=lambda r: float(r["elapsed_sec"]), reverse=True)

    total_run = sum(int(r["tests_run"]) for r in results)
    total_err = sum(int(r["errors"]) for r in results)
    total_fail = sum(int(r["failures"]) for r in results)
    total_skip = sum(int(r["skipped"]) for r in results)
    all_ok = all(bool(r["ok"]) for r in results)

    if args.verbose_timings:
        for r in results:
            status = "OK" if r["ok"] else "FAIL"
            print(f"  {r['elapsed_sec']:6.2f}s  [{status:4}] {r['module']} ({r['tests_run']} tests)")

    for r in results:
        if not r["ok"]:
            print(f"\n=== FAILURE IN {r['module']} ===", file=sys.stderr)
            print(str(r["output"]), file=sys.stderr)

    print(f"Ran {total_run} tests in {wall_sec:.3f}s (workers={max_workers})")
    if all_ok:
        print("OK")
        return 0
    print(f"FAILED (failures={total_fail}, errors={total_err}, skipped={total_skip})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
