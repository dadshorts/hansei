# Colab bridge CLI

`src/colab_bridge.py` is the fail-closed operator CLI for auth preflight and orphan session cleanup. It wraps `wsl -d Ubuntu-24.04 --exec colab …` with `shell=False`.

## Sub-features

- `bridge-preflight` runs `preflight` (whoami + usage + orphan sessions).
- `bridge-cleanup-all` runs `cleanup-orphans --all`.
- `bridge-cleanup-lockfile` runs `cleanup-orphans --lockfile <path>`.
- `bridge-preflight-unconfigured` proves missing email fails closed before `colab new`.

## How to get to it (user POV)

- `python src/colab_bridge.py preflight [--allowed-email <email>]`
- `python src/colab_bridge.py cleanup-orphans --all`
- `python src/colab_bridge.py cleanup-orphans --lockfile colab_session.json`
- Email may come from `--allowed-email` or env `HANSEI_ALLOWED_COLAB_EMAIL`. Distro/bin: `HANSEI_WSL_DISTRO` (default `Ubuntu-24.04`), `HANSEI_WSL_COLAB_BIN` (default `colab`).

## Driving it with python CLI

Preconditions:

- Doctor import check passed.
- For live sub-features: `wsl` exists, Colab oauth2 token is cached, and an allowed email is configured.
- You are willing to stop **all** Colab sessions if you run `--all`.

- **Unconfigured fail-closed.** Unset `HANSEI_ALLOWED_COLAB_EMAIL` and run `python3 src/colab_bridge.py preflight`. Process exits nonzero and stderr/stdout mention `HANSEI_ALLOWED_COLAB_EMAIL`. This sub-feature does not need WSL.
- **Live preflight.** Run `python3 src/colab_bridge.py preflight`. Exit `0`. Stdout JSON: `"status": "ok"`, `"auth_provider"` (oauth2), `"usage"` object with `balance_cu`, `usage_rate_per_hr`, `active_assignments`. Copy JSON to `$HANSEI_VERIFY_ARTIFACTS/bridge-preflight.json`. If `wsl` is missing, **BLOCKED**.
- **Cleanup lockfile.** Only with a lockfile this run created. Run `python3 src/colab_bridge.py cleanup-orphans --lockfile <that file>`. Stdout is a JSON receipt; copy it.
- **Cleanup all.** Only if the user asked to clear every session. Run `python3 src/colab_bridge.py cleanup-orphans --all`.
- **Proof.** Quote `status` / `usage.active_assignments` from the saved JSON, not from memory.

## Gotchas

- There is no `python -m src.colab_bridge` (`src/__init__.py` only).
- `preflight` and `cleanup-orphans` are the only subcommands (`required=True`).
- `--all` and `--lockfile` are mutually exclusive and one is required.
- Live preflight spends 0 CUs but does call `colab whoami` / `sessions` / `usage` over WSL.
- Do not treat a traceback on Linux without `wsl` as a product FAIL; that is **BLOCKED**.
