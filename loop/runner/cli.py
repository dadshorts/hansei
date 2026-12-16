"""Command line for the dry run, the three-run loop, and log validation.

The default decision node is the deterministic stub. These commands do not
call the outside checker and do not use the network.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from loop.config import load_config
from loop.failure_log.logger import validate_failure_log
from loop.runner.decision import STUB_NOTICE
from loop.runner.guard import install as install_boundary
from loop.runner.harness import run_dry, run_loop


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
    print(f"intent file: {summary['intent_file']}")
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
    print(f"intent file written before run 1: {summary['intent_file']}")
    print(f"{'run':<8} {'failures':>10} {'checklist out':>16}")
    for run in summary["runs"]:
        print(
            f"{run['run_id']:<8} {run['failure_count']:>10} "
            f"{len(run['checklist_out_ids']):>16}"
        )
    print("Checklist carry-forward:")
    for step in summary["carry_forward"]:
        added = ", ".join(step["added"]) or "(none, previous items kept)"
        print(f"  {step['from']} -> {step['to']}: added {added}")
    cap = summary["run3_max_failure_ratio"]
    ratio = summary["run3_failure_ratio"]
    print(
        f"run 3 failures {summary['failure_counts'][-1]} "
        f"({ratio:.1%}) versus cap {cap:.0%}; "
        f"below run 1: {summary['run3_below_run1']}"
    )
    print("Run 2 may be flat or worse. The outside checker is a separate command and was not called.")


def build_parser(config: dict | None = None) -> argparse.ArgumentParser:
    settings = config if config is not None else load_config()
    parser = argparse.ArgumentParser(
        prog="python -m loop.runner.cli",
        description=(
            "Run the expense-approval scaffold with the deterministic stub. " + STUB_NOTICE
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    dry = sub.add_parser(
        "dry-run",
        help="Publish intent.md, then run one batch of 50 seeded cases.",
    )
    dry.add_argument("--seed", type=int, default=settings["seed"])
    dry.add_argument("--batch-size", type=int, default=settings["batch_size"])
    dry.add_argument("--out", type=Path, default=Path("runs/dry_run"))
    dry.add_argument("--data-dir", type=Path, default=Path("data/generated"))
    dry.add_argument("--workflow", type=Path, default=Path(settings["workflow_file"]))
    dry.add_argument("--template", type=Path, default=Path(settings["checklist_template"]))
    dry.add_argument("--intent", type=Path, default=Path(settings["intent_file"]))

    loop = sub.add_parser(
        "loop",
        help="Publish intent.md, then run the same 50 cases for runs 1 to 3.",
    )
    loop.add_argument("--runs", type=int, default=settings["runs"])
    loop.add_argument("--seed", type=int, default=settings["seed"])
    loop.add_argument("--batch-size", type=int, default=settings["batch_size"])
    loop.add_argument("--out", type=Path, default=Path("runs/loop"))
    loop.add_argument("--data-dir", type=Path, default=Path("data/generated"))
    loop.add_argument("--workflow", type=Path, default=Path(settings["workflow_file"]))
    loop.add_argument("--template", type=Path, default=Path(settings["checklist_template"]))
    loop.add_argument("--intent", type=Path, default=Path(settings["intent_file"]))
    loop.add_argument(
        "--run3-max-failure-ratio",
        type=float,
        default=settings["run3_max_failure_ratio"],
    )

    check = sub.add_parser(
        "validate-log",
        help="Re-validate a saved failure log for a specific cause and exactly one class.",
    )
    check.add_argument("path", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    install_boundary()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "dry-run":
        summary = run_dry(
            out_dir=args.out,
            data_dir=args.data_dir,
            workflow_path=args.workflow,
            template_path=args.template,
            intent_path=args.intent,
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
            intent_path=args.intent,
            seed=args.seed,
            batch_size=args.batch_size,
            run3_max_failure_ratio=args.run3_max_failure_ratio,
        )
        _print_loop(summary)
        return 0
    if args.command == "validate-log":
        try:
            rows = validate_failure_log(args.path)
        except ValueError as exc:
            print(f"invalid failure log: {exc}")
            return 1
        print(f"valid failure log: {len(rows)} records in {args.path}")
        return 0
    parser.error(f"unknown command {args.command}")
    return 2


install_boundary()


if __name__ == "__main__":
    raise SystemExit(main())
