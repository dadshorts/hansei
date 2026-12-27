"""Gate 10 repository hygiene scanner for Hansei (Python >= 3.11 stdlib-only).

Scans tracked and untracked non-ignored working tree files, checks that zero
``*.csv`` or ``*.zip`` files are tracked in git, and scans ``git log -p
<base-ref>..HEAD`` for PII, usernames, real names, local paths, and raw tokens.

Never prints matched secret or PII values — only ``source``, ``file``, ``line``,
and ``rule``. Exits ``0`` when clean, ``1`` when any finding is detected.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

_SCRIPT_REPO_ROOT = Path(__file__).resolve().parents[1]
_EXCLUDED_EXACT = frozenset({"RESUME.md"})
_EXCLUDED_PARTS = frozenset({".git", "__pycache__", ".pytest_cache", ".venv", "venv"})
_AUTHORED_SUFFIXES = frozenset({".md", ".html", ".htm", ".js", ".css", ".svg", ".txt"})

# Patterns constructed via concatenation so this file never triggers self-false-positives.
_GENERAL_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("os_username", re.compile(r"(?i)\b" + "bo" + "nja" + r"\b")),
    ("personal_email_fragment", re.compile(r"(?i)" + "bo" + "njarney")),
    (
        "real_full_name",
        re.compile(r"(?i)\b" + "jo" + "n" + r"\s+" + "bar" + "ney" + r"\b"),
    ),
    ("real_surname", re.compile(r"(?i)\b" + "bar" + "ney" + r"\b")),
    (
        "non_example_email",
        re.compile(
            r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@(?!(?:[A-Za-z0-9.-]*\.)?example\.com\b|"
            r"[A-Za-z0-9.-]*noreply\.github\.com\b|enterprise(?:-itsm)?\.internal\b)"
            r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
        ),
    ),
    (
        "win_user_path",
        re.compile(
            r"[A-Za-z]:\\+Users\\+(?!(?:demo|<user>|user|runner|Public|Default)(?=[\\/\s\"'`]|$))"
            r"[^\\/\s\"'`]+",
            re.IGNORECASE,
        ),
    ),
    (
        "linux_home_path",
        re.compile(
            r"/" + "ho" + r"me/(?!(?:demo|<user>|user|runner)(?=[/\s\"'`]|$))[^/\s\"'`]+"
        ),
    ),
    (
        "colab_proxy_token",
        re.compile(
            r"colab-runtime-proxy" + r"-token=(?!<redacted>|REDACTED\b|\.\.\.)"
            r"[^&\s'\"<>]+",
            re.IGNORECASE,
        ),
    ),
    ("github_oauth_token", re.compile(r"\bgh" + r"o_[A-Za-z0-9]{16,}\b")),
    ("github_pat_token", re.compile(r"\bgh" + r"p_[A-Za-z0-9]{16,}\b")),
    ("google_api_key", re.compile(r"\bAI" + r"za[0-9A-Za-z_-]{20,}\b")),
    ("openai_proj_key", re.compile(r"\bsk-" + r"proj-[A-Za-z0-9_-]{16,}\b")),
    ("openai_legacy_key", re.compile(r"\bsk-" + r"[A-Za-z0-9]{32,}\b")),
    ("aws_access_key", re.compile(r"\bAK" + r"IA[0-9A-Z]{16}\b")),
)

# Standalone first name check scoped to authored docs/site files to avoid noise in raw/vendor code.
_AUTHORED_ONLY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("real_first_name_authored", re.compile(r"(?i)\b" + "jo" + "n" + r"\b")),
)

# Strict file-scoped exemptions for known regex definitions and synthetic test fixtures only.
_FILE_SCOPED_REGEX_LINE_PREFIXES: dict[str, tuple[tuple[str, str], ...]] = {
    "src/colab_bridge.py": (
        (
            "_LINUX_HOME_PATH_RE = re.compile(",
            'r"(/' + 'ho' + 'me/)([^/\\s\\"\'`]+)"',
        ),
        (
            "_COLAB_PROXY_TOKEN_RE = re.compile(",
            'r"(colab-runtime-proxy' + '-token=)[^&\\s\'\\"]+"',
        ),
    ),
}

_FILE_SCOPED_LITERALS: dict[str, tuple[str, ...]] = {
    "tests/test_colab_bridge.py": (
        "alice.private" + "@" + "gmail.com",
        "bob" + "@" + "company.org",
        "C:\\Us" + "ers\\alice\\",
        "/" + "ho" + "me/alice/",
        "/" + "ho" + "me/bob/",
        "eyJhbGciOiJIUzI1NiJ9.secret.sig",
    ),
    "tests/test_cutover_loop.py": (
        'f"/' + 'ho' + 'me/{current_user}"',
    ),
    "experiments/test-04-servicenow-cutover/friction_log.md": (
        "`colab-runtime-proxy" + "-token=[^&\\s'\"]+`",
    ),
}


def _apply_file_scoped_exemptions(rel_posix: str, line: str) -> str:
    """Mask only exact known regex definitions or synthetic fixtures for specific files."""
    masked = line
    prefix_specs = _FILE_SCOPED_REGEX_LINE_PREFIXES.get(rel_posix)
    if prefix_specs:
        stripped = masked.lstrip()
        for prefix, exact_pattern_literal in prefix_specs:
            if stripped.startswith(prefix) and exact_pattern_literal in masked:
                masked = masked.replace(exact_pattern_literal, "<regex-def>")
    for literal in _FILE_SCOPED_LITERALS.get(rel_posix, ()):
        if literal in masked:
            masked = masked.replace(literal, "<exempt-fixture>")
    return masked


def _run_git(repo_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _is_excluded_relpath(rel_posix: str) -> bool:
    name = Path(rel_posix).name
    if rel_posix in _EXCLUDED_EXACT or name in _EXCLUDED_EXACT:
        return True
    if name.startswith(".colab_warm_"):
        return True
    parts = set(Path(rel_posix).parts)
    if parts & _EXCLUDED_PARTS:
        return True
    return False


def _is_authored_file(rel_posix: str) -> bool:
    p = Path(rel_posix)
    if p.parts and p.parts[0] == "site" and p.suffix.lower() in {".html", ".js", ".css", ".svg", ".md"}:
        return True
    if p.suffix.lower() in _AUTHORED_SUFFIXES and (
        len(p.parts) == 1 or p.parts[0] in {"docs", "site"} or p.name.upper().startswith("README")
    ):
        return True
    return False


# Literal anchors that MUST appear in a line (case-folded when icase=True) for the
# corresponding regex rule to have any mathematical chance of matching.
_RULE_LITERAL_ANCHORS: dict[str, tuple[str, bool]] = {
    "os_username": ("bo" + "nja", True),
    "personal_email_fragment": ("bo" + "njarney", True),
    "real_full_name": ("bar" + "ney", True),
    "real_surname": ("bar" + "ney", True),
    "non_example_email": ("@", False),
    "win_user_path": ("users\\", True),
    "linux_home_path": ("/" + "ho" + "me/", False),
    "colab_proxy_token": ("colab-runtime-proxy" + "-token=", True),
    "github_oauth_token": ("gh" + "o_", False),
    "github_pat_token": ("gh" + "p_", False),
    "google_api_key": ("AI" + "za", False),
    "openai_proj_key": ("sk-" + "proj-", False),
    "openai_legacy_key": ("sk-", False),
    "aws_access_key": ("AK" + "IA", False),
    "real_first_name_authored": ("jo" + "n", True),
}


def _scan_text_lines(
    source: str,
    rel_posix: str,
    lines: list[str],
    *,
    include_authored_rules: bool,
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    rules = _GENERAL_RULES + (_AUTHORED_ONLY_RULES if include_authored_rules else ())
    has_exemptions = (
        rel_posix in _FILE_SCOPED_REGEX_LINE_PREFIXES or rel_posix in _FILE_SCOPED_LITERALS
    )
    active_rules: list[tuple[str, re.Pattern[str], str, bool]] = []
    full_text = "\n".join(lines)
    full_lower = full_text.lower()
    for rule_name, pattern in rules:
        anchor, icase = _RULE_LITERAL_ANCHORS[rule_name]
        haystack = full_lower if icase else full_text
        if anchor in haystack:
            active_rules.append((rule_name, pattern, anchor, icase))
    if not active_rules:
        return findings

    for lineno, line in enumerate(lines, start=1):
        scannable_line = _apply_file_scoped_exemptions(rel_posix, line) if has_exemptions else line
        line_lower: str | None = None
        for rule_name, pattern, anchor, icase in active_rules:
            if icase:
                if line_lower is None:
                    line_lower = scannable_line.lower()
                if anchor not in line_lower:
                    continue
            else:
                if anchor not in scannable_line:
                    continue
            if pattern.search(scannable_line):
                findings.append(
                    {
                        "source": source,
                        "file": rel_posix,
                        "line": lineno,
                        "rule": rule_name,
                    }
                )
    return findings


def _scan_working_tree(repo_root: Path) -> tuple[int, list[dict[str, Any]]]:
    proc = _run_git(repo_root, "ls-files", "--cached", "--others", "--exclude-standard")
    if proc.returncode != 0:
        raise RuntimeError(f"git ls-files failed ({proc.returncode}): {proc.stderr.strip()}")

    rel_paths = sorted(
        {
            ln.strip().replace("\\", "/")
            for ln in proc.stdout.splitlines()
            if ln.strip()
        }
    )
    findings: list[dict[str, Any]] = []
    scanned_count = 0

    for rel_posix in rel_paths:
        if _is_excluded_relpath(rel_posix):
            continue
        full_path = repo_root / rel_posix
        if not full_path.is_file():
            continue
        try:
            raw_bytes = full_path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw_bytes[:8192]:
            continue
        text = raw_bytes.decode("utf-8", errors="replace")
        scanned_count += 1
        findings.extend(
            _scan_text_lines(
                "working_tree",
                rel_posix,
                text.splitlines(),
                include_authored_rules=_is_authored_file(rel_posix),
            )
        )
    return scanned_count, findings


def _scan_tracked_datasets(repo_root: Path) -> list[dict[str, Any]]:
    proc = _run_git(repo_root, "ls-files", "*.csv", "*.zip")
    if proc.returncode != 0:
        raise RuntimeError(f"git ls-files dataset check failed: {proc.stderr.strip()}")
    findings: list[dict[str, Any]] = []
    for ln in proc.stdout.splitlines():
        rel_posix = ln.strip().replace("\\", "/")
        if rel_posix:
            findings.append(
                {
                    "source": "tracked_dataset",
                    "file": rel_posix,
                    "line": 0,
                    "rule": "tracked_csv_or_zip",
                }
            )
    return findings


def _scan_git_log(repo_root: Path, base_ref: str) -> tuple[bool, list[dict[str, Any]], str | None]:
    ref_check = _run_git(repo_root, "rev-parse", "--verify", "--quiet", base_ref)
    if ref_check.returncode != 0:
        return False, [], f"base ref {base_ref!r} not found"

    count_proc = _run_git(repo_root, "rev-list", "--count", f"{base_ref}..HEAD")
    if count_proc.returncode != 0:
        return False, [], f"git rev-list failed: {count_proc.stderr.strip()}"
    ahead = int((count_proc.stdout.strip() or "0"))
    if ahead == 0:
        return True, [], "0 commits ahead of base-ref"

    log_proc = _run_git(repo_root, "log", "-p", "--no-color", f"{base_ref}..HEAD")
    if log_proc.returncode != 0:
        return False, [], f"git log -p failed: {log_proc.stderr.strip()}"

    findings: list[dict[str, Any]] = []
    current_commit = "unknown"
    current_file = "unknown"
    line_num = 0
    for raw_line in log_proc.stdout.splitlines():
        if raw_line.startswith("commit "):
            current_commit = raw_line.split()[1][:12]
            current_file = "unknown"
            line_num = 0
            continue
        if raw_line.startswith("+++ b/"):
            current_file = raw_line[6:].strip()
            line_num = 0
            continue
        if raw_line.startswith("+++ /dev/null"):
            current_file = "/dev/null"
            continue
        if raw_line.startswith("@@ "):
            m = re.search(r"\+(\d+)", raw_line)
            line_num = int(m.group(1)) if m else 1
            continue
        if raw_line.startswith("+") and not raw_line.startswith("+++ "):
            if current_file != "/dev/null" and not _is_excluded_relpath(current_file):
                new_hits = _scan_text_lines(
                    f"git_log:{current_commit}",
                    current_file,
                    [raw_line[1:]],
                    include_authored_rules=_is_authored_file(current_file),
                )
                for hit in new_hits:
                    hit["line"] = line_num
                findings.extend(new_hits)
            line_num += 1
        elif not raw_line.startswith("-"):
            line_num += 1

    return True, findings, f"scanned {ahead} commit(s) ahead of {base_ref}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scan_repo_hygiene",
        description="Scan repository working tree, tracked datasets, and git log for leaks.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_SCRIPT_REPO_ROOT,
        help="Path to the repository root.",
    )
    parser.add_argument(
        "--base-ref",
        default="main",
        help="Base git ref for scanning git log -p <base-ref>..HEAD.",
    )
    parser.add_argument(
        "--skip-git-log",
        action="store_true",
        help="Skip scanning commits ahead of --base-ref.",
    )
    return parser.parse_args(argv)


def run_scan(repo_root: Path, base_ref: str, skip_git_log: bool) -> dict[str, Any]:
    files_scanned, tree_findings = _scan_working_tree(repo_root)
    dataset_findings = _scan_tracked_datasets(repo_root)
    git_log_scanned = False
    git_log_note = "skipped"
    log_findings: list[dict[str, Any]] = []
    if not skip_git_log:
        git_log_scanned, log_findings, git_log_note = _scan_git_log(repo_root, base_ref)

    all_findings = tree_findings + dataset_findings + log_findings
    return {
        "status": "clean" if not all_findings else "findings",
        "files_scanned": files_scanned,
        "csv_zip_tracked": len(dataset_findings),
        "git_log_scanned": git_log_scanned,
        "git_log_note": git_log_note,
        "finding_count": len(all_findings),
        "findings": all_findings,
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = run_scan(args.repo_root.resolve(), args.base_ref, args.skip_git_log)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["finding_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
