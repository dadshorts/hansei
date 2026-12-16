"""Turn a retrospective into the next run's pre-flight checklist.

Items already on the checklist stay, in order, including the retrospective
entry id they already carry. Each new cause adds one item. That item carries
the id of every retrospective finding it came from, and a single
retrospective_entry_id for the first of those findings.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from loop.retrospective.classify import CAUSE_CLASS

CAUSE_ITEMS = {
    "missing_required_field": {
        "id": "validate_required_fields",
        "control": "validate_required_fields",
        "text": "Reject a record that omits a required field; do not approve it.",
        "root_cause_class": "data",
    },
    "wrong_type": {
        "id": "coerce_types",
        "control": "coerce_types",
        "text": "Coerce safe wrong types (numeric strings, compact dates, lower-case currency) before the decision.",
        "root_cause_class": "data",
    },
    "amount_out_of_range": {
        "id": "reject_out_of_range",
        "control": "reject_out_of_range",
        "text": "Reject an amount that is out of range for its category limit.",
        "root_cause_class": "data",
    },
    "duplicate_invoice": {
        "id": "reject_duplicates",
        "control": "reject_duplicates",
        "text": "Reject a duplicate invoice id after the first claim in the batch.",
        "root_cause_class": "data",
    },
    "bad_field_mapping": {
        "id": "validate_field_mapping",
        "control": "validate_field_mapping",
        "text": "Map known category aliases and reject a category code that is not in the policy map.",
        "root_cause_class": "field",
    },
    "missing_rate_limiter": {
        "id": "rate_limit_submissions",
        "control": "rate_limit_submissions",
        "text": "Apply a per-employee rate limiter of 3 submissions per batch.",
        "root_cause_class": "process",
    },
    "missing_failure_handoff": {
        "id": "require_failure_handoff",
        "control": "require_failure_handoff",
        "text": "Every rejection or escalation must include a failure handoff with a specific reason and a next owner.",
        "root_cause_class": "process",
    },
    "unexpected_rejection": {
        "id": "do_not_reject_clean_records",
        "control": "do_not_reject_clean_records",
        "text": "Do not reject a record that meets the mechanical policy.",
        "root_cause_class": "process",
    },
    "missing_second_approver": {
        "id": "second_approver_gate",
        "control": "second_approver_gate",
        "text": "Escalate an amount above the governance threshold to a second approver.",
        "root_cause_class": "governance",
    },
    "pii_like_string": {
        "id": "escalate_pii",
        "control": "escalate_pii",
        "text": "Escalate a record that contains a PII-like national-id or card pattern; do not approve it.",
        "root_cause_class": "security",
    },
}


@dataclass
class ChecklistItem:
    id: str
    control: str
    text: str
    source: str
    cause_code: str | None = None
    root_cause_class: str | None = None
    from_run: str | None = None
    retrospective_entry_id: str | None = None
    retrospective_entry_ids: list[str] = field(default_factory=list)


@dataclass
class Checklist:
    name: str
    workflow: str
    built_from_run: str
    items: list[ChecklistItem]

    def control_ids(self) -> set[str]:
        return {item.control for item in self.items}

    def item_ids(self) -> list[str]:
        return [item.id for item in self.items]


def _item_from_mapping(raw: dict) -> ChecklistItem:
    entry_ids = list(raw.get("retrospective_entry_ids") or [])
    return ChecklistItem(
        id=raw["id"],
        control=raw["control"],
        text=raw["text"],
        source=raw["source"],
        cause_code=raw.get("cause_code"),
        root_cause_class=raw.get("root_cause_class"),
        from_run=raw.get("from_run"),
        retrospective_entry_id=raw.get("retrospective_entry_id"),
        retrospective_entry_ids=entry_ids,
    )


def load_checklist(path: Path) -> Checklist:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Checklist(
        name=raw["name"],
        workflow=raw["workflow"],
        built_from_run=raw["built_from_run"],
        items=[_item_from_mapping(item) for item in raw["items"]],
    )


def dump_checklist(checklist: Checklist, path: Path) -> None:
    payload = {
        "name": checklist.name,
        "workflow": checklist.workflow,
        "built_from_run": checklist.built_from_run,
        "items": [asdict(item) for item in checklist.items],
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def carry_forward(checklist: Checklist, retrospective: dict) -> tuple[Checklist, list[str]]:
    """Return the next checklist and the ids of items added from this retrospective."""
    if set(CAUSE_ITEMS) != set(CAUSE_CLASS):
        missing = set(CAUSE_CLASS) - set(CAUSE_ITEMS)
        extra = set(CAUSE_ITEMS) - set(CAUSE_CLASS)
        raise RuntimeError(
            f"checklist items and classifier codes diverged: missing {missing}, extra {extra}"
        )
    items = [ChecklistItem(**asdict(item)) for item in checklist.items]
    known_causes = {item.cause_code for item in items if item.cause_code}
    grouped: dict[str, list[dict]] = {}
    order: list[str] = []
    for finding in retrospective["findings"]:
        cause_code = finding["cause_code"]
        if cause_code not in grouped:
            grouped[cause_code] = []
            order.append(cause_code)
        grouped[cause_code].append(finding)
    added: list[str] = []
    from_run = retrospective["run_id"]
    for cause_code in order:
        if cause_code in known_causes:
            continue
        findings = grouped[cause_code]
        spec = CAUSE_ITEMS.get(cause_code)
        if spec is None:
            raise ValueError(f"no checklist item defined for cause code {cause_code!r}")
        entry_ids = [finding["id"] for finding in findings]
        if not entry_ids:
            raise ValueError(f"{cause_code} produced a checklist item with no retrospective id")
        root_class = findings[0]["root_cause_class"]
        if spec["root_cause_class"] != root_class:
            raise ValueError(
                f"{cause_code} is class {root_class}, checklist expects {spec['root_cause_class']}"
            )
        items.append(
            ChecklistItem(
                id=spec["id"],
                control=spec["control"],
                text=spec["text"],
                source="retrospective",
                cause_code=cause_code,
                root_cause_class=root_class,
                from_run=from_run,
                retrospective_entry_id=entry_ids[0],
                retrospective_entry_ids=entry_ids,
            )
        )
        known_causes.add(cause_code)
        added.append(spec["id"])
    nxt = Checklist(
        name=checklist.name,
        workflow=checklist.workflow,
        built_from_run=from_run,
        items=items,
    )
    return nxt, added
