# Changelog

This project follows [Semantic Versioning](https://semver.org/).

## [0.1.1] - 2026-12-19

### Added
- Continuous integration on Windows, Linux and macOS (Python 3.11 and 3.13).
- Command tables, Spanish catalogue and Spanish installation guide; the English installation guide is now in English.

### Fixed
- Tests that failed on hosted Windows and macOS runners.
- The sample notes server no longer looks up a host name while binding, and the evaluation check waits up to 60 s for a server to start.

## [0.1.0] - 2026-12-19

First public release.

### Added
- Six skills, seven specialist agents and the Claude Code and Codex installers.
- Validation, diagnostic, evidence and evaluation tools.
- Guard hook, catalogue with drift check, bilingual documentation.

### Known limitations
- Skill and agent behaviour is not benchmarked. Linux, macOS, Cloud and Codex are not verified.
