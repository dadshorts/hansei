# Hansei

Hansei is a small local loop: run one workflow against messy simulated data, log every failure with a specific cause, classify each failure, and turn that retrospective into the pre-flight checklist for the next run. A separate checker scores whether outcomes meet the workflow's intent. It is not called by the loop.

The decision node in this scaffold is a **deterministic stub**. It is not a local model. Every stub result says so.

```
Decisions in this run come from the deterministic stub, not from a local model.
```

Python 3.11 or newer. A virtual environment and pip are enough. No containers, no accounts, no API keys, and no network after the packages below are installed.

## 30-minute kickoff

Times are estimates.

| Min | Who | Step |
| --- | --- | --- |
| 0–3 | Owner | Read the spec and this README. |
| 3–5 | Owner | Pick the working name. Default in this repo: Hansei. |
| 5–10 | Owner | Pick the first workflow. Default: `workflow/expense_approval.yaml` (expense approval). |
| 10–15 | Owner | Pick the data source. Default: seeded Python Faker in `data/generator.py`, generated locally, no account. |
| 15–20 | Owner | Accept or replace the open decisions at the bottom of this README. |
| 20–25 | Owner | Read the pass check below and confirm or edit it. |
| 25–30 | Builder | The scaffold folders are already here: `workflow`, `data`, `runner`, `failure_log`, `retrospective`, `checklist`, and `verifier`. |

The filled workflow states its intent in `workflow/expense_approval.yaml`. The outside checker scores against that text.

## Layout

| Path | Role |
| --- | --- |
| `workflow/template.yaml` | Blank workflow. Replace the `REPLACE_` values. |
| `workflow/expense_approval.yaml` | Filled finance example, including the intent. |
| `data/generator.py` | Seeded Faker generator. Fixed seed `20261216`, exactly 50 cases. |
| `data/generated/.answer_key.json` | Hidden list of planted judgment failures. Created when you generate data. The decision node does not read it. |
| `runner/` | Batch harness, mechanical rules, stub decision node, and the unused local HTTP hook. |
| `failure_log/` | JSONL logger. One record per failure, with a specific cause and one class. |
| `retrospective/prompt.md` | Prompt for a later model. |
| `retrospective/classify.py` | Deterministic offline classifier used today. |
| `checklist/template.yaml` | Baseline pre-flight checklist. |
| `checklist/carry.py` | Copies the retrospective onto the next run's checklist. |
| `verifier/` | Outside checker. Own command. The loop does not import it. |

Run output goes to `runs/` (gitignored).

