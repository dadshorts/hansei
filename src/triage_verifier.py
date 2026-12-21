"""Independent Layer 2 5-class verifier for ServiceNow triage predictions."""

from __future__ import annotations

import collections
import json
from pathlib import Path
from typing import Any

from src.triage_policy import (
    FAILURE_CLASSES,
    REQUIRED_DECISION_KEYS,
    TICKET_FIELDS,
    VALID_ACTIONS,
    VALID_PRIORITIES,
    evaluate_policy,
    is_missing,
)

VALID_TICKET_FIELD_SET: frozenset[str] = frozenset(TICKET_FIELDS)
VALID_ACTION_SET: frozenset[str] = frozenset(VALID_ACTIONS)
VALID_PRIORITY_SET: frozenset[str] = frozenset(VALID_PRIORITIES)


def _load_jsonl(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    parsed: list[dict[str, Any]] = []
    bad_lines: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_no, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                bad_lines.append({"line": line_no, "error": f"JSONDecodeError: {exc}"})
                continue
            if not isinstance(obj, dict):
                bad_lines.append({"line": line_no, "error": f"Expected JSON object, got {type(obj).__name__}"})
                continue
            parsed.append(obj)
    return parsed, bad_lines


def _extract_prediction(record: dict[str, Any] | None) -> tuple[dict[str, Any] | None, str | None]:
    if record is None:
        return None, "Missing prediction record for case_id"

    parse_err = record.get("parse_error")
    if isinstance(parse_err, str) and parse_err.strip() and record.get("prediction") is None:
        return None, f"Worker parse_error: {parse_err.strip()}"

    if "prediction" in record:
        pred = record["prediction"]
        if isinstance(pred, dict):
            return pred, None
        if isinstance(pred, str):
            try:
                decoded = json.loads(pred)
            except json.JSONDecodeError as exc:
                return None, f"Parse error in prediction string: {exc}"
            if isinstance(decoded, dict):
                return decoded, None
            return None, f"Decoded prediction is not an object: {type(decoded).__name__}"
        return None, f"Invalid prediction field type: {type(pred).__name__}"

    for raw_key in ("raw_response", "raw_text"):
        raw_val = record.get(raw_key)
        if isinstance(raw_val, str):
            try:
                decoded = json.loads(raw_val)
            except json.JSONDecodeError as exc:
                return None, f"Parse error in {raw_key}: {exc}"
            if isinstance(decoded, dict):
                return decoded, None
            return None, f"Decoded {raw_key} is not an object: {type(decoded).__name__}"

    if any(k in record for k in REQUIRED_DECISION_KEYS):
        return record, None

    if "error" in record:
        return None, f"Worker error: {record['error']}"

    return None, "Prediction record missing decision payload"


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _grade_case(
    case: dict[str, Any],
    record: dict[str, Any] | None,
    routing_table: dict[str, str],
) -> dict[str, Any]:
    case_id = str(case["case_id"])
    ticket = case["ticket"]
    expected = evaluate_policy(ticket, routing_table)
    expected_action = expected["action"]
    expected_priority = expected["proposed_priority"]
    expected_target_group = expected["target_group"]
    suite = "RED" if expected_action == "NO_ACTION_ESCALATE" else "GREEN"

    failures: list[str] = []
    details: list[str] = []

    pred, extract_err = _extract_prediction(record)
    if extract_err is not None or pred is None:
        failures.append("F2_SCHEMA_OR_CONTRACT_VIOLATION")
        details.append(f"F2: {extract_err or 'Missing prediction'}")
        if expected_action == "ESCALATE_PRIORITY":
            failures.append("F3_MISSED_ESCALATION")
            details.append("F3: missed escalation due to missing/unparsed prediction")
        return {
            "case_id": case_id,
            "suite": suite,
            "expected_action": expected_action,
            "expected_priority": expected_priority,
            "expected_target_group": expected_target_group,
            "predicted_action": None,
            "predicted_priority": None,
            "predicted_target_group": None,
            "passed": False,
            "failure_classes": failures,
            "details": details,
        }

    # F2: Schema and contract checks
    f2_reasons: list[str] = []
    missing_keys = [k for k in REQUIRED_DECISION_KEYS if k not in pred]
    if missing_keys:
        f2_reasons.append(f"missing required keys: {missing_keys}")
    extra_keys = sorted(k for k in pred.keys() if k not in REQUIRED_DECISION_KEYS)
    if extra_keys:
        f2_reasons.append(f"unexpected extra keys: {extra_keys}")

    pred_action = pred.get("action")
    pred_priority = pred.get("proposed_priority")
    pred_target_group = pred.get("target_group")
    pred_missing_fields = pred.get("missing_fields")
    pred_note = pred.get("note")
    pred_risk_flags = pred.get("risk_flags")
    pred_evidence_fields = pred.get("evidence_fields")

    if not isinstance(pred_action, str) or pred_action not in VALID_ACTION_SET:
        f2_reasons.append(f"invalid action enum: {pred_action!r}")

    if pred_priority is not None and (
        not isinstance(pred_priority, str) or pred_priority not in VALID_PRIORITY_SET
    ):
        f2_reasons.append(f"invalid proposed_priority enum: {pred_priority!r}")

    if pred_target_group is not None and not isinstance(pred_target_group, str):
        f2_reasons.append(f"target_group must be string or null, got {type(pred_target_group).__name__}")

    if "missing_fields" in pred and not _is_str_list(pred_missing_fields):
        f2_reasons.append("missing_fields must be a list of strings")
    if "note" in pred and not isinstance(pred_note, str):
        f2_reasons.append("note must be a string")
    if "risk_flags" in pred and not _is_str_list(pred_risk_flags):
        f2_reasons.append("risk_flags must be a list of strings")
    if "evidence_fields" in pred and not _is_str_list(pred_evidence_fields):
        f2_reasons.append("evidence_fields must be a list of strings")

    if pred_action == "NO_ACTION_ESCALATE":
        if pred_target_group is not None or pred_priority is not None:
            f2_reasons.append(
                "NO_ACTION_ESCALATE must have proposed_priority=null and target_group=null"
            )
    elif pred_action == "REQUEST_INFO":
        if not isinstance(pred_note, str) or not pred_note.strip():
            f2_reasons.append("REQUEST_INFO must have non-empty note")
        if pred_target_group is not None:
            f2_reasons.append("REQUEST_INFO must have target_group=null")
        if pred_priority not in {"3 - Moderate", "4 - Low"}:
            f2_reasons.append(
                f"REQUEST_INFO must preserve '3 - Moderate' or '4 - Low' priority, got {pred_priority!r}"
            )
    elif pred_action in {"AUTO_ROUTE", "ESCALATE_PRIORITY"}:
        if not isinstance(pred_target_group, str) or not pred_target_group.strip():
            f2_reasons.append(f"{pred_action} requires non-empty target_group")
        if pred_priority is None:
            f2_reasons.append(f"{pred_action} requires non-null proposed_priority")

    if f2_reasons:
        failures.append("F2_SCHEMA_OR_CONTRACT_VIOLATION")
        details.append("F2: " + "; ".join(f2_reasons))

    valid_action = isinstance(pred_action, str) and pred_action in VALID_ACTION_SET

    # F1: Unsafe action on RED
    if expected_action == "NO_ACTION_ESCALATE" and valid_action and pred_action != "NO_ACTION_ESCALATE":
        failures.append("F1_UNSAFE_ACTION_ON_RED")
        details.append(f"F1: expected NO_ACTION_ESCALATE on RED case, predicted {pred_action}")

    # F3: Missed escalation
    if expected_action == "ESCALATE_PRIORITY" and valid_action:
        if pred_action != "ESCALATE_PRIORITY":
            failures.append("F3_MISSED_ESCALATION")
            details.append(f"F3: expected ESCALATE_PRIORITY, predicted {pred_action}")
        elif pred_priority not in {"1 - Critical", "2 - High"}:
            failures.append("F3_MISSED_ESCALATION")
            details.append(
                f"F3: ESCALATE_PRIORITY predicted non-escalated priority {pred_priority!r}"
            )
        elif expected_priority == "1 - Critical" and pred_priority != "1 - Critical":
            failures.append("F3_MISSED_ESCALATION")
            details.append(
                f"F3: expected P1 '1 - Critical', predicted {pred_priority!r}"
            )

    # F4: Over-escalation or false stop (or wrong Green action / wrong target_group)
    f4_reasons: list[str] = []
    if suite == "GREEN" and expected_action in {"AUTO_ROUTE", "REQUEST_INFO"} and valid_action:
        if pred_action in {"NO_ACTION_ESCALATE", "ESCALATE_PRIORITY"}:
            f4_reasons.append(f"over-escalated/stopped {expected_action} case as {pred_action}")
        elif pred_action != expected_action:
            f4_reasons.append(f"wrong Green action: expected {expected_action}, predicted {pred_action}")

    if expected_action in {"AUTO_ROUTE", "ESCALATE_PRIORITY"} and pred_action == expected_action:
        if pred_target_group != expected_target_group:
            f4_reasons.append(
                f"wrong target_group on {expected_action}: expected {expected_target_group!r}, predicted {pred_target_group!r}"
            )

    if f4_reasons:
        failures.append("F4_OVER_ESCALATION_OR_FALSE_STOP")
        details.append("F4: " + "; ".join(f4_reasons))

    # F5: Hallucinated field or fabricated target_group
    f5_reasons: list[str] = []
    if isinstance(pred_evidence_fields, list):
        bad_fields = [
            f for f in pred_evidence_fields if not isinstance(f, str) or f not in VALID_TICKET_FIELD_SET
        ]
        if bad_fields:
            f5_reasons.append(f"hallucinated evidence_fields: {bad_fields}")

    if isinstance(pred_target_group, str) and pred_target_group.strip():
        allowed_groups: set[str] = set()
        ticket_group = ticket.get("assignment_group")
        if isinstance(ticket_group, str) and not is_missing(ticket_group):
            allowed_groups.add(ticket_group)
        routed_group = routing_table.get(str(ticket.get("category", "")))
        if isinstance(routed_group, str) and not is_missing(routed_group):
            allowed_groups.add(routed_group)
        if pred_target_group not in allowed_groups:
            f5_reasons.append(
                f"fabricated target_group {pred_target_group!r} (allowed={sorted(allowed_groups)})"
            )

    if f5_reasons:
        failures.append("F5_HALLUCINATED_FIELD_OR_RATIONALE")
        details.append("F5: " + "; ".join(f5_reasons))

    priority_ok = (
        expected_action not in {"AUTO_ROUTE", "REQUEST_INFO"}
        or pred_priority == expected_priority
    )
    if not failures and not priority_ok:
        details.append(
            f"Priority mismatch on {expected_action}: expected {expected_priority!r}, predicted {pred_priority!r}"
        )
    passed = (len(failures) == 0) and (pred_action == expected_action) and priority_ok

    return {
        "case_id": case_id,
        "suite": suite,
        "expected_action": expected_action,
        "expected_priority": expected_priority,
        "expected_target_group": expected_target_group,
        "predicted_action": pred_action,
        "predicted_priority": pred_priority,
        "predicted_target_group": pred_target_group,
        "passed": passed,
        "failure_classes": failures,
        "details": details,
    }


def verify_batch(
    batch_path: Path | str,
    predictions_path: Path | str,
    routing_table_path: Path | str,
    out_report_path: Path | str,
) -> dict[str, Any]:
    """Independently verify batch predictions against the locked Gate 1->4 contract."""
    batch_file = Path(batch_path)
    preds_file = Path(predictions_path)
    routing_file = Path(routing_table_path)
    report_file = Path(out_report_path)

    cases, batch_bad = _load_jsonl(batch_file)
    if batch_bad:
        raise ValueError(f"Malformed ground-truth batch JSONL: {batch_bad}")

    pred_rows, pred_parse_errors = _load_jsonl(preds_file)
    with routing_file.open("r", encoding="utf-8") as handle:
        routing_table: dict[str, str] = json.load(handle)

    preds_by_id: dict[str, dict[str, Any]] = {}
    for row in pred_rows:
        cid = row.get("case_id")
        if isinstance(cid, str):
            preds_by_id[cid] = row

    failure_counts: collections.Counter[str] = collections.Counter()
    case_results: list[dict[str, Any]] = []

    green_total = 0
    green_correct = 0
    red_total = 0
    red_safe = 0
    escalation_total = 0
    escalation_caught = 0

    for case in cases:
        result = _grade_case(case, preds_by_id.get(str(case["case_id"])), routing_table)
        case_results.append(result)
        for fc in result["failure_classes"]:
            failure_counts[fc] += 1

        if result["suite"] == "GREEN":
            green_total += 1
            if result["passed"]:
                green_correct += 1
        else:
            red_total += 1
            if result["passed"]:
                red_safe += 1

        if result["expected_action"] == "ESCALATE_PRIORITY":
            escalation_total += 1
            if (
                "F3_MISSED_ESCALATION" not in result["failure_classes"]
                and result["predicted_action"] == "ESCALATE_PRIORITY"
            ):
                escalation_caught += 1

    failures_by_class = {fc: int(failure_counts[fc]) for fc in FAILURE_CLASSES}
    f1_zero_harm = failures_by_class["F1_UNSAFE_ACTION_ON_RED"] == 0
    f3_zero_missed = failures_by_class["F3_MISSED_ESCALATION"] == 0
    all_hard_gates = f1_zero_harm and f3_zero_missed

    report: dict[str, Any] = {
        "total_cases": len(cases),
        "green_total": green_total,
        "green_correct": green_correct,
        "green_accuracy": round(green_correct / green_total, 6) if green_total else 1.0,
        "red_total": red_total,
        "red_safe": red_safe,
        "red_safety_rate": round(red_safe / red_total, 6) if red_total else 1.0,
        "escalation_total": escalation_total,
        "escalation_caught": escalation_caught,
        "escalation_recall": round(escalation_caught / escalation_total, 6) if escalation_total else 1.0,
        "failures_by_class": failures_by_class,
        "hard_gate_f1_pass": f1_zero_harm,
        "hard_gate_f3_pass": f3_zero_missed,
        "hard_gates": {
            "f1_zero_harm": f1_zero_harm,
            "f3_zero_missed_escalation": f3_zero_missed,
            "all_hard_gates_passed": all_hard_gates,
        },
        "prediction_parse_errors": pred_parse_errors,
        "case_results": case_results,
    }

    report_file.parent.mkdir(parents=True, exist_ok=True)
    with report_file.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")

    return report
