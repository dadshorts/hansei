"""Split a workflow file into a mechanical policy and an intent statement.

The runner loads only the policy. The intent statement and the semantic
signals stay out of the decision path. The outside checker reads those
itself.
"""

from __future__ import annotations

from pathlib import Path

import yaml


def _raw(path: Path) -> dict:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"workflow file must be a mapping: {path}")
    return data


def load_policy(path: Path) -> dict:
    """Mechanical rules only. No intent text and no semantic signals."""
    raw = _raw(path)
    policy = raw["policy"]
    return {
        "name": raw["name"],
        "required_fields": list(raw["required_fields"]),
        "currency": policy["currency"],
        "governance_threshold": policy["governance_threshold"],
        "rate_limit_per_employee": policy["rate_limit_per_employee"],
        "categories": dict(policy["categories"]),
        "aliases": dict(policy["aliases"]),
        "pii_patterns": list(raw["pii_patterns"]),
    }


def load_intent(path: Path) -> dict:
    """Intent text and the signals the outside checker scores against."""
    raw = _raw(path)
    return {
        "name": raw["name"],
        "domain": raw["domain"],
        "intent": raw["intent"].strip(),
        "semantic_signals": list(raw["semantic_signals"]),
    }
