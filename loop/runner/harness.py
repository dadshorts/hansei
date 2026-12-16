"""Run the workflow in batches and write a per-run result set.

This module does not import the outside checker and does not open its files.
Intent is published to intent.md before the first case is decided.
"""

from __future__ import annotations

from pathlib import Path

from data.generator import BATCH_CASES, FIXED_SEED, write_dataset
from loop.checklist.carry import carry_forward, dump_checklist, load_checklist
from loop.failure_log.logger import FailureLogger, read_failure_log, write_json, write_jsonl
from loop.retrospective.agent import write_retrospective
from loop.runner.decision import STUB_NAME, STUB_NOTICE, StubDecisionNode
from loop.runner.guard import install as install_boundary
from loop.runner.preflight import apply_preflight
from loop.runner.rules import batch_contexts, evaluate
from loop.workflow.load import load_policy, publish_intent

TEMPLATE = Path("loop/checklist/template.yaml")
WORKFLOW = Path("loop/workflow/expense_approval.yaml")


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
    # Loading the log re-validates every saved record before the retrospective.
    read_failure_log(out_dir / "failures.jsonl")
    retrospective = write_retrospective(
        run_id, out_dir / "failures.jsonl", out_dir / "retrospective.json"
    )
    nxt, added = carry_forward(checklist, retrospective)
    dump_checklist(nxt, out_dir / "checklist_out.yaml")
    failures = read_failure_log(out_dir / "failures.jsonl")
    manifest = {
        "batch_count": batch_count,
        "batch_size": batch_size,
        "case_count": len(cases),
        "checklist_items_in": checklist.item_ids(),
        "checklist_items_out": nxt.item_ids(),
        "decision_node": node.name,
        "decision_node_kind": node.kind,
        "failure_count": len(failures),
        "network": "none",
        "outbound_calls": [],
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
    intent_path: Path = Path("intent.md"),
    seed: int = FIXED_SEED,
    batch_size: int = BATCH_CASES,
    node=None,
) -> dict:
    """Publish intent, then one batch from the fixed seed. Default size is 50."""
    install_boundary()
    publish_intent(workflow_path, intent_path)
    cases = write_dataset(data_dir, workflow_path, seed=seed, count=BATCH_CASES)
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
    summary["intent_file"] = str(intent_path)
    return summary


def run_loop(
    *,
    runs: int = 3,
    out_dir: Path = Path("runs/loop"),
    data_dir: Path = Path("data/generated"),
    workflow_path: Path = WORKFLOW,
    template_path: Path = TEMPLATE,
    intent_path: Path = Path("intent.md"),
    seed: int = FIXED_SEED,
    batch_size: int = BATCH_CASES,
    run3_max_failure_ratio: float = 0.05,
    node=None,
) -> dict:
    """Publish intent, then runs 1..N on the same seeded cases."""
    install_boundary()
    if runs < 1:
        raise ValueError("runs must be at least 1")
    publish_intent(workflow_path, intent_path)
    cases = write_dataset(data_dir, workflow_path, seed=seed, count=BATCH_CASES)
    policy = load_policy(workflow_path)
    checklist = load_checklist(template_path)
    out_dir = Path(out_dir)
    run_summaries = []
    carry = []
    active = node or StubDecisionNode()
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
            node=active,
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
        carry.append(
            {
                "added": summary["added_checklist_ids"],
                "from": run_id,
                "to": f"run_{index + 1:02d}",
            }
        )
        checklist = load_checklist(out_dir / run_id / "checklist_out.yaml")
    counts = [item["failure_count"] for item in run_summaries]
    case_count = len(cases)
    run3_ratio = (counts[-1] / case_count) if case_count else 0.0
    payload = {
        "batch_size": batch_size,
        "carry_forward": carry,
        "case_count": case_count,
        "decision_node": active.name,
        "failure_counts": counts,
        "intent_file": str(intent_path),
        "network": "none",
        "outbound_calls": [],
        "outside_checker_called": False,
        "run3_below_run1": counts[-1] < counts[0],
        "run3_failure_ratio": run3_ratio,
        "run3_max_failure_ratio": run3_max_failure_ratio,
        "run3_within_cap": run3_ratio <= run3_max_failure_ratio,
        "runs": run_summaries,
        "seed": seed,
        "stub_notice": STUB_NOTICE if active.kind == "stub" else None,
    }
    write_json(out_dir / "summary.json", payload)
    return payload
