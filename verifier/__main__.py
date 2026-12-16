"""`python -m verifier` entry point. Separate from the workflow loop."""

from verifier.score import main

if __name__ == "__main__":
    raise SystemExit(main())
