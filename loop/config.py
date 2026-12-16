"""Load the run settings from the one config file.

The answer key and the score directory are not returned. The loop does not
open them.
"""

from __future__ import annotations

from pathlib import Path

import yaml

LOOP_KEYS = (
    "batch_size",
    "case_count",
    "catch_minimum",
    "checklist_template",
    "decision_node",
    "intent_file",
    "name",
    "planted_judgment_count",
    "run3_max_failure_ratio",
    "runs",
    "sample_size",
    "seed",
    "workflow_file",
)


def load_config(path: Path | None = None) -> dict:
    config_path = Path(path) if path is not None else Path("config.yaml")
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"config file must be a mapping: {config_path}")
    missing = [key for key in LOOP_KEYS if key not in raw]
    if missing:
        raise ValueError(f"config file is missing {missing}")
    return {key: raw[key] for key in LOOP_KEYS}
