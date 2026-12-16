"""Scaffold text stays free of the disallowed joke name and of secrets."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANNED = "Sky" + "net"
TEXT_SUFFIXES = {".py", ".md", ".yml", ".yaml", ".toml", ".txt", ".json"}
SKIP = {".git", ".venv", ".pytest_cache", "__pycache__", "runs", "data/generated"}


def test_repo_text_does_not_use_the_disallowed_name():
    hits = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP or part.startswith(".venv") for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {".gitignore"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if BANNED.lower() in text.lower():
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []


def test_repo_has_no_private_key_material():
    hits = []
    marker = "BEGIN " + "PRIVATE KEY"
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if any(part in SKIP for part in path.parts):
            continue
        if marker in path.read_text(encoding="utf-8", errors="ignore"):
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []
