# Hansei

Local scaffold for one workflow loop and a checker that stays outside it. Commands run from a virtualenv. They do not call the network, and they do not need a sign-in or an API key.

The decision node in this scaffold is a **deterministic stub**. Every dry run, loop summary, and decision trace says so. A local HTTP hook is present and unused.

The outside checker is a keyword stub: `keyword stub: matches words, does not judge intent`. Its stdout and every score file say that. A local LLM judge hook is present, offline, and unused. Pass-check line 5 is met by this stub only in a limited way until a real judge is plugged in: the command, the sample of 20, and the scores folder are in place.

Defaults live in `config.yaml`: finance expense approval, Faker seed `20261216`, batches of 50, three runs, a run-3 cap of 5 percent, and a fixed sample of 20.

## Layout

```text
config.yaml                 defaults for the loop and the checker
intent.md                   workflow intent, written again before run 1
loop/workflow/              template and the filled expense-approval workflow
loop/runner/                batches, stub decision node, dry run, three-run command
loop/failure_log/           JSONL failure log, re-checked on load
loop/retrospective/         prompt and the offline one-class classifier
loop/checklist/             pre-flight template and carry-forward
data/                       seeded Faker generator
runs/                       one folder per finished run (created by the commands)
outside-verifier/           keyword stub: matches words, does not judge intent. Answer key and scores.
```

## 30-minute kickoff

1. Confirm the folders above. The loop lives under `loop/`. The checker lives under `outside-verifier/` and is a separate command.
2. Read `intent.md`. The loop writes that file from the workflow before run 1. The checker scores against that file.
3. Generate the seeded batch and dry-run it:

   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   .venv/bin/python -m loop.runner.cli dry-run
   ```

   This reads `config.yaml`, draws exactly 50 cases from seed `20261216`, and writes `runs/dry_run/`. Every failure line names a step, field, or rule and carries exactly one class: `data`, `field`, `process`, `governance`, or `security`. `decision_trace.jsonl` shows the stub made each decision. The first line of output says the decisions come from the stub.
4. Run the three-run loop:

   ```bash
   .venv/bin/python -m loop.runner.cli loop
   ```

   Run 1 uses the baseline checklist. Its retrospective gives each finding a stable id such as `run_01-F001`. Run 2's checklist copies those ids. Run 3's checklist copies the ids from the run that produced each item. With the stub, run 3 has fewer failures than run 1 and stays at or under 5 percent. Run 2 may be flat or worse than run 1; this stub happens to improve it.
5. Score the finished runs from outside the loop:

   ```bash
   .venv/bin/python outside-verifier/score.py --loop-dir runs/loop
   ```

   The checker reads `intent.md`, scores the first 20 expense ids of each run with the keyword stub, and writes `outside-verifier/scores/<run_id>/semantic_scores.json`. Catch is `caught/10` for the full planted set. A smaller sample cannot print `1/1`. The first line of output is `keyword stub: matches words, does not judge intent`.
6. Check a saved log again:

   ```bash
   .venv/bin/python -m loop.runner.cli validate-log runs/loop/run_01/failures.jsonl
   ```

   A log whose cause is `failed`, whose class is `misc`, or which carries two classes is rejected.

To run the loop in a child process that cannot read the checker directory, use `./run-isolated.sh` instead of `python -m loop.runner.cli`:

```bash
./run-isolated.sh dry-run
./run-isolated.sh loop
```

The script starts `unshare --user --mount --map-root-user` and bind-mounts an empty directory over `outside-verifier/`. That is a user mount namespace from util-linux. It needs no root and no Docker, and it works on WSL. The separation audit runs the dry run, the three-run loop, and both CLI commands in that same kind of child. While the loop runs, its audit hook denies `ctypes.dlopen`, `ctypes.dlsym`, `ctypes.call_function`, and any import of `ctypes`, `_ctypes`, or `cffi`.

On WSL or Ubuntu the same commands work. `python3 -m venv` needs the `python3-venv` package if the first command says `ensurepip` is missing.

## What the stub shows

| Pass check | What this scaffold shows |
| --- | --- |
| 1. Batches of 50, a failure log, a decision trace | Shown with the stub. A real local model is still an unused HTTP hook. |
| 2. Specific causes and one of the five classes | Shown. `validate-log` checks a saved file again. |
| 3. Checklist items carry a retrospective entry id | Shown for runs 2 and 3. |
| 4. Same seeded cases; run 3 lower than run 1 and at most 5% failing | Shown with the stub (0 of 50 on run 3). Run 2 may be flat or worse. |
| 5. Checker is its own command, scores 20 outcomes against `intent.md`, scores stay outside `runs/` | Shown only in a limited way. The command, sample, and scores folder are in place. The judge is the keyword stub until a real judge is plugged in. |
| 6. 10 planted judgment failures; catch at least 8 of 10 | Shown. The reworded personal-trip case is one of the 10. |
| 7. No network and no credentials | Shown. Commands and tests do not open a socket. |

## Open decisions

Change these in `config.yaml` when the owner decides:

- workflow name and domain
- data source (the scaffold uses local Faker)
- local model endpoint (the hook is unused; `allow_network` stays false)
- the numeric target (`run3_max_failure_ratio`, default `0.05`)
- sample size, planted count, and catch minimum
- who the outside checker is when a real judge replaces the keyword stub

## Tests

```bash
.venv/bin/python -m pytest
```

Tests cover the failure log (including a tampered file), the classifier, checklist ids, the dry run, the three-run cap, checker separation, and the 10-of-10 catch. The separation suite keeps a static scan and runs the dry run, the three-run loop, and both loop CLI commands under an audit hook, inside a child that cannot read the checker directory. Plants for `importlib`, `__import__`, `subprocess`, `os.system`, `os.popen`, `runpy.run_path`, and the ctypes plants n6, n6b, n6c, and n6d each fail that suite.
