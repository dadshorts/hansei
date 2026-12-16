"""Run the workflow in batches and write a per-run result set.

This module does not import or call the outside checker. Scoring against
intent is a separate command.
"""

from __future__ import annotations

from pathlib import Path

from checklist.carry import carry_forward, dump_checklist, load_checklist
from data.generator import BATCH_CASES, FIXED_SEED, write_dataset
from failure_log.logger import FailureLogger, read_jsonl, write_json, write_jsonl
from retrospective.agent import write_retrospective
from runner.decision import STUB_NAME, STUB_NOTICE, StubDecisionNode
from runner.preflight import apply_preflight
from runner.rules import batch_contexts, evaluate
from workflow.load import load_policy

TEMPLATE = Path("checklist/template.yaml")
WORKFLOW = Path("workflow/expense_approval.yaml")


def _chunks(cases: list[dict], batch_size: int):
    if batch_size < 1:
        raise ValueError("batch size must be at least 1")
    for start in range(0, len(cases), batch_size):
        batch = cases[start : start + batch_size]
        yield start // batch_size, batch


def _case_id(case: dict, number: int) -> str:
    expense_id = case.get("expense_id")
    if isinstance(expense_id, str) and expense_id:
        return expense_id
    return f"row-{number:04d}"


def run_once(
    *,
    run_id: str,
    cases: list[dict],
    policy: dict,
    checklist,
    out_dir: Path,
    batch_size: int,
    seed: int,
    node=None,
    workflow_name: str = "expense_approval",
) -> dict:
    """Decide every case, log mechanical failures, and carry the checklist forward."""
    node = node or StubDecisionNode()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dump_checklist(checklist, out_dir / "checklist_in.yaml")
    write_jsonl(out_dir / "cases.jsonl", cases)

    logger = FailureLogger(out_dir / "failures.jsonl")
    results = []
    traces = []
    controls = checklist.control_ids()
    number = 0
    batch_count = 0
    for batch_index, batch in _chunks(cases, batch_size):
        batch_count += 1
        prepared = [apply_preflight(case, controls, policy) for case in batch]
        contexts = batch_contexts(prepared)
        for original, case, context in zip(batch, prepared, contexts):
            number += 1
            case_id = _case_id(original, number)
            decision = node.decide(case, checklist, context, policy)
            outcome = evaluate(case, policy, context, decision)
            changed = sorted(
                key
                for key in set(original) | set(case)
                if original.get(key) != case.get(key)
            )
            trace = {
                "batch_index": batch_index,
                "batch_size": len(batch),
                "case_id": case_id,
                "cause": outcome.cause,
                "cause_code": outcome.cause_code,
                "decision_node": node.name,
                "decision_node_kind": node.kind,
                "disposition": decision.disposition,
                "expected_disposition": outcome.expected_disposition,
                "handoff": decision.handoff,
                "mechanical_pass": outcome.mechanical_pass,
                "steps": [{"preflight_changed_fields": changed}, *decision.steps],
                "stub_notice": STUB_NOTICE if node.kind == "stub" else None,
            }
            traces.append(trace)
            results.append(
                {
                    "batch_index": batch_index,
                    "batch_size": len(batch),
                    "case_id": case_id,
                    "cause": outcome.cause,
                    "cause_code": outcome.cause_code,
                    "decision_node": node.name,
                    "decision_node_kind": node.kind,
                    "disposition": decision.disposition,
                    "expected_disposition": outcome.expected_disposition,
                    "handoff": decision.handoff,
                    "mechanical_pass": outcome.mechanical_pass,
                    "stub_notice": STUB_NOTICE if node.kind == "stub" else None,
                }
            )
            if not outcome.mechanical_pass:
                logger.log(
                    run_id=run_id,
                    case_id=case_id,
                    cause_code=outcome.cause_code,
                    cause=outcome.cause,
                    decision=decision.disposition,
                    expected_disposition=outcome.expected_disposition,
                    decision_node=node.name,
                    batch_index=batch_index,
                    batch_size=len(batch),
                )

    write_jsonl(out_dir / "results.jsonl", results)
    write_jsonl(out_dir / "decision_trace.jsonl", traces)
    retrospective = write_retrospective(
        run_id, out_dir / "failures.jsonl", out_dir / "retrospective.json"
    )
    nxt, added = carry_forward(checklist, retrospective)
    dump_checklist(nxt, out_dir / "checklist_out.yaml")
    failures = read_jsonl(out_dir / "failures.jsonl")
    manifest = {
        "batch_count": batch_count,
        "batch_size": batch_size,
        "case_count": len(cases),
        "checklist_items_in": checklist.item_ids(),
        "checklist_items_out": nxt.item_ids(),
        "decision_node": node.name,
        "decision_node_kind": node.kind,
        "failure_count": len(failures),
        "outside_checker_called": False,
        "run_id": run_id,
        "seed": seed,
        "stub_notice": STUB_NOTICE if node.kind == "stub" else None,
        "workflow": workflow_name,
    }
    write_json(out_dir / "manifest.json", manifest)
    return {
        "added_checklist_ids": added,
        "checklist_in_ids": checklist.item_ids(),
        "checklist_out_ids": nxt.item_ids(),
        "classes": retrospective["classes_used"],
        "failure_count": len(failures),
        "manifest": manifest,
        "out_dir": str(out_dir),
        "retrospective": retrospective,
        "run_id": run_id,
    }


