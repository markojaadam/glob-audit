# Changelog

This project follows [Semantic Versioning](https://semver.org). Before 1.0, minor releases may break the API.

## 0.1.2 - 2026-12-24

- Package metadata: added links to the repository, issues and changelog. No code changes.

## 0.1.1 - 2026-12-22

- Fixed: the command now exits 2 when the report cannot be written (broken pipe, full disk,
  closed standard output) or on an internal error. It could exit 1, which means unmatched rules,
  or 120.

## 0.1.0 - 2026-12-22

- Initial release.
  - `matches` and `audit` with a small documented glob dialect.
  - Per-file attribution, per-rule counts, unmatched rules and overlaps.
  - `glob-audit` command with `--fail-on-unmatched`.