## WSL setup

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest
```

Installing those three packages needs a network once. After that, the commands and the tests do not use the network and do not read any credentials.

If `python3 -m venv` says the venv module is missing, install the distro package that provides it (`python3-venv`) and run the command again.

## Commands

Dry run. Exactly 50 cases, seed `20261216`, one batch, stub decision node. Writes a failure log and a decision trace:

```bash
python -m runner.cli dry-run
```

| Output | What it is |
| --- | --- |
| `runs/dry_run/failures.jsonl` | One record per mechanical failure. |
| `runs/dry_run/decision_trace.jsonl` | One trace per case. `decision_node` is `deterministic-stub`. |
| `runs/dry_run/results.jsonl` | Pass or fail for every case. |
| `runs/dry_run/retrospective.json` | One class per failure, from the offline classifier. |
| `data/generated/.answer_key.json` | Planted judgment failures. Not loaded by the runner. |

Runs 1 to 3 on the same 50 cases. The checklist carries forward and the stub honors the new controls, so the mechanical failure count drops:

```bash
python -m runner.cli loop
```

`runs/loop/summary.json` records the three failure counts and the checklist items added between runs. The loop does not call the outside checker. `outside_checker_called` in that file is false, and no score file is written.

Score a finished run from outside the loop. Scores are saved next to that run's results:

```bash
python -m verifier score --run-dir runs/loop/run_01
python -m verifier score --loop-dir runs/loop
```

`runs/loop/run_01/semantic_scores.json` (and the same name under `run_02` and `run_03`) holds the sample, the intent score, any judgment failure the mechanical check marked as passed, and the catch count against the hidden answer key.

Batch size defaults to 50 and can be changed with `--batch-size`. Duplicate and rate-limit checks are per batch. Keep 50 for this dataset so the demonstration stays on one batch.

## What the stub demonstrates

The baseline checklist only confirms that the intent text is loaded. It does not turn on protective controls.

- Run 1: the stub approves records the mechanical policy would reject or escalate. **34 failures**, covering all five classes: data, field, process, governance, and security. Each record names a specific cause (for example `bad field mapping: category code 'OLD-99' is not in the policy map`, or `missing rate limiter: employee E-RATE submission 4 exceeds the batch cap of 3`).
- The retrospective assigns exactly one class per failure. `checklist/carry.py` adds one checklist item per new cause. Those items are the checklist run 2 loads.
- Run 2 uses that checklist. Safe type errors are coerced and known category aliases are mapped, so those failures disappear. The other bad records are rejected or escalated, but without a handoff, so the remaining failures are `missing failure handoff`. **25 failures.**
- Run 3 adds the handoff control. The mechanical failure count is **0**. The checklist still holds every item from the earlier retrospectives. A further run would keep that checklist and add nothing new, because there is no new cause.
- Five cases are complete, in range, and correctly mapped, but the written purpose is personal, a gift, or a split made to stay under the limit. The mechanical check marks them passed on every run. The outside checker flags those five (`EXP-0012` through `EXP-0016`). The hidden answer key lists them so the catch can be scored. On this dataset the checker catches all five and records no false flags.

The mechanical failure count falls across runs 1 to 3 under the stub (34, 25, 0). Mean intent scores on the same runs are 0.22, 0.40, and 0.90: the five planted cases stay mechanical passes, so the intent score levels off below 1 after the mechanical count reaches 0. No numeric target is set; the counts are only the demonstration.

## Pass check

| # | What the checker should be able to watch | Shown by this scaffold | Still open |
| --- | --- | --- | --- |
| 1 | One full run of the workflow and dataset, in a batch of about 50, with a failure log. | `python -m runner.cli dry-run` and `python -m runner.cli loop`. | A real local model as the decision node. The stub is labeled in the trace, the log, and the stdout. |
| 2 | Every failure names a specific cause, and the retrospective gives it one class: data, field, process, governance, or security. | The logger refuses a generic "failed". The offline classifier assigns the class. | A model following `retrospective/prompt.md`. The prompt is not executed. |
| 3 | The next run's checklist contains the items from that retrospective. | `runs/loop/run_02/checklist_in.yaml` is the carry-forward from run 1, and run 3 keeps those items and adds the run 2 handoff item. | The owner may edit wording. |
| 4 | Across runs 1 to 3, the failure count goes down. | Stub counts on the fixed seed: 34, then 25, then 0. The loop prints the table. | The numeric target. A real model may not fall the same way. |
| 5 | An outside checker, not called by the loop or the retrospective, scores a sample against the intent and saves the scores next to the run. | `python -m verifier score`. The loop never imports that package. | The owner reading the scores. Scores on real model output. |
| 6 | The checker flags at least one judgment failure that the mechanical pass marked as passed, or records that it found none. | Five planted cases are flagged. `answer_key_catch` scores the catch. A run with none records `none_found_note`. | Real model output may miss different cases. |
| 7 | No sign-in, nothing on an external account, no outside system. | No credentials, no network calls, no account. The local HTTP hook raises unless a caller sets `allow_network=True`, and no command does that. | Any later sign-in still has to be done by the owner, on purpose. |

## Failure record

`failures.jsonl` is one JSON object per line. A record always has `cause` (a specific sentence) and `root_cause_class` (exactly one of the five names). The logger will not write the word "failed" on its own.

Classes:

| Class | Examples in this dataset |
| --- | --- |
| data | Missing required field, wrong type, duplicate invoice id, amount out of range for the category. |
| field | Category code is not in the policy map. |
| process | Missing rate limiter, missing failure handoff. |
| governance | Amount above the governance threshold without a second approver. |
| security | PII-like national-id or card pattern left in the purpose text. |

## Local model hook

`runner/decision.py` defines `LocalHttpDecisionNode`. `build_request` returns a generate-style body (`model`, `prompt`, `stream: false`) aimed at `http://127.0.0.1:11434/api/generate`. `decide` does not open a socket unless `allow_network=True`. The dry run and the loop never construct this node.

## Open decisions

| Decision | Default in this scaffold | Status |
| --- | --- | --- |
| Name | Hansei | Open. The owner picks the final name. |
| Workflow | Expense approval, `workflow/expense_approval.yaml` | Open. One finance workflow. |
| Data source | Python Faker, seed `20261216`, local only | Open. |
| Local model | None. Deterministic stub. HTTP hook is unused. | Open. Which model, and whether it runs locally. |
| Numeric target | Not set. The stub shows the count falling and does not declare success against a target. | Open. The owner sets the number. |
| Verifier | `python -m verifier score`, scores saved beside the run | Open. The owner still reads the scores. |

## Tests

```bash
python -m pytest
```

The tests cover the logger, the offline classifier, checklist carry-forward, the 50-case dry run, the three-run drop, checker separation (no import, no writes into `verifier/`), and the planted judgment failures.
