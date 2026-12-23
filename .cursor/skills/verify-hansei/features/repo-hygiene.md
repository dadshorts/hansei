# Repo hygiene

Hygiene is the operator check that no raw UCI CSV/ZIP is tracked and that the working tree has no leaked emails, OS usernames, API keys, or proxy JWTs.

## Sub-features

- `hygiene-git-ls-files` asserts git tracks zero `*.csv` / `*.zip`.
- `hygiene-scan` runs `scripts/scan_repo_hygiene.py` over the working tree.
- `hygiene-scan-log` optionally scans `git log -p <base-ref>..HEAD`.

## How to get to it (user POV)

- README quick command: `git ls-files "*.csv" "*.zip"` (must print nothing).
- Showcase Receipts tab documents: `python scripts/scan_repo_hygiene.py`.
- Flags from `scripts/scan_repo_hygiene.py`: `--repo-root`, `--base-ref` (default `main`), `--skip-git-log`.

## Driving it with python CLI

Preconditions:

- Cwd is the repository root.
- Doctor already created `$HANSEI_VERIFY_ARTIFACTS`.

- **Tracked datasets.** Run `git ls-files "*.csv" "*.zip"`. Exit `0` and stdout empty. Save the (empty) output as `$HANSEI_VERIFY_ARTIFACTS/git-ls-files-csv-zip.txt`.
- **Working-tree scan.** Run `python3 scripts/scan_repo_hygiene.py --skip-git-log`. Exit `0`. Stdout JSON has `"status": "clean"`, `"finding_count": 0`, `"csv_zip_tracked": 0`. Copy the JSON to `$HANSEI_VERIFY_ARTIFACTS/hygiene-scan.json`.
- **Log scan (optional).** Run `python3 scripts/scan_repo_hygiene.py --base-ref main`. Same JSON contract. If the branch has no commits ahead of `main`, `git_log_note` explains that; still require `finding_count == 0`.
- **Proof.** A second `git ls-files "*.csv" "*.zip"` after the scan is still empty.

## Gotchas

- Exit `1` with `"status": "findings"` is FAIL, not BLOCKED.
- `--skip-git-log` is the doctor default so an unrelated ahead-of-main leak in this branch's commits does not block unrelated CLI proofs. When the change under test is this branch, run the log scan too.
- Raw UCI CSV is gitignored on purpose (`*.csv` in `.gitignore`). Presence on disk is required for experiment runners; presence in `git ls-files` is FAIL.
