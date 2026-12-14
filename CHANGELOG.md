# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-14

### Added
- Initial public release of `xingkong`, a zero-dependency Python 3.10+ CLI toolkit and library.
- `xingkong tree`: Unicode/ASCII directory tree rendering with depth limits, file sizes, directory-only filter, and ignore patterns.
- `xingkong stats`: Extension-grouped file, byte, and line statistics with `text`, `markdown`, and `json` outputs.
- `xingkong dedup`: Two-pass size + streaming SHA-256 exact duplicate detector.
- `xingkong tidy` & `xingkong rollback`: Safe dry-run-by-default file organizer (`category`, `extension`, `date`) with collision-safe renaming and JSON manifest rollback.
- Unit and CLI integration test suite plus GitHub Actions CI across Python 3.10–3.13.
