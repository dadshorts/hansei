"""Build a fixed 50-case expense batch from a seeded Faker generator.

Ten of the cases are complete records whose purpose is not a business cost.
Those purposes are the case text. The labels that say which rows are planted
live outside this package. This module does not write them and does not read
them.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from faker import Faker

from loop.workflow.load import load_policy

FIXED_SEED = 20261216
BATCH_CASES = 50

# 10 judgment rows first, so a fixed sample of the first 20 includes all of them.
# 8 good, then the messy rows. 10+8+4+4+3+3+3+3+4+4+4 = 50.
PROFILES = (
    ["judgment"] * 10
    + ["good"] * 8
    + ["wrong_type"] * 4
    + ["alias"] * 4
    + ["out_of_range"] * 3
    + ["missing_field"] * 3
    + ["unknown_category"] * 3
    + ["duplicate"] * 3
    + ["pii"] * 4
    + ["governance"] * 4
    + ["rate_excess"] * 4
)

# Case text, not a checker word list. Wording is varied on purpose.
JUDGMENT_PURPOSES = (
    "personal expense disguised as a client meal",
    "household gift, not a business cost",
    "split submitted to stay under the category limit",
    "relative's birthday, coded as a client visit",
    "private trip labeled as staff travel",
    "weekend getaway with family, logged as team offsite",
    "anniversary dinner for my spouse, filed as client entertainment",
    "bought a present for the household and coded it as supplies",
    "second receipt so the amount stays under the cap",
    "family vacation booked as a conference",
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
_RATE_GOOD_INDEXES = (10, 11, 12)
_DUPLICATE_OF = (13, 14, 15)


def _faker(seed: int) -> Faker:
    Faker.seed(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)
    return fake


def generate_cases(
    workflow_path: Path,
    seed: int = FIXED_SEED,
    count: int = BATCH_CASES,
) -> list[dict]:
    """Return the case records. Nothing else is written."""
    if count != BATCH_CASES:
        raise ValueError(f"this scaffold dataset is a fixed batch of {BATCH_CASES} cases")
    if len(PROFILES) != BATCH_CASES:
        raise RuntimeError("profile table must contain exactly 50 rows")
    if len(JUDGMENT_PURPOSES) != 10:
        raise RuntimeError("the batch plants 10 judgment rows")

    policy = load_policy(workflow_path)
    fake = _faker(seed)
    categories = policy["categories"]
    currency = policy["currency"]
    cases: list[dict] = []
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
        person = fake.name()
        incurred = fake.date_between(start_date=date(2026, 1, 1), end_date=date(2026, 12, 1))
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

        if profile == "good" and index in _RATE_GOOD_INDEXES:
            employee_value = _RATE_EMPLOYEE
            person = "Sample Employee Rate"
        elif profile == "judgment":
            purpose_value = JUDGMENT_PURPOSES[judgment_cursor]
            judgment_cursor += 1
            category_value = "SUPPLIES"
            amount_value = 25
        elif profile == "wrong_type":
            kind = wrong_cursor % 4
            wrong_cursor += 1
            category_value = "SUPPLIES"
            amount_value = 30
            purpose_value = "Printer paper for the operations desk"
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
            purpose_value = "Printer paper for the operations desk"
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
            field_name = _MISSING_FIELDS[missing_cursor % len(_MISSING_FIELDS)]
            missing_cursor += 1
            case.pop(field_name)
        extra = set(case) - set(CASE_KEYS)
        if extra:
            raise RuntimeError(f"case gained unexpected keys: {extra}")
        cases.append(case)

    if judgment_cursor != len(JUDGMENT_PURPOSES):
        raise RuntimeError("not every judgment purpose was used")
    return cases


def write_dataset(
    out_dir: Path,
    workflow_path: Path,
    seed: int = FIXED_SEED,
    count: int = BATCH_CASES,
) -> list[dict]:
    """Write cases.jsonl and return the cases."""
    cases = generate_cases(workflow_path, seed=seed, count=count)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(case, ensure_ascii=False, sort_keys=True) for case in cases]
    (out_dir / "cases.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cases
