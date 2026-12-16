"""Command line for the dry run and the three-run loop.

The default decision node is the deterministic stub. These commands do not
call the outside checker and do not use the network.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from data.generator import BATCH_CASES, FIXED_SEED
from runner.decision import STUB_NOTICE
from runner.harness import TEMPLATE, WORKFLOW, run_dry, run_loop


def _print_stub_banner(summary: dict) -> None:
    notice = summary.get("stub_notice")
    if notice:
        print(notice)


def _print_dry(summary: dict) -> None:
    _print_stub_banner(summary)
    print(
        f"dry run: {summary['case_count']} cases, "
        f"seed {summary['seed']}, batch size {summary['batch_size']}, "
        f"failures {summary['failure_count']}"
    )
    print(f"decision node: {summary['manifest']['decision_node']}")
    print(f"failure log: {summary['out_dir']}/failures.jsonl")
    print(f"decision trace: {summary['out_dir']}/decision_trace.jsonl")
    added = ", ".join(summary["added_checklist_ids"]) or "(none)"
    print(f"checklist items a next run would add: {added}")


def _print_loop(summary: dict) -> None:
    _print_stub_banner(summary)
    print(
        f"seed {summary['seed']}, batch size {summary['batch_size']}, "
        f"cases {summary['case_count']}, decision node: {summary['decision_node']}"
    )
    print(f"{'run':<8} {'failures':>10} {'checklist out':>16}")
    for run in summary["runs"]:
        print(
            f"{run['run_id']:<8} {run['failure_count']:>10} "
            f"{len(run['checklist_out_ids']):>16}"
        )
    print("Checklist carry-forward:")
    if not summary["carry_forward"]:
        print("  (single run; nothing to carry)")
    for step in summary["carry_forward"]:
        added = ", ".join(step["added"]) or "(none, previous items kept)"
        print(f"  {step['from']} -> {step['to']}: added {added}")
    print("The outside checker is a separate command and was not called.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m runner.cli",
        description=(
            "Run the expense-approval scaffold with the deterministic stub. "
            + STUB_NOTICE
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    dry = sub.add_parser(
        "dry-run",
        help="Run exactly 50 seeded cases in one batch and write a failure log and decision trace.",
    )
    dry.add_argument("--seed", type=int, default=FIXED_SEED)
    dry.add_argument("--batch-size", type=int, default=BATCH_CASES)
    dry.add_argument("--out", type=Path, default=Path("runs/dry_run"))
    dry.add_argument("--data-dir", type=Path, default=Path("data/generated"))
    dry.add_argument("--workflow", type=Path, default=WORKFLOW)
    dry.add_argument("--template", type=Path, default=TEMPLATE)

    loop = sub.add_parser(
        "loop",
        help="Run the same 50 cases for runs 1 to 3 and carry the checklist forward.",
    )
    loop.add_argument("--runs", type=int, default=3)
    loop.add_argument("--seed", type=int, default=FIXED_SEED)
    loop.add_argument("--batch-size", type=int, default=BATCH_CASES)
    loop.add_argument("--out", type=Path, default=Path("runs/loop"))
    loop.add_argument("--data-dir", type=Path, default=Path("data/generated"))
    loop.add_argument("--workflow", type=Path, default=WORKFLOW)
    loop.add_argument("--template", type=Path, default=TEMPLATE)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "dry-run":
        summary = run_dry(
            out_dir=args.out,
            data_dir=args.data_dir,
            workflow_path=args.workflow,
            template_path=args.template,
            seed=args.seed,
            batch_size=args.batch_size,
        )
        _print_dry(summary)
        return 0
    if args.command == "loop":
        summary = run_loop(
            runs=args.runs,
            out_dir=args.out,
            data_dir=args.data_dir,
            workflow_path=args.workflow,
            template_path=args.template,
            seed=args.seed,
            batch_size=args.batch_size,
        )
        _print_loop(summary)
        return 0
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
