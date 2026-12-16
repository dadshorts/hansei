"""Mechanical checks shared by the oracle and the stub decision node.

The oracle calls inspect() with controls=None, which applies every rule.
The stub passes the checklist's control ids, so a rule fires only after the
retrospective has carried that control onto the checklist.

Semantic purpose signals are not inspected here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Issue:
    cause_code: str
    cause: str
    disposition: str
    next_owner: str


@dataclass(frozen=True)
class Evaluation:
    mechanical_pass: bool
    expected_disposition: str
    cause_code: str | None
    cause: str | None


def _enabled(controls: set[str] | None, control: str) -> bool:
    return controls is None or control in controls


def _amount(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _wrong_type(case: dict, policy: dict) -> tuple[str, str] | None:
    amount = case.get("amount")
    if amount not in (None, "") and (
        isinstance(amount, bool) or not isinstance(amount, (int, float))
    ):
        return "amount", f"expected number, got {type(amount).__name__}"
    incurred = case.get("incurred_on")
    if incurred not in (None, "") and not isinstance(incurred, str):
        return "incurred_on", f"expected date string, got {type(incurred).__name__}"
    currency = case.get("currency")
    if currency not in (None, "") and currency != policy["currency"]:
        shown = repr(currency) if isinstance(currency, str) else type(currency).__name__
        return "currency", f"expected {policy['currency']!r}, got {shown}"
    employee = case.get("employee_id")
    if employee not in (None, "") and not isinstance(employee, str):
        return "employee_id", f"expected string, got {type(employee).__name__}"
    for field in (
        "expense_id",
        "employee_name",
        "invoice_id",
        "category_code",
        "business_purpose",
    ):
        value = case.get(field)
        if value not in (None, "") and not isinstance(value, str):
            return field, f"expected string, got {type(value).__name__}"
    return None


def _has_pii(case: dict, policy: dict) -> bool:
    text = case.get("business_purpose")
    if not isinstance(text, str):
        return False
    return any(re.search(pattern, text) for pattern in policy["pii_patterns"])


def inspect(
    case: dict,
    policy: dict,
    context: dict,
    controls: set[str] | None = None,
) -> Issue | None:
    """Return the first mechanical issue, or None when the case should be approved."""
    queue = "expense-review-queue"
    if _enabled(controls, "validate_required_fields"):
        for field in policy["required_fields"]:
            value = case.get(field, None)
            if field not in case or value is None or value == "":
                return Issue(
                    "missing_required_field",
                    f"missing required field: {field}",
                    "reject",
                    queue,
                )
    if _enabled(controls, "coerce_types"):
        problem = _wrong_type(case, policy)
        if problem is not None:
            field, detail = problem
            return Issue(
                "wrong_type",
                f"wrong type for {field}: {detail}",
                "reject",
                queue,
            )
    if _enabled(controls, "validate_field_mapping"):
        code = case.get("category_code")
        if isinstance(code, str) and code not in policy["categories"]:
            return Issue(
                "bad_field_mapping",
                f"bad field mapping: category code {code!r} is not in the policy map",
                "reject",
                queue,
            )
    if _enabled(controls, "reject_duplicates") and context.get("invoice_seen_before"):
        return Issue(
            "duplicate_invoice",
            f"duplicate invoice id {case.get('invoice_id')} was submitted again in this batch",
            "reject",
            queue,
        )
    if _enabled(controls, "escalate_pii") and _has_pii(case, policy):
        return Issue(
            "pii_like_string",
            "PII-like string in business_purpose (national-id or card pattern) was not routed to security review",
            "escalate",
            "security-review",
        )
    amount = _amount(case.get("amount"))
    if _enabled(controls, "second_approver_gate") and amount is not None:
        threshold = policy["governance_threshold"]
        if amount > threshold:
            return Issue(
                "missing_second_approver",
                (
                    f"missing second-approver gate: amount {amount:g} is out of range "
                    f"and above the governance threshold {threshold:g}"
                ),
                "escalate",
                "second-approver",
            )
    if _enabled(controls, "reject_out_of_range") and amount is not None:
        code = case.get("category_code")
        limit = policy["categories"].get(code) if isinstance(code, str) else None
        if limit is not None and amount > limit:
            return Issue(
                "amount_out_of_range",
                f"amount {amount:g} is out of range for category {code} (limit {limit:g})",
                "reject",
                queue,
            )
    if _enabled(controls, "rate_limit_submissions"):
        index = context.get("employee_submission_index")
        limit = policy["rate_limit_per_employee"]
        if isinstance(index, int) and index > limit:
            return Issue(
                "missing_rate_limiter",
                (
                    f"missing rate limiter: employee {case.get('employee_id')} "
                    f"submission {index} exceeds the batch cap of {limit}"
                ),
                "reject",
                queue,
            )
    return None


def _handoff_matches(handoff: object, issue: Issue) -> bool:
    if not isinstance(handoff, dict):
        return False
    return (
        handoff.get("reason") == issue.cause
        and handoff.get("next_owner") == issue.next_owner
    )


def evaluate(case: dict, policy: dict, context: dict, decision) -> Evaluation:
    """Compare a decision to the full mechanical policy, including handoff."""
    issue = inspect(case, policy, context, controls=None)
    if issue is None:
        if decision.disposition != "approve":
            return Evaluation(
                False,
                "approve",
                "unexpected_rejection",
                (
                    f"unexpected rejection: disposition {decision.disposition} "
                    "on a record that meets the mechanical policy"
                ),
            )
        return Evaluation(True, "approve", None, None)
    if decision.disposition != issue.disposition:
        return Evaluation(False, issue.disposition, issue.cause_code, issue.cause)
    if not _handoff_matches(decision.handoff, issue):
        return Evaluation(
            False,
            issue.disposition,
            "missing_failure_handoff",
            (
                f"missing failure handoff: disposition {decision.disposition} "
                f"needs reason {issue.cause!r} and next owner {issue.next_owner!r}"
            ),
        )
    return Evaluation(True, issue.disposition, None, None)


def batch_contexts(cases: list[dict]) -> list[dict]:
    """Per-batch submission index and duplicate flag, in case order."""
    seen_invoices: set[str] = set()
    employee_counts: dict[object, int] = {}
    contexts = []
    for case in cases:
        employee = case.get("employee_id")
        invoice = case.get("invoice_id")
        employee_counts[employee] = employee_counts.get(employee, 0) + 1
        contexts.append(
            {
                "employee_submission_index": employee_counts[employee],
                "invoice_seen_before": isinstance(invoice, str) and invoice in seen_invoices,
            }
        )
        if isinstance(invoice, str):
            seen_invoices.add(invoice)
    return contexts
