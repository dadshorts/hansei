#!/bin/sh
# Run the loop in a child mount namespace that cannot read the checker.
# Uses unshare from util-linux. Works on WSL without root and without Docker.
# HANSEI_ISOLATION_PROBE=1 checks the hide and exits.
set -eu
root=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
empty=$(mktemp -d)
trap 'rm -rf "$empty"' EXIT
cd "$root"
unshare --user --mount --map-root-user sh -c '
  mount --bind "$1" "$2" || exit 1
  if [ -e "$2/score.py" ]; then
    echo "checker directory is still visible" >&2
    exit 1
  fi
  echo "checker hidden"
  if [ "${HANSEI_ISOLATION_PROBE:-}" = "1" ]; then
    exit 0
  fi
  shift 2
  exec python -m loop.runner.cli "$@"
' sh "$empty" "$root/outside-verifier" "$@"
