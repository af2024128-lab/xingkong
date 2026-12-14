"""Filesystem scanning, filtering, and inspection helpers."""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Iterable, Iterator, Optional

DEFAULT_IGNORES: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "node_modules",
        ".venv",
        "venv",
        ".tox",
        "dist",
        "build",
        "*.egg-info",
    }
)


def merge_ignores(extra_patterns: Optional[Iterable[str]] = None) -> tuple[str, ...]:
    """Return default ignore patterns combined with any user-provided patterns."""
    patterns = set(DEFAULT_IGNORES)
    if extra_patterns:
        for pattern in extra_patterns:
            cleaned = pattern.strip()
            if cleaned:
                patterns.add(cleaned)
    return tuple(sorted(patterns))


def should_ignore(
    name: str,
    ignore_patterns: Iterable[str],
    *,
    include_hidden: bool = False,
) -> bool:
    """Return True if a file or directory name should be excluded from traversal."""
    if not include_hidden and name.startswith("."):
        return True
    return any(fnmatch.fnmatch(name, pattern) for pattern in ignore_patterns)


def sorted_children(
    directory: Path,
    *,
    ignore_patterns: Iterable[str],
    include_hidden: bool = False,
) -> list[Path]:
    """Return sorted, filtered direct children of a directory (dirs first, then files)."""
    entries: list[Path] = []
    try:
        raw_entries = list(directory.iterdir())
    except OSError:
        return entries

    for entry in raw_entries:
        if entry.is_symlink():
            continue
        if should_ignore(entry.name, ignore_patterns, include_hidden=include_hidden):
            continue
        entries.append(entry)

    def _sort_key(path: Path) -> tuple[int, str, str]:
        try:
            is_dir = path.is_dir()
        except OSError:
            is_dir = False
        return (0 if is_dir else 1, path.name.lower(), path.name)

    entries.sort(key=_sort_key)
    return entries


def iter_files(
    root: Path,
    *,
    ignore_patterns: Optional[Iterable[str]] = None,
    include_hidden: bool = False,
    max_depth: Optional[int] = None,
) -> Iterator[Path]:
    """Yield regular files under *root* in deterministic order, skipping symlinks."""
    root = Path(root)
    if not root.exists():
        raise FileNotFoundError(f"Path does not exist: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"Path is not a directory: {root}")

    patterns = merge_ignores(ignore_patterns)

    def _walk(current: Path, depth: int) -> Iterator[Path]:
        for child in sorted_children(
            current,
            ignore_patterns=patterns,
            include_hidden=include_hidden,
        ):
            try:
                is_dir = child.is_dir()
                is_file = child.is_file()
            except OSError:
                continue

            if is_dir:
                if max_depth is None or depth < max_depth:
                    yield from _walk(child, depth + 1)
            elif is_file:
                yield child

    yield from _walk(root, 1)


def format_size(num_bytes: int) -> str:
    """Format a byte count into a human-readable string."""
    if num_bytes < 0:
        raise ValueError("num_bytes must be non-negative")
    units = ("B", "KB", "MB", "GB", "TB", "PB")
    value = float(num_bytes)
    for idx, unit in enumerate(units):
        if value < 1024.0 or idx == len(units) - 1:
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{num_bytes} B"


def is_probably_binary(path: Path, sample_size: int = 8192) -> bool:
    """Heuristically detect whether a file is binary by checking for NUL bytes."""
    try:
        with path.open("rb") as handle:
            chunk = handle.read(sample_size)
    except OSError:
        return True
    return b"\x00" in chunk


def count_lines(path: Path, chunk_size: int = 65536) -> Optional[int]:
    """Count lines in a text file, or return None if the file appears to be binary."""
    try:
        with path.open("rb") as handle:
            first_chunk = handle.read(chunk_size)
            if not first_chunk:
                return 0
            if b"\x00" in first_chunk[:8192]:
                return None

            newline_count = first_chunk.count(b"\n")
            last_byte = first_chunk[-1:]
            while True:
                chunk = handle.read(chunk_size)
                if not chunk:
                    break
                newline_count += chunk.count(b"\n")
                last_byte = chunk[-1:]
    except OSError:
        return None

    return newline_count if last_byte == b"\n" else newline_count + 1
