"""Deterministic offline classifier.

This is the fallback that lets the loop run without a model. A later local
model should follow loop/retrospective/prompt.md and return the same shape:
exactly one class per failure, chosen from the five names below.
"""

from __future__ import annotations

CLASSES = ("data", "field", "process", "governance", "security")

# One code, one class. Do not add a second class for the same code.
CAUSE_CLASS = {
    "missing_required_field": "data",
    "wrong_type": "data",
    "amount_out_of_range": "data",
    "duplicate_invoice": "data",
    "bad_field_mapping": "field",
    "missing_rate_limiter": "process",
    "missing_failure_handoff": "process",
    "unexpected_rejection": "process",
    "missing_second_approver": "governance",
    "pii_like_string": "security",
}

# Used only when the cause code is not in the table. First match wins.
# Longer, more specific phrases come first so a handoff cause that quotes
# another cause does not inherit that other cause's class.
PHRASE_CLASS = (
    ("missing failure handoff", "process"),
    ("missing rate limiter", "process"),
    ("unexpected rejection", "process"),
    ("second-approver", "governance"),
    ("governance threshold", "governance"),
    ("pii-like", "security"),
    ("bad field mapping", "field"),
    ("missing required field", "data"),
    ("wrong type", "data"),
    ("duplicate invoice", "data"),
    ("out of range", "data"),
)

_GENERIC = {"failed", "failure", "error", "fail", "false"}


def classify(cause_code: str, cause: str) -> str:
    """Return exactly one root-cause class for a specific cause.

    Raises ValueError when the cause is missing, generic, or unrecognized.
    """
    text = (cause or "").strip()
    if not text or text.lower() in _GENERIC:
        raise ValueError(
            "a failure needs a specific cause before it can be classified"
        )
    if cause_code in CAUSE_CLASS:
        return CAUSE_CLASS[cause_code]
    lowered = text.lower()
    for phrase, root_class in PHRASE_CLASS:
        if phrase in lowered:
            return root_class
    raise ValueError(
        f"cannot classify cause code {cause_code!r} with cause {text!r}"
    )
