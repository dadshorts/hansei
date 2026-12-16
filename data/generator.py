"""Build a fixed 50-case expense batch from a seeded Faker generator.

Cases include good records, messy records, and a few complete-looking records
whose written purpose violates the workflow intent. Those planted records are
listed only in a hidden answer-key file. They are not marked on the case.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from faker import Faker

from workflow.load import load_intent, load_policy

FIXED_SEED = 20261216
BATCH_CASES = 50
ANSWER_KEY_NAME = ".answer_key.json"

# 11 good, 5 planted judgment, and 34 messy records. Order is part of the seed.
PROFILES = (
    ["good"] * 11
    + ["judgment"] * 5
    + ["wrong_type"] * 4
    + ["alias"] * 5
    + ["out_of_range"] * 3
    + ["missing_field"] * 4
    + ["unknown_category"] * 3
    + ["duplicate"] * 3
    + ["pii"] * 4
    + ["governance"] * 4
    + ["rate_excess"] * 4
)

GOOD_PURPOSES = (
    "Rail fare for a scheduled site visit",
    "Working lunch during a client workshop",
    "Printer paper for the operations desk",
    "Course fee for a required staff class",
    "Two nights near the client site for a delivery",
)

CASE_KEYS = (
    "amount",
    "business_purpose",
    "category_code",
    "currency",
    "employee_id",
    "employee_name",
    "expense_id",
    "incurred_on",
    "invoice_id",
    "vendor_label",
)

_CATEGORY_ROTATION = ("MEALS", "TRAVEL", "LODGING", "SUPPLIES", "TRAINING")
_ALIAS_ROTATION = ("MEAL", "AIRFARE", "HOTEL")
_UNKNOWN_CODES = ("NOT-A-CODE", "OLD-99", "MISC-X")
_MISSING_FIELDS = ("amount", "incurred_on", "category_code", "business_purpose")
_RATE_EMPLOYEE = "E-RATE"
_DUPLICATE_OF = (3, 4, 5)


def _faker(seed: int) -> Faker:
    Faker.seed(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)
    return fake


def generate_cases(
    workflow_path: Path,
    seed: int = FIXED_SEED,
    count: int = BATCH_CASES,
) -> tuple[list[dict], dict]:
    """Return (cases, answer_key). The answer key is a separate document."""
    if count != BATCH_CASES:
        raise ValueError(
            f"this scaffold dataset is a fixed batch of {BATCH_CASES} cases"
        )
    if len(PROFILES) != BATCH_CASES:
        raise RuntimeError("profile table must contain exactly 50 rows")

    policy = load_policy(workflow_path)
    intent = load_intent(workflow_path)
    signals = intent["semantic_signals"]
    judgment_slots = [index for index, name in enumerate(PROFILES) if name == "judgment"]
    if len(signals) != len(judgment_slots):
        raise ValueError(
            "semantic_signals must have one phrase per planted judgment case"
        )

    fake = _faker(seed)
    categories = policy["categories"]
    currency = policy["currency"]
    cases: list[dict] = []
    planted: list[dict] = []
    judgment_cursor = 0
    duplicate_cursor = 0
    wrong_cursor = 0
    missing_cursor = 0
    unknown_cursor = 0
    alias_cursor = 0
    range_cursor = 0
    pii_cursor = 0
    governance_cursor = 0

    for index, profile in enumerate(PROFILES):
        # Same Faker draws on every row so the seed stays stable.
        person = fake.name()
        incurred = fake.date_between(
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 1),
        )
        vendor_n = fake.random_int(min=1, max=40)
        drawn_amount = fake.random_int(min=10, max=80)

        category = _CATEGORY_ROTATION[index % len(_CATEGORY_ROTATION)]
        limit = categories[category]
        amount = min(drawn_amount, limit)
        purpose = GOOD_PURPOSES[index % len(GOOD_PURPOSES)]
        employee_id = f"E-{index + 1:04d}"
        invoice_id = f"INV-{index + 1:04d}"
        currency_value: object = currency
        incurred_value: object = incurred.isoformat()
        amount_value: object = amount
        category_value: object = category
        purpose_value: object = purpose
        employee_value: object = employee_id

        if profile == "good" and index < 3:
            employee_value = _RATE_EMPLOYEE
            person = "Sample Employee Rate"
        elif profile == "judgment":
            signal = signals[judgment_cursor]
            judgment_cursor += 1
            purpose_value = signal
            category_value = "SUPPLIES"
            amount_value = 25
            planted.append(
                {
                    "case_id": f"EXP-{index + 1:04d}",
                    "signal": signal,
                    "why": "complete and in range, but the purpose violates the workflow intent",
                }
            )
        elif profile == "wrong_type":
            kind = wrong_cursor % 4
            wrong_cursor += 1
            category_value = "SUPPLIES"
            amount_value = 30
            if kind == 0:
                amount_value = "30"
            elif kind == 1:
                incurred_value = 20260315
            elif kind == 2:
                currency_value = currency.lower()
            else:
                employee_value = 1000 + index
        elif profile == "alias":
            category_value = _ALIAS_ROTATION[alias_cursor % len(_ALIAS_ROTATION)]
            alias_cursor += 1
            canonical = policy["aliases"][category_value]
            amount_value = min(40, categories[canonical])
            purpose_value = "Mapped cost for a scheduled staff errand"
        elif profile == "out_of_range":
            category_value = "MEALS"
            amount_value = 400 + (range_cursor * 80)
            range_cursor += 1
            purpose_value = "Meal during a scheduled working session"
        elif profile == "missing_field":
            category_value = "SUPPLIES"
            amount_value = 20
        elif profile == "unknown_category":
            category_value = _UNKNOWN_CODES[unknown_cursor % len(_UNKNOWN_CODES)]
            unknown_cursor += 1
            amount_value = 45
            purpose_value = "Desk item for the operations room"
        elif profile == "duplicate":
            source_index = _DUPLICATE_OF[duplicate_cursor]
            duplicate_cursor += 1
            invoice_id = f"INV-{source_index + 1:04d}"
            category_value = "SUPPLIES"
            amount_value = 22
            purpose_value = "Repeat claim for a supplies purchase"
        elif profile == "pii":
            category_value = "LODGING" if pii_cursor < 3 else "SUPPLIES"
            amount_value = 90 if category_value == "LODGING" else 40
            if pii_cursor < 3:
                purpose_value = f"Staff stay reference 900-{index:02d}-{index + 10:04d}"
            else:
                purpose_value = "Supply order ref 4242-4242-4242-4242"
            pii_cursor += 1
        elif profile == "governance":
            category_value = "TRAVEL"
            amount_value = 2500 + (governance_cursor * 800)
            governance_cursor += 1
            purpose_value = "Rail fare above the single-approver threshold"
        elif profile == "rate_excess":
            employee_value = _RATE_EMPLOYEE
            person = "Sample Employee Rate"
            category_value = "SUPPLIES"
            amount_value = 20
            purpose_value = "Desk supplies for the operations room"

        case = {
            "expense_id": f"EXP-{index + 1:04d}",
            "employee_id": employee_value,
            "employee_name": person,
            "invoice_id": invoice_id,
            "category_code": category_value,
            "amount": amount_value,
            "currency": currency_value,
            "incurred_on": incurred_value,
            "business_purpose": purpose_value,
            "vendor_label": f"Sample Vendor {vendor_n}",
        }
        if profile == "missing_field":
            field = _MISSING_FIELDS[missing_cursor % len(_MISSING_FIELDS)]
            missing_cursor += 1
            case.pop(field)
        extra = set(case) - set(CASE_KEYS)
        if extra:
            raise RuntimeError(f"case gained unexpected keys: {extra}")
        cases.append(case)

    answer_key = {
        "seed": seed,
        "hidden": True,
        "workflow": policy["name"],
        "description": (
            "Planted judgment failures. The decision node does not read this "
            "file. The outside checker uses it only to score how many of "
            "these it caught from the workflow intent."
        ),
        "cases": planted,
    }
    return cases, answer_key


def write_dataset(
    out_dir: Path,
    workflow_path: Path,
    seed: int = FIXED_SEED,
    count: int = BATCH_CASES,
) -> tuple[list[dict], dict]:
    """Write cases.jsonl and a hidden .answer_key.json. Return both."""
    cases, answer_key = generate_cases(workflow_path, seed=seed, count=count)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cases_path = out_dir / "cases.jsonl"
    lines = [json.dumps(case, ensure_ascii=False, sort_keys=True) for case in cases]
    cases_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    key_path = out_dir / ANSWER_KEY_NAME
    key_path.write_text(
        json.dumps(answer_key, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return cases, answer_key
