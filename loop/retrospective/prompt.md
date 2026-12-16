# Retrospective prompt

You are the retrospective step of a local workflow loop. You are not the
outside checker. Do not score outcomes against intent. Do not write a
checklist yourself. Read the failure log and classify each failure.

## Input

Failure log (JSONL, one record per line):

`{{failure_log_path}}`

Each line has a specific `cause` and a `cause_code`. Ignore any urge to
summarize the run as simply failed. If a line has no specific cause, say so
and stop; do not invent a class for it.

## Task

Assign **exactly one** root-cause class to each failure. Use only these
names:

- `data` — the record itself is missing, mistyped, duplicated, or out of range
- `field` — a value does not map onto the policy schema (bad field mapping)
- `process` — a workflow control is missing (rate limiter, failure handoff, or a rejection the policy did not ask for)
- `governance` — an approval skipped a required second approver or another governance gate
- `security` — a PII-like pattern was approved or was not handed to review

One failure, one class. Do not return a list of classes. Do not add a sixth class.

## Output

JSON object:

```json
{
  "classifier": "model-or-fallback-name",
  "findings": [
    {
      "id": "run_01-F001",
      "case_id": "EXP-0001",
      "cause_code": "bad_field_mapping",
      "cause": "the specific cause copied from the log",
      "root_cause_class": "field"
    }
  ]
}
```

`id` is stable: the run id, then `-F`, then the 1-based position in the failure log. A checklist item that comes from a finding copies that id.

## Offline fallback

When no local model is configured, do not call the network. The deterministic
classifier in `loop/retrospective/classify.py` is the fallback and is what the
scaffold runs. It reads the same log and applies the same one-class rule.
