"""Stat-keyed in-memory cache for immutable local UCI CSV reads (Python stdlib-only).

Eliminates repeated 30 MB / 141k-row CSV disk parses and SHA-256 recomputations
within the same Python process while automatically invalidating if the file's
resolved path, size, or mtime_ns changes.
"""

from __future__ import annotations

import collections
import csv
import functools
import hashlib
from pathlib import Path
from types import MappingProxyType
from typing import Mapping


def _file_stat_key(path: Path) -> tuple[str, int, int]:
    resolved = path.resolve()
    st = resolved.stat()
    return (str(resolved), int(st.st_mtime_ns), int(st.st_size))


@functools.lru_cache(maxsize=16)
def _cached_sha256_by_stat(resolved_str: str, mtime_ns: int, size: int) -> str:
    del mtime_ns, size
    h = hashlib.sha256()
    with Path(resolved_str).open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@functools.lru_cache(maxsize=8)
def _cached_rows_by_incident(
    resolved_str: str,
    mtime_ns: int,
    size: int,
    skip_empty_number: bool,
) -> Mapping[str, tuple[Mapping[str, str], ...]]:
    del mtime_ns, size
    grouped: dict[str, list[Mapping[str, str]]] = collections.defaultdict(list)
    with Path(resolved_str).open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            num = str(row.get("number") or "").strip()
            if skip_empty_number and not num:
                continue
            grouped[num].append(MappingProxyType(row))
    frozen: dict[str, tuple[Mapping[str, str], ...]] = {
        k: tuple(v) for k, v in grouped.items()
    }
    return MappingProxyType(frozen)


def cached_file_sha256(path: Path) -> str:
    """Return SHA-256 hex digest of ``path``, cached by (resolved_path, mtime_ns, size)."""
    return _cached_sha256_by_stat(*_file_stat_key(Path(path)))


def load_uci_rows_by_incident(
    csv_path: Path,
    *,
    skip_empty_number: bool = True,
) -> Mapping[str, tuple[Mapping[str, str], ...]]:
    """Load CSV rows grouped by incident ``number`` into an immutable stat-keyed cache."""
    resolved_str, mtime_ns, size = _file_stat_key(Path(csv_path))
    return _cached_rows_by_incident(resolved_str, mtime_ns, size, skip_empty_number)


def clear_uci_csv_cache() -> None:
    """Clear both SHA-256 and parsed-row caches (for tests)."""
    _cached_sha256_by_stat.cache_clear()
    _cached_rows_by_incident.cache_clear()
