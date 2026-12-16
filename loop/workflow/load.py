"""Split a workflow file into a mechanical policy and an intent statement.

The runner publishes the intent text to intent.md before run 1. The outside
checker reads that file. This loader does not read a phrase list.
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
    """Mechanical rules only. No intent text."""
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
    """Intent text that is written to intent.md before run 1."""
    raw = _raw(path)
    return {
        "name": raw["name"],
        "domain": raw["domain"],
        "intent": str(raw["intent"]).strip(),
    }


def publish_intent(workflow_path: Path, intent_path: Path) -> str:
    """Write the workflow intent to intent.md. Call this before run 1."""
    intent = load_intent(workflow_path)["intent"] + "\n"
    destination = Path(intent_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(intent, encoding="utf-8")
    return intent
