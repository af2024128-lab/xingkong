"""Core workspace inspection, deduplication, and safe file organization logic."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from typing import Any, Iterable, Optional, Sequence

from xingkong.scanner import (
    count_lines,
    format_size,
    iter_files,
    merge_ignores,
    sorted_children,
)

CATEGORY_EXTENSIONS: dict[str, frozenset[str]] = {
    "images": frozenset(
        {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".tiff", ".avif"}
    ),
    "documents": frozenset(
        {
            ".pdf",
            ".doc",
            ".docx",
            ".txt",
            ".md",
            ".rst",
            ".rtf",
            ".odt",
            ".ppt",
            ".pptx",
            ".xls",
            ".xlsx",
            ".epub",
        }
    ),
    "audio": frozenset({".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"}),
    "video": frozenset({".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv"}),
    "archives": frozenset({".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar", ".tgz"}),
    "code": frozenset(
        {
            ".py",
            ".js",
            ".ts",
            ".jsx",
            ".tsx",
            ".go",
            ".rs",
            ".java",
            ".c",
            ".cpp",
            ".h",
            ".hpp",
            ".cs",
            ".rb",
            ".php",
            ".sh",
            ".ps1",
            ".html",
            ".css",
            ".scss",
            ".sql",
        }
    ),
    "data": frozenset(
        {".json", ".yaml", ".yml", ".toml", ".xml", ".csv", ".tsv", ".ini", ".env", ".db", ".sqlite"}
    ),
}

_EXT_TO_CATEGORY: dict[str, str] = {
    ext: category
    for category, extensions in CATEGORY_EXTENSIONS.items()
    for ext in extensions
}

DEFAULT_MANIFEST_NAME = "xingkong-manifest.json"


@dataclass
class ExtensionStat:
    """Aggregated file count, bytes, and text line count for one file extension."""

    extension: str
    files: int = 0
    total_bytes: int = 0
    text_lines: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "extension": self.extension,
            "files": self.files,
            "total_bytes": self.total_bytes,
            "human_size": format_size(self.total_bytes),
            "text_lines": self.text_lines,
        }


@dataclass
class WorkspaceStats:
    """Summary metrics for a scanned directory tree."""

    root: Path
    total_files: int
    total_bytes: int
    total_lines: int
    text_files: int
    binary_files: int
    by_extension: list[ExtensionStat]
    largest_files: list[tuple[str, int]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "total_files": self.total_files,
            "total_bytes": self.total_bytes,
            "human_size": format_size(self.total_bytes),
            "total_lines": self.total_lines,
            "text_files": self.text_files,
            "binary_files": self.binary_files,
            "by_extension": [item.to_dict() for item in self.by_extension],
            "largest_files": [
                {"path": rel_path, "bytes": size, "human_size": format_size(size)}
                for rel_path, size in self.largest_files
            ],
        }


@dataclass
class DuplicateGroup:
    """A set of two or more files sharing identical size and SHA-256 content hash."""

    sha256: str
    size: int
    paths: list[Path]

    @property
    def wasted_bytes(self) -> int:
        return self.size * max(0, len(self.paths) - 1)

    def to_dict(self, relative_to: Optional[Path] = None) -> dict[str, Any]:
        formatted_paths = []
        for path in self.paths:
            if relative_to is not None:
                try:
                    formatted_paths.append(path.relative_to(relative_to).as_posix())
                    continue
                except ValueError:
                    pass
            formatted_paths.append(str(path))
        return {
            "sha256": self.sha256,
            "size": self.size,
            "human_size": format_size(self.size),
            "wasted_bytes": self.wasted_bytes,
            "human_wasted": format_size(self.wasted_bytes),
            "paths": formatted_paths,
        }


@dataclass(frozen=True)
class TidyAction:
    """A single planned or applied file move."""

    source: Path
    destination: Path
    bucket: str

    def to_dict(self) -> dict[str, str]:
        return {
            "source": str(self.source),
            "destination": str(self.destination),
            "bucket": self.bucket,
        }


@dataclass
class TidyReport:
    """Execution outcome for tidy or rollback operations."""

    dry_run: bool
    planned: int
    applied: int
    skipped: int
    errors: list[str] = field(default_factory=list)
    actions: list[TidyAction] = field(default_factory=list)
    manifest_path: Optional[Path] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "planned": self.planned,
            "applied": self.applied,
            "skipped": self.skipped,
            "errors": list(self.errors),
            "manifest_path": str(self.manifest_path) if self.manifest_path else None,
            "actions": [action.to_dict() for action in self.actions],
        }


def render_tree(
    root: Path,
    *,
    max_depth: Optional[int] = None,
    ignore_patterns: Optional[Iterable[str]] = None,
    include_hidden: bool = False,
    show_size: bool = False,
    dirs_only: bool = False,
    ascii_only: bool = False,
) -> str:
    """Render a directory tree as a formatted multi-line string."""
    root = Path(root).resolve()
    if not root.exists():
        raise FileNotFoundError(f"Path does not exist: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"Path is not a directory: {root}")
    if max_depth is not None and max_depth < 0:
        raise ValueError("max_depth must be non-negative")

    patterns = merge_ignores(ignore_patterns)
    branch = "|-- " if ascii_only else "├── "
    last_branch = "\\-- " if ascii_only else "└── "
    vertical = "|   " if ascii_only else "│   "
    spacer = "    "

    header = f"{root.name}/" if root.name else str(root)
    lines: list[str] = [header]
    dir_count = 0
    file_count = 0

    def _visit(current: Path, prefix: str, depth: int) -> None:
        nonlocal dir_count, file_count
        if max_depth is not None and depth > max_depth:
            return

        children = sorted_children(
            current,
            ignore_patterns=patterns,
            include_hidden=include_hidden,
        )
        if dirs_only:
            children = [c for c in children if c.is_dir()]

        total = len(children)
        for index, child in enumerate(children):
            is_last = index == total - 1
            connector = last_branch if is_last else branch
            next_prefix = prefix + (spacer if is_last else vertical)

            try:
                is_dir = child.is_dir()
            except OSError:
                continue

            if is_dir:
                dir_count += 1
                lines.append(f"{prefix}{connector}{child.name}/")
                _visit(child, next_prefix, depth + 1)
            else:
                file_count += 1
                label = child.name
                if show_size:
                    try:
                        size_str = format_size(child.stat().st_size)
                    except OSError:
                        size_str = "?"
                    label = f"{label} ({size_str})"
                lines.append(f"{prefix}{connector}{label}")

    _visit(root, "", 1)

    dir_label = "directory" if dir_count == 1 else "directories"
    file_label = "file" if file_count == 1 else "files"
    lines.append("")
    if dirs_only:
        lines.append(f"{dir_count} {dir_label}")
    else:
        lines.append(f"{dir_count} {dir_label}, {file_count} {file_label}")
    return "\n".join(lines)


def compute_stats(
    root: Path,
    *,
    ignore_patterns: Optional[Iterable[str]] = None,
    include_hidden: bool = False,
    top_n: int = 5,
    count_text_lines: bool = True,
) -> WorkspaceStats:
    """Analyze a directory tree and return file, size, extension, and line statistics."""
    root = Path(root).resolve()
    if top_n < 0:
        raise ValueError("top_n must be non-negative")

    ext_map: dict[str, ExtensionStat] = {}
    file_sizes: list[tuple[str, int]] = []
    total_files = 0
    total_bytes = 0
    total_lines = 0
    text_files = 0
    binary_files = 0

    for file_path in iter_files(
        root,
        ignore_patterns=ignore_patterns,
        include_hidden=include_hidden,
    ):
        try:
            size = file_path.stat().st_size
        except OSError:
            continue

        total_files += 1
        total_bytes += size
        ext = file_path.suffix.lower() or "<no ext>"
        stat = ext_map.get(ext)
        if stat is None:
            stat = ExtensionStat(extension=ext)
            ext_map[ext] = stat

        stat.files += 1
        stat.total_bytes += size

        if count_text_lines:
            lines = count_lines(file_path)
            if lines is None:
                binary_files += 1
            else:
                text_files += 1
                total_lines += lines
                stat.text_lines += lines

        rel_path = file_path.relative_to(root).as_posix()
        file_sizes.append((rel_path, size))

    by_extension = sorted(
        ext_map.values(),
        key=lambda item: (-item.total_bytes, -item.files, item.extension),
    )
    file_sizes.sort(key=lambda item: (-item[1], item[0]))
    largest_files = file_sizes[:top_n] if top_n > 0 else []

    return WorkspaceStats(
        root=root,
        total_files=total_files,
        total_bytes=total_bytes,
        total_lines=total_lines,
        text_files=text_files,
        binary_files=binary_files,
        by_extension=by_extension,
        largest_files=largest_files,
    )


def format_stats(stats: WorkspaceStats, fmt: str = "text") -> str:
    """Format WorkspaceStats as plain text, Markdown table, or JSON."""
    if fmt == "json":
        return json.dumps(stats.to_dict(), indent=2, ensure_ascii=False)

    if fmt == "markdown":
        lines = [
            f"## Workspace Stats: `{stats.root.name or stats.root}`",
            "",
            f"- **Total files:** {stats.total_files}",
            f"- **Total size:** {format_size(stats.total_bytes)}",
            f"- **Text lines:** {stats.total_lines} ({stats.text_files} text, {stats.binary_files} binary)",
            "",
            "| Extension | Files | Size | Lines |",
            "| --- | ---: | ---: | ---: |",
        ]
        for item in stats.by_extension:
            lines.append(
                f"| `{item.extension}` | {item.files} | {format_size(item.total_bytes)} | {item.text_lines} |"
            )
        if stats.largest_files:
            lines.extend(["", "### Largest Files", ""])
            for rel_path, size in stats.largest_files:
                lines.append(f"- `{rel_path}` ({format_size(size)})")
        return "\n".join(lines)

    if fmt == "text":
        lines = [
            f"Root:        {stats.root}",
            f"Total files: {stats.total_files}",
            f"Total size:  {format_size(stats.total_bytes)}",
            f"Text lines:  {stats.total_lines} ({stats.text_files} text, {stats.binary_files} binary)",
        ]
        if stats.by_extension:
            lines.append("")
            lines.append("By Extension:")
            lines.append(f"  {'Extension':<14} {'Files':>7} {'Size':>11} {'Lines':>10}")
            lines.append(f"  {'-' * 14} {'-' * 7} {'-' * 11} {'-' * 10}")
            for item in stats.by_extension:
                lines.append(
                    f"  {item.extension:<14} {item.files:>7} {format_size(item.total_bytes):>11} {item.text_lines:>10}"
                )
        if stats.largest_files:
            lines.append("")
            lines.append("Largest Files:")
            for rel_path, size in stats.largest_files:
                lines.append(f"  {format_size(size):>10}  {rel_path}")
        return "\n".join(lines)

    raise ValueError(f"Unsupported format: {fmt}")


def _sha256_file(path: Path, chunk_size: int = 65536) -> Optional[str]:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def find_duplicates(
    root: Path,
    *,
    ignore_patterns: Optional[Iterable[str]] = None,
    include_hidden: bool = False,
    min_size: int = 1,
    chunk_size: int = 65536,
) -> list[DuplicateGroup]:
    """Find exact duplicate files using two-pass size grouping + SHA-256 hashing."""
    root = Path(root).resolve()
    if min_size < 0:
        raise ValueError("min_size must be non-negative")

    by_size: dict[int, list[Path]] = defaultdict(list)
    for file_path in iter_files(
        root,
        ignore_patterns=ignore_patterns,
        include_hidden=include_hidden,
    ):
        try:
            size = file_path.stat().st_size
        except OSError:
            continue
        if size >= min_size:
            by_size[size].append(file_path)

    groups: list[DuplicateGroup] = []
    for size, candidates in by_size.items():
        if len(candidates) < 2:
            continue
        by_hash: dict[str, list[Path]] = defaultdict(list)
        for path in candidates:
            digest = _sha256_file(path, chunk_size=chunk_size)
            if digest is not None:
                by_hash[digest].append(path)
        for digest, paths in by_hash.items():
            if len(paths) >= 2:
                groups.append(
                    DuplicateGroup(
                        sha256=digest,
                        size=size,
                        paths=sorted(paths, key=lambda p: p.as_posix()),
                    )
                )

    groups.sort(key=lambda g: (-g.wasted_bytes, -g.size, g.sha256))
    return groups


def format_duplicates(
    groups: Sequence[DuplicateGroup],
    *,
    root: Optional[Path] = None,
    fmt: str = "text",
) -> str:
    """Format duplicate file groups as plain text or JSON."""
    if fmt == "json":
        payload = {
            "duplicate_groups": len(groups),
            "total_wasted_bytes": sum(g.wasted_bytes for g in groups),
            "human_total_wasted": format_size(sum(g.wasted_bytes for g in groups)),
            "groups": [g.to_dict(relative_to=root) for g in groups],
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)

    if fmt == "text":
        if not groups:
            return "No duplicate files found."
        total_wasted = sum(g.wasted_bytes for g in groups)
        lines = [
            f"Found {len(groups)} duplicate group(s), reclaimable space: {format_size(total_wasted)}"
        ]
        for idx, group in enumerate(groups, start=1):
            lines.append("")
            lines.append(
                f"[{idx}] {format_size(group.size)} x {len(group.paths)} "
                f"(wasted {format_size(group.wasted_bytes)}) sha256:{group.sha256[:12]}"
            )
            for path in group.paths:
                display = str(path)
                if root is not None:
                    try:
                        display = path.relative_to(root).as_posix()
                    except ValueError:
                        pass
                lines.append(f"    - {display}")
        return "\n".join(lines)

    raise ValueError(f"Unsupported format: {fmt}")


def _bucket_for_file(path: Path, mode: str) -> str:
    if mode == "category":
        return _EXT_TO_CATEGORY.get(path.suffix.lower(), "other")
    if mode == "extension":
        ext = path.suffix.lower().lstrip(".")
        return ext if ext else "no_extension"
    if mode == "date":
        mtime = path.stat().st_mtime
        dt = datetime.fromtimestamp(mtime, tz=timezone.utc)
        return dt.strftime("%Y-%m")
    raise ValueError(f"Unsupported tidy mode: {mode!r}. Expected 'category', 'extension', or 'date'.")


def _unique_destination(target_dir: Path, filename: str, reserved: set[Path]) -> Path:
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    candidate = target_dir / filename
    counter = 1
    while candidate.exists() or candidate.resolve() in reserved:
        candidate = target_dir / f"{stem}_{counter}{suffix}"
        counter += 1
    reserved.add(candidate.resolve())
    return candidate


def plan_tidy(
    root: Path,
    *,
    mode: str = "category",
    recursive: bool = False,
    ignore_patterns: Optional[Iterable[str]] = None,
    include_hidden: bool = False,
    manifest_name: str = DEFAULT_MANIFEST_NAME,
) -> list[TidyAction]:
    """Compute a collision-safe file organization plan without modifying disk."""
    root = Path(root).resolve()
    if mode not in ("category", "extension", "date"):
        raise ValueError(f"Unsupported tidy mode: {mode!r}")

    max_depth = None if recursive else 1
    actions: list[TidyAction] = []
    reserved: set[Path] = set()

    for file_path in iter_files(
        root,
        ignore_patterns=ignore_patterns,
        include_hidden=include_hidden,
        max_depth=max_depth,
    ):
        if file_path.name == manifest_name:
            continue

        try:
            bucket = _bucket_for_file(file_path, mode)
        except OSError:
            continue

        target_dir = root / bucket
        if file_path.parent.resolve() == target_dir.resolve():
            continue

        destination = _unique_destination(target_dir, file_path.name, reserved)
        actions.append(TidyAction(source=file_path, destination=destination, bucket=bucket))

    return actions


def apply_tidy(
    actions: Sequence[TidyAction],
    *,
    dry_run: bool = True,
    manifest_path: Optional[Path] = None,
) -> TidyReport:
    """Execute a planned list of TidyActions and optionally write a rollback manifest."""
    if dry_run:
        return TidyReport(
            dry_run=True,
            planned=len(actions),
            applied=0,
            skipped=0,
            actions=list(actions),
        )

    applied_actions: list[TidyAction] = []
    errors: list[str] = []
    skipped = 0

    for action in actions:
        if not action.source.exists():
            skipped += 1
            errors.append(f"Source missing: {action.source}")
            continue
        if action.destination.exists():
            skipped += 1
            errors.append(f"Destination already exists: {action.destination}")
            continue
        try:
            action.destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(action.source), str(action.destination))
            applied_actions.append(action)
        except OSError as exc:
            skipped += 1
            errors.append(f"Failed moving {action.source} -> {action.destination}: {exc}")

    written_manifest: Optional[Path] = None
    if manifest_path is not None and applied_actions:
        resolved_manifest = Path(manifest_path).resolve()
        resolved_manifest.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "moves": [action.to_dict() for action in applied_actions],
        }
        resolved_manifest.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        written_manifest = resolved_manifest

    return TidyReport(
        dry_run=False,
        planned=len(actions),
        applied=len(applied_actions),
        skipped=skipped,
        errors=errors,
        actions=applied_actions,
        manifest_path=written_manifest,
    )


def rollback_tidy(manifest_path: Path, *, dry_run: bool = False) -> TidyReport:
    """Restore files moved by a previous ``apply_tidy`` run using its JSON manifest."""
    resolved_manifest = Path(manifest_path).resolve()
    if not resolved_manifest.exists():
        raise FileNotFoundError(f"Manifest file not found: {resolved_manifest}")

    raw = json.loads(resolved_manifest.read_text(encoding="utf-8"))
    moves = raw.get("moves")
    if not isinstance(moves, list):
        raise ValueError("Invalid manifest format: expected 'moves' list")

    planned_actions = [
        TidyAction(
            source=Path(item["destination"]),
            destination=Path(item["source"]),
            bucket=str(item.get("bucket", "rollback")),
        )
        for item in reversed(moves)
    ]

    if dry_run:
        return TidyReport(
            dry_run=True,
            planned=len(planned_actions),
            applied=0,
            skipped=0,
            actions=planned_actions,
            manifest_path=resolved_manifest,
        )

    restored: list[TidyAction] = []
    errors: list[str] = []
    skipped = 0

    for action in planned_actions:
        if not action.source.exists():
            skipped += 1
            errors.append(f"Moved file missing: {action.source}")
            continue
        if action.destination.exists():
            skipped += 1
            errors.append(f"Refusing to overwrite existing file: {action.destination}")
            continue
        try:
            action.destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(action.source), str(action.destination))
            restored.append(action)
        except OSError as exc:
            skipped += 1
            errors.append(f"Failed restoring {action.source} -> {action.destination}: {exc}")

    return TidyReport(
        dry_run=False,
        planned=len(planned_actions),
        applied=len(restored),
        skipped=skipped,
        errors=errors,
        actions=restored,
        manifest_path=resolved_manifest,
    )
