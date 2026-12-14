"""Command-line interface for xingkong."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Optional, Sequence

from xingkong import __version__
from xingkong.core import (
    DEFAULT_MANIFEST_NAME,
    apply_tidy,
    compute_stats,
    find_duplicates,
    format_duplicates,
    format_stats,
    plan_tidy,
    render_tree,
    rollback_tidy,
)


def _add_common_scan_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Target directory to inspect (default: current directory).",
    )
    parser.add_argument(
        "-a",
        "--all",
        action="store_true",
        dest="include_hidden",
        help="Include hidden files and directories (dot-prefixed).",
    )
    parser.add_argument(
        "--ignore",
        action="append",
        default=[],
        metavar="PATTERN",
        help="Additional glob pattern to ignore (can be repeated).",
    )


def build_parser() -> argparse.ArgumentParser:
    """Create and configure the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="xingkong",
        description=(
            "Zero-dependency CLI toolkit for directory trees, workspace statistics, "
            "SHA-256 duplicate detection, and reversible batch file organization."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # tree
    tree_parser = subparsers.add_parser("tree", help="Print a clean directory tree.")
    _add_common_scan_args(tree_parser)
    tree_parser.add_argument(
        "-d",
        "--max-depth",
        type=int,
        default=None,
        help="Maximum directory depth to display.",
    )
    tree_parser.add_argument(
        "--size",
        action="store_true",
        dest="show_size",
        help="Show human-readable file sizes.",
    )
    tree_parser.add_argument(
        "--dirs-only",
        action="store_true",
        help="Display directories only.",
    )
    tree_parser.add_argument(
        "--ascii",
        action="store_true",
        dest="ascii_only",
        help="Use plain ASCII tree connectors instead of Unicode box-drawing characters.",
    )

    # stats
    stats_parser = subparsers.add_parser("stats", help="Show file, size, and line statistics.")
    _add_common_scan_args(stats_parser)
    stats_parser.add_argument(
        "-f",
        "--format",
        choices=("text", "markdown", "json"),
        default="text",
        help="Output format (default: text).",
    )
    stats_parser.add_argument(
        "--top",
        type=int,
        default=5,
        help="Number of largest files to list (default: 5).",
    )
    stats_parser.add_argument(
        "--no-lines",
        action="store_true",
        help="Skip counting text file lines for faster scans.",
    )

    # dedup
    dedup_parser = subparsers.add_parser(
        "dedup",
        help="Find exact duplicate files using size grouping and SHA-256 hashing.",
    )
    _add_common_scan_args(dedup_parser)
    dedup_parser.add_argument(
        "--min-size",
        type=int,
        default=1,
        help="Minimum file size in bytes to consider (default: 1).",
    )
    dedup_parser.add_argument(
        "-f",
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # tidy
    tidy_parser = subparsers.add_parser(
        "tidy",
        help="Organize files into subfolders (dry-run preview unless --apply is passed).",
    )
    _add_common_scan_args(tidy_parser)
    tidy_parser.add_argument(
        "-m",
        "--mode",
        choices=("category", "extension", "date"),
        default="category",
        help="Grouping strategy (default: category).",
    )
    tidy_parser.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="Include files in subdirectories.",
    )
    tidy_parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply planned moves to disk (without this flag, only prints a dry-run preview).",
    )
    tidy_parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help=(
            f"Path to save rollback manifest JSON when --apply is used "
            f"(default: <target>/{DEFAULT_MANIFEST_NAME})."
        ),
    )
    tidy_parser.add_argument(
        "-f",
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # rollback
    rollback_parser = subparsers.add_parser(
        "rollback",
        help="Undo a previous `xingkong tidy --apply` run using its manifest file.",
    )
    rollback_parser.add_argument(
        "manifest",
        type=Path,
        help="Path to the JSON manifest created by `xingkong tidy --apply`.",
    )
    rollback_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview files that would be restored without moving anything.",
    )
    rollback_parser.add_argument(
        "-f",
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    return parser


def _print_tidy_report(report_dict: dict[str, object], *, root: Optional[Path], fmt: str) -> None:
    if fmt == "json":
        print(json.dumps(report_dict, indent=2, ensure_ascii=False))
        return

    mode_label = "DRY RUN" if report_dict["dry_run"] else "APPLIED"
    actions = report_dict["actions"]
    assert isinstance(actions, list)
    print(
        f"[{mode_label}] planned={report_dict['planned']} "
        f"applied={report_dict['applied']} skipped={report_dict['skipped']}"
    )
    for item in actions:
        src = Path(item["source"])
        dst = Path(item["destination"])
        if root is not None:
            try:
                src_label = src.relative_to(root).as_posix()
            except ValueError:
                src_label = str(src)
            try:
                dst_label = dst.relative_to(root).as_posix()
            except ValueError:
                dst_label = str(dst)
        else:
            src_label = str(src)
            dst_label = str(dst)
        print(f"  {src_label} -> {dst_label}")

    if report_dict.get("manifest_path"):
        print(f"Manifest saved: {report_dict['manifest_path']}")
    errors = report_dict["errors"]
    assert isinstance(errors, list)
    for error in errors:
        print(f"Error: {error}", file=sys.stderr)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the xingkong CLI and return a POSIX exit status code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "tree":
            output = render_tree(
                Path(args.path),
                max_depth=args.max_depth,
                ignore_patterns=args.ignore,
                include_hidden=args.include_hidden,
                show_size=args.show_size,
                dirs_only=args.dirs_only,
                ascii_only=args.ascii_only,
            )
            print(output)
            return 0

        if args.command == "stats":
            stats = compute_stats(
                Path(args.path),
                ignore_patterns=args.ignore,
                include_hidden=args.include_hidden,
                top_n=args.top,
                count_text_lines=not args.no_lines,
            )
            print(format_stats(stats, fmt=args.format))
            return 0

        if args.command == "dedup":
            root = Path(args.path).resolve()
            groups = find_duplicates(
                root,
                ignore_patterns=args.ignore,
                include_hidden=args.include_hidden,
                min_size=args.min_size,
            )
            print(format_duplicates(groups, root=root, fmt=args.format))
            return 0

        if args.command == "tidy":
            root = Path(args.path).resolve()
            manifest_path = (
                args.manifest if args.manifest is not None else root / DEFAULT_MANIFEST_NAME
            )
            actions = plan_tidy(
                root,
                mode=args.mode,
                recursive=args.recursive,
                ignore_patterns=args.ignore,
                include_hidden=args.include_hidden,
                manifest_name=manifest_path.name,
            )
            report = apply_tidy(
                actions,
                dry_run=not args.apply,
                manifest_path=manifest_path if args.apply else None,
            )
            _print_tidy_report(report.to_dict(), root=root, fmt=args.format)
            return 1 if report.errors else 0

        if args.command == "rollback":
            report = rollback_tidy(args.manifest, dry_run=args.dry_run)
            _print_tidy_report(report.to_dict(), root=None, fmt=args.format)
            return 1 if report.errors else 0

    except (FileNotFoundError, NotADirectoryError, ValueError, json.JSONDecodeError) as exc:
        print(f"xingkong: error: {exc}", file=sys.stderr)
        return 1

    return 0
