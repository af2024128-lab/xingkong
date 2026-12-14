"""Unit and CLI integration tests for xingkong."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from xingkong.cli import main
from xingkong.core import (
    apply_tidy,
    compute_stats,
    find_duplicates,
    format_duplicates,
    format_stats,
    plan_tidy,
    render_tree,
    rollback_tidy,
)
from xingkong.scanner import count_lines, format_size, is_probably_binary, iter_files, should_ignore


class ScannerTests(unittest.TestCase):
    def test_format_size(self) -> None:
        self.assertEqual(format_size(0), "0 B")
        self.assertEqual(format_size(512), "512 B")
        self.assertEqual(format_size(1024), "1.0 KB")
        self.assertEqual(format_size(1536), "1.5 KB")
        self.assertEqual(format_size(1024 * 1024), "1.0 MB")
        with self.assertRaises(ValueError):
            format_size(-1)

    def test_should_ignore(self) -> None:
        self.assertTrue(should_ignore(".env", (), include_hidden=False))
        self.assertFalse(should_ignore(".env", (), include_hidden=True))
        self.assertTrue(should_ignore("demo.log", ("*.log",), include_hidden=True))
        self.assertFalse(should_ignore("demo.py", ("*.log",), include_hidden=False))

    def test_binary_detection_and_line_counting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            empty = root / "empty.txt"
            empty.write_bytes(b"")
            one_line = root / "one.txt"
            one_line.write_text("hello", encoding="utf-8")
            two_lines = root / "two.txt"
            two_lines.write_text("a\nb\n", encoding="utf-8")
            binary = root / "blob.bin"
            binary.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00")

            self.assertFalse(is_probably_binary(empty))
            self.assertFalse(is_probably_binary(one_line))
            self.assertTrue(is_probably_binary(binary))

            self.assertEqual(count_lines(empty), 0)
            self.assertEqual(count_lines(one_line), 1)
            self.assertEqual(count_lines(two_lines), 2)
            self.assertIsNone(count_lines(binary))

    def test_iter_files_respects_depth_and_hidden(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "a.txt").write_text("a", encoding="utf-8")
            (root / ".secret").write_text("hidden", encoding="utf-8")
            (root / "sub").mkdir()
            (root / "sub" / "b.txt").write_text("b", encoding="utf-8")
            (root / "__pycache__").mkdir()
            (root / "__pycache__" / "skip.pyc").write_bytes(b"\x00")

            top_only = [p.name for p in iter_files(root, max_depth=1)]
            self.assertEqual(top_only, ["a.txt"])

            all_visible = [p.relative_to(root).as_posix() for p in iter_files(root)]
            self.assertEqual(all_visible, ["sub/b.txt", "a.txt"])

            with_hidden = [
                p.relative_to(root).as_posix() for p in iter_files(root, include_hidden=True)
            ]
            self.assertIn(".secret", with_hidden)
            self.assertNotIn("__pycache__/skip.pyc", with_hidden)


class CoreTests(unittest.TestCase):
    def test_render_tree_unicode_ascii_and_depth(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
            (root / "README.md").write_text("# Demo\n", encoding="utf-8")

            tree = render_tree(root, show_size=True)
            self.assertIn("├── src/", tree)
            self.assertIn("└── app.py (", tree)
            self.assertIn("1 directory, 2 files", tree)

            ascii_tree = render_tree(root, ascii_only=True, max_depth=1)
            self.assertIn("|-- src/", ascii_tree)
            self.assertIn("\\-- README.md", ascii_tree)
            self.assertNotIn("app.py", ascii_tree)

            dirs_tree = render_tree(root, dirs_only=True)
            self.assertIn("src/", dirs_tree)
            self.assertNotIn("README.md", dirs_tree)

    def test_compute_and_format_stats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "main.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
            (root / "notes.md").write_text("# Title\nBody", encoding="utf-8")
            (root / "img.bin").write_bytes(b"\x00\x01\x02\x03")

            stats = compute_stats(root, top_n=2)
            self.assertEqual(stats.total_files, 3)
            self.assertEqual(stats.text_files, 2)
            self.assertEqual(stats.binary_files, 1)
            self.assertEqual(stats.total_lines, 4)
            self.assertEqual(len(stats.largest_files), 2)

            md = format_stats(stats, fmt="markdown")
            self.assertIn("| Extension | Files | Size | Lines |", md)
            self.assertIn("`.py`", md)

            parsed = json.loads(format_stats(stats, fmt="json"))
            self.assertEqual(parsed["total_files"], 3)
            self.assertEqual(parsed["total_lines"], 4)

    def test_find_duplicates_distinguishes_same_size_different_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "sub").mkdir()
            (root / "a.txt").write_text("identical-payload", encoding="utf-8")
            (root / "sub" / "a_copy.txt").write_text("identical-payload", encoding="utf-8")
            (root / "b.txt").write_text("different-payload", encoding="utf-8")
            (root / "tiny.txt").write_text("", encoding="utf-8")
            (root / "tiny2.txt").write_text("", encoding="utf-8")

            groups = find_duplicates(root, min_size=1)
            self.assertEqual(len(groups), 1)
            self.assertEqual(len(groups[0].paths), 2)
            self.assertEqual(groups[0].size, len("identical-payload"))
            self.assertEqual(groups[0].wasted_bytes, len("identical-payload"))

            text_report = format_duplicates(groups, root=root, fmt="text")
            self.assertIn("Found 1 duplicate group(s)", text_report)
            self.assertIn("a.txt", text_report)
            self.assertIn("sub/a_copy.txt", text_report)

    def test_tidy_plan_apply_collision_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "photo.png").write_bytes(b"png1")
            (root / "sub").mkdir()
            (root / "sub" / "photo.png").write_bytes(b"png2")
            (root / "script.py").write_text("print(1)\n", encoding="utf-8")

            actions = plan_tidy(root, mode="category", recursive=True)
            self.assertEqual(len(actions), 3)
            destinations = {a.destination.relative_to(root).as_posix() for a in actions}
            self.assertEqual(
                destinations,
                {"images/photo.png", "images/photo_1.png", "code/script.py"},
            )

            # Dry run leaves filesystem unchanged.
            dry_report = apply_tidy(actions, dry_run=True)
            self.assertTrue(dry_report.dry_run)
            self.assertEqual(dry_report.planned, 3)
            self.assertEqual(dry_report.applied, 0)
            self.assertTrue((root / "photo.png").exists())

            # Apply moves files and writes rollback manifest.
            manifest = root / "xingkong-manifest.json"
            applied_report = apply_tidy(actions, dry_run=False, manifest_path=manifest)
            self.assertEqual(applied_report.applied, 3)
            self.assertEqual(applied_report.errors, [])
            self.assertTrue(manifest.exists())
            self.assertFalse((root / "photo.png").exists())
            self.assertTrue((root / "images" / "photo.png").exists())
            self.assertTrue((root / "images" / "photo_1.png").exists())
            self.assertTrue((root / "code" / "script.py").exists())

            # Rollback restores all files cleanly.
            rb_report = rollback_tidy(manifest, dry_run=False)
            self.assertEqual(rb_report.applied, 3)
            self.assertEqual(rb_report.errors, [])
            self.assertTrue((root / "photo.png").exists())
            self.assertTrue((root / "sub" / "photo.png").exists())
            self.assertTrue((root / "script.py").exists())

    def test_tidy_date_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            target = root / "report.txt"
            target.write_text("hello", encoding="utf-8")
            ts = datetime(2025, 3, 15, 12, 0, tzinfo=timezone.utc).timestamp()
            os.utime(target, (ts, ts))

            actions = plan_tidy(root, mode="date")
            self.assertEqual(len(actions), 1)
            self.assertEqual(actions[0].bucket, "2025-03")
            self.assertEqual(actions[0].destination, (root / "2025-03" / "report.txt").resolve())

    def test_rollback_refuses_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            orig = root / "doc.md"
            orig.write_text("v1", encoding="utf-8")
            manifest = root / "xingkong-manifest.json"

            actions = plan_tidy(root, mode="category")
            apply_tidy(actions, dry_run=False, manifest_path=manifest)
            # Create conflicting file at original location.
            orig.write_text("new-content", encoding="utf-8")

            rb_report = rollback_tidy(manifest, dry_run=False)
            self.assertEqual(rb_report.applied, 0)
            self.assertEqual(rb_report.skipped, 1)
            self.assertEqual(len(rb_report.errors), 1)
            self.assertEqual(orig.read_text(encoding="utf-8"), "new-content")


class CliTests(unittest.TestCase):
    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            code = main(argv)
        return code, stdout_buf.getvalue(), stderr_buf.getvalue()

    def test_cli_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "a.py").write_text("print('a')\n", encoding="utf-8")
            (root / "b.py").write_text("print('a')\n", encoding="utf-8")
            (root / "notes.txt").write_text("hello\n", encoding="utf-8")

            code, out, err = self._run_cli(["tree", str(root), "--ascii"])
            self.assertEqual(code, 0, err)
            self.assertIn("a.py", out)

            code, out, err = self._run_cli(["stats", str(root), "--format", "json"])
            self.assertEqual(code, 0, err)
            stats_json = json.loads(out)
            self.assertEqual(stats_json["total_files"], 3)

            code, out, err = self._run_cli(["dedup", str(root), "--format", "json"])
            self.assertEqual(code, 0, err)
            dedup_json = json.loads(out)
            self.assertEqual(dedup_json["duplicate_groups"], 1)

            # Dry-run tidy followed by --apply and rollback.
            code, out, err = self._run_cli(["tidy", str(root), "--mode", "extension"])
            self.assertEqual(code, 0, err)
            self.assertIn("[DRY RUN]", out)
            self.assertTrue((root / "a.py").exists())

            manifest = root / "undo.json"
            code, out, err = self._run_cli(
                ["tidy", str(root), "--mode", "extension", "--apply", "--manifest", str(manifest)]
            )
            self.assertEqual(code, 0, err)
            self.assertIn("[APPLIED]", out)
            self.assertTrue((root / "py" / "a.py").exists())
            self.assertTrue(manifest.exists())

            code, out, err = self._run_cli(["rollback", str(manifest)])
            self.assertEqual(code, 0, err)
            self.assertTrue((root / "a.py").exists())
            self.assertTrue((root / "notes.txt").exists())

    def test_cli_nonexistent_path_returns_error(self) -> None:
        code, _out, err = self._run_cli(["tree", "nonexistent_path_xingkong_test"])
        self.assertEqual(code, 1)
        self.assertIn("xingkong: error:", err)


if __name__ == "__main__":
    unittest.main()
