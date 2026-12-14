# Contributing to xingkong

Thank you for your interest in contributing to **xingkong**!

## Design Principles

- **Zero runtime dependencies:** Keep core functionality built exclusively on the Python 3.10+ standard library.
- **Safe by default:** Destructive or filesystem-mutating commands (such as `tidy`) must preview changes in dry-run mode unless explicitly confirmed with `--apply`, and must avoid silent overwrites.
- **Cross-platform:** Use `pathlib.Path` and ensure tests pass on Windows, macOS, and Linux.

## Development Workflow

1. Fork the repository and clone your fork:
   ```bash
   git clone https://github.com/af2024128-lab/xingkong.git
   cd xingkong
   pip install -e .
   ```
2. Create a topic branch for your change:
   ```bash
   git checkout -b feat/your-feature
   ```
3. Add or update unit tests in `tests/test_xingkong.py` covering your changes.
4. Run the full test suite before opening a pull request:
   ```bash
   python -m unittest discover -s tests -v
   ```

## Reporting Issues

When opening an issue, please include:
- Python version (`python --version`) and OS
- Exact command or API call used
- Expected vs. actual output