def run_dry(
    *,
    out_dir: Path = Path("runs/dry_run"),
    data_dir: Path = Path("data/generated"),
    workflow_path: Path = WORKFLOW,
    template_path: Path = TEMPLATE,
    seed: int = FIXED_SEED,
    batch_size: int = BATCH_CASES,
    node=None,
) -> dict:
    """One batch from the fixed seed. Default size is exactly 50."""
    cases = write_dataset(data_dir, workflow_path, seed=seed, count=BATCH_CASES)[0]
    policy = load_policy(workflow_path)
    checklist = load_checklist(template_path)
    summary = run_once(
        run_id="dry_run",
        cases=cases,
        policy=policy,
        checklist=checklist,
        out_dir=out_dir,
        batch_size=batch_size,
        seed=seed,
        node=node,
        workflow_name=policy["name"],
    )
    summary["case_count"] = len(cases)
    summary["seed"] = seed
    summary["batch_size"] = batch_size
    summary["stub_notice"] = summary["manifest"]["stub_notice"]
    summary["decision_node"] = summary["manifest"]["decision_node"]
    return summary


def run_loop(
    *,
    runs: int = 3,
    out_dir: Path = Path("runs/loop"),
    data_dir: Path = Path("data/generated"),
    workflow_path: Path = WORKFLOW,
    template_path: Path = TEMPLATE,
    seed: int = FIXED_SEED,
    batch_size: int = BATCH_CASES,
    node=None,
) -> dict:
    """Runs 1..N on the same seeded cases, carrying the checklist forward."""
    if runs < 1:
        raise ValueError("runs must be at least 1")
    cases = write_dataset(data_dir, workflow_path, seed=seed, count=BATCH_CASES)[0]
    policy = load_policy(workflow_path)
    checklist = load_checklist(template_path)
    out_dir = Path(out_dir)
    run_summaries = []
    carry = []
    for index in range(1, runs + 1):
        run_id = f"run_{index:02d}"
        summary = run_once(
            run_id=run_id,
            cases=cases,
            policy=policy,
            checklist=checklist,
            out_dir=out_dir / run_id,
            batch_size=batch_size,
            seed=seed,
            node=node,
            workflow_name=policy["name"],
        )
        run_summaries.append(
            {
                "added_checklist_ids": summary["added_checklist_ids"],
                "checklist_in_ids": summary["checklist_in_ids"],
                "checklist_out_ids": summary["checklist_out_ids"],
                "classes": summary["classes"],
                "failure_count": summary["failure_count"],
                "run_id": run_id,
            }
        )
        # Items added here are the checklist the following run will load.
        carry.append(
            {
                "added": summary["added_checklist_ids"],
                "from": run_id,
                "to": f"run_{index + 1:02d}",
            }
        )
        checklist = load_checklist(out_dir / run_id / "checklist_out.yaml")
    counts = [item["failure_count"] for item in run_summaries]
    decreased = all(earlier > later for earlier, later in zip(counts, counts[1:]))
    payload = {
        "batch_size": batch_size,
        "carry_forward": carry,
        "case_count": len(cases),
        "decision_node": (node or StubDecisionNode()).name,
        "decreased": decreased,
        "failure_counts": counts,
        "outside_checker_called": False,
        "runs": run_summaries,
        "seed": seed,
        "stub_notice": STUB_NOTICE if (node or StubDecisionNode()).kind == "stub" else None,
    }
    if payload["decision_node"] == STUB_NAME:
        payload["stub_notice"] = STUB_NOTICE
    write_json(out_dir / "summary.json", payload)
    return payload
