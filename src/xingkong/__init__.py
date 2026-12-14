"""xingkong: Zero-dependency Python toolkit for workspace inspection and file utilities."""

from __future__ import annotations

from xingkong.core import (
    DuplicateGroup,
    ExtensionStat,
    TidyAction,
    TidyReport,
    WorkspaceStats,
    apply_tidy,
    compute_stats,
    find_duplicates,
    format_duplicates,
    format_stats,
    plan_tidy,
    render_tree,
    rollback_tidy,
)
from xingkong.scanner import DEFAULT_IGNORES, format_size, iter_files

__all__ = [
    "__version__",
    "DEFAULT_IGNORES",
    "DuplicateGroup",
    "ExtensionStat",
    "TidyAction",
    "TidyReport",
    "WorkspaceStats",
    "apply_tidy",
    "compute_stats",
    "find_duplicates",
    "format_duplicates",
    "format_size",
    "format_stats",
    "iter_files",
    "plan_tidy",
    "render_tree",
    "rollback_tidy",
]

__version__ = "0.1.0"
