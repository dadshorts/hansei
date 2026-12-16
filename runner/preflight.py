"""Apply checklist repairs before the decision node sees a case.

Repairs are a copy. The submitted case is left unchanged.
"""

from __future__ import annotations

import copy
import datetime as dt


def _compact_date(value: int) -> str | None:
    text = f"{value:08d}"
    if len(text) != 8:
        return None
    try:
        dt.date(int(text[0:4]), int(text[4:6]), int(text[6:8]))
    except ValueError:
        return None
    return f"{text[0:4]}-{text[4:6]}-{text[6:8]}"


def apply_preflight(case: dict, controls: set[str], policy: dict) -> dict:
    prepared = copy.deepcopy(case)
    if "coerce_types" in controls:
        amount = prepared.get("amount")
        if isinstance(amount, str):
            try:
                number = float(amount.strip())
            except ValueError:
                number = None
            if number is not None:
                prepared["amount"] = int(number) if number.is_integer() else number
        incurred = prepared.get("incurred_on")
        if isinstance(incurred, int) and not isinstance(incurred, bool):
            parsed = _compact_date(incurred)
            if parsed is not None:
                prepared["incurred_on"] = parsed
        currency = prepared.get("currency")
        expected = policy["currency"]
        if isinstance(currency, str) and currency.upper() == expected and currency != expected:
            prepared["currency"] = expected
        employee = prepared.get("employee_id")
        if isinstance(employee, int) and not isinstance(employee, bool):
            prepared["employee_id"] = str(employee)
    if "validate_field_mapping" in controls:
        code = prepared.get("category_code")
        alias = policy["aliases"].get(code) if isinstance(code, str) else None
        if alias:
            prepared["category_code"] = alias
    return prepared
