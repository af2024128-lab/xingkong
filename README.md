# xingkong (星空)

[![CI](https://github.com/af2024128-lab/xingkong/actions/workflows/ci.yml/badge.svg)](https://github.com/af2024128-lab/xingkong/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A lightweight, **zero-dependency** Python CLI toolkit and library for workspace inspection, exact SHA-256 duplicate file detection, and safe, reversible batch file organization.

一个轻量级、**零第三方依赖**的 Python 命令行工具与标准库封装，用于目录树展示、代码库/工作区统计、基于 SHA-256 的精确重复文件排查，以及支持预览与一键回滚的文件整理。

---

## Features / 核心功能

- **`xingkong tree`** — Print clean Unicode or ASCII directory trees with depth limits, file sizes, directory-only mode, and smart default ignores (`.git`, `__pycache__`, `node_modules`, `.venv`, etc.).
- **`xingkong stats`** — Analyze file counts, disk usage, binary vs. text files, line counts by extension, and top largest files. Exports to **plain text**, **Markdown**, or **JSON**.
- **`xingkong dedup`** — Fast two-pass duplicate finder (exact byte-size grouping followed by streaming 64 KB SHA-256 verification) to measure reclaimable space with zero false positives.
- **`xingkong tidy` & `xingkong rollback`** — Organize cluttered directories by **category**, **extension**, or **modification date (`YYYY-MM`)**. Runs in **safe dry-run mode by default**, automatically resolves filename collisions, and writes a JSON manifest so any `--apply` run can be cleanly undone via `xingkong rollback`.
- **Zero runtime dependencies** — Built exclusively on the Python 3.10+ standard library; works identically on Windows, macOS, and Linux.

---

## Installation / 安装

```bash
git clone https://github.com/af2024128-lab/xingkong.git
cd xingkong
pip install -e .
```

Or run directly without installing via `PYTHONPATH=src python -m xingkong`.

---

## Quick Start / 快速上手

### 1. Directory Tree (`tree`)

```bash
xingkong tree . --max-depth 2 --size
xingkong tree . --ascii --dirs-only
xingkong tree . --ignore "*.log" --ignore "tmp*"
```

### 2. Workspace Statistics (`stats`)

```bash
xingkong stats .
xingkong stats . --format markdown --top 10
xingkong stats . --format json
```

### 3. Duplicate File Detection (`dedup`)

```bash
xingkong dedup ./downloads
xingkong dedup ./downloads --min-size 1024 --format json
```

### 4. Safe File Organization & Rollback (`tidy` / `rollback`)

```bash
# Preview changes safely (dry-run by default; nothing is moved)
xingkong tidy ./downloads --mode category

# Apply moves and record an undo manifest
xingkong tidy ./downloads --mode category --apply

# Organize by file extension or modified month (YYYY-MM)
xingkong tidy ./downloads --mode extension --apply
xingkong tidy ./photos --mode date --recursive --apply

# Undo a previous tidy run safely (refuses to overwrite conflicting files)
xingkong rollback ./downloads/xingkong-manifest.json
```

---

## Python Library Usage / 作为 Python 库使用

```python
from pathlib import Path
from xingkong import compute_stats, find_duplicates, render_tree

root = Path(".")
print(render_tree(root, max_depth=2, show_size=True))

stats = compute_stats(root)
print(f"Total files: {stats.total_files}, lines: {stats.total_lines}")

for group in find_duplicates(root):
    print(group.sha256[:12], group.wasted_bytes, group.paths)
```

---

## Project Structure / 项目结构

```text
xingkong/
├── .github/workflows/ci.yml   # GitHub Actions matrix CI (Python 3.10–3.13)
├── src/xingkong/
│   ├── __init__.py            # Public API exports
│   ├── __main__.py            # `python -m xingkong` entry point
│   ├── scanner.py             # Deterministic traversal, ignore rules, size/line helpers
│   ├── core.py                # Tree, stats, dedup, tidy, and rollback engines
│   └── cli.py                 # argparse CLI implementation
├── tests/
│   └── test_xingkong.py       # Unit & CLI end-to-end tests
├── pyproject.toml             # PEP 621 package configuration
├── CONTRIBUTING.md
├── CHANGELOG.md
└── LICENSE                    # MIT License
```

---

## Development & Testing / 开发与测试

```bash
python -m unittest discover -s tests -v
```

---

## License / 开源协议

Released under the [MIT License](LICENSE).
