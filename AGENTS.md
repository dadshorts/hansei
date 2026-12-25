# Hansei — Repository Rules

## Core Discipline

- **Fail-closed ("No Action, No Harm"):** Every remote action across the Windows -> WSL 2 -> Colab bridge (`docs/colab-connection-spec.md`) must pass account, session, hardware, and timeout gates before compute is allocated. Tear down active runtimes in `try/finally`.
- **Zero-dependency core:** Core bridge and test modules use Python `>=3.11` standard library only, explicit `shell=False` argument lists, and immutable JSON/log receipts.
- **Offline first (0.00 CUs):** Default to offline verification unless live Colab GPU execution is explicitly authorized.
  - Run offline tests: `python -m unittest discover -s tests -v`

## Gate 10 Public Hygiene

- Run `python scripts/scan_repo_hygiene.py` before finishing any change — it must exit `0` with `0` findings.
- Never commit `*.csv`, `*.zip`, `.env`, tokens, secrets, PII, real names, personal emails, or local user paths. Use relative repository paths only in tracked files and docs.
- Keep `RESUME.md` untracked. Never commit transient root runtime lockfiles (`.colab_warm_*.json`, `/colab_session.json`).

## Red & Green Verification

- Every capability requires both **Green** proofs (expected happy-path execution with deterministic seeds and SHA-256 receipts) and **Red** proofs (preflight rejections, fail-closed fallbacks, and forced failure paths).
- **Separate builder and verifier:** A builder never grades its own work. Return concrete `PASS`, `FAIL`, or `BLOCKED` verdicts with evidence.
- **Strict merge gate:** Never push or merge to `main` without explicit approval for the exact commit SHA.
