"""Result types and their JSON form."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal


class LimitExceeded(ValueError):
    """A documented hard limit was exceeded."""


def _text(value: str) -> str | dict[str, Any]:
    # File names that are not valid UTF-8 arrive as lone surrogates, which JSON
    # text cannot carry; emit them as a flagged repr instead.
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return {"repr": True, "value": repr(value)}
    return value


def _texts(values: Sequence[str]) -> list[str | dict[str, Any]]:
    return [_text(value) for value in values]


@dataclass(frozen=True)
class FileDecision:
    """Why one file was or was not selected."""

    path: str
    included_by: tuple[str, ...]
    excluded_by: tuple[str, ...]
    selected: bool


@dataclass(frozen=True)
class RuleStats:
    """How many files one rule matched."""

    kind: Literal["include", "exclude"]
    pattern: str
    matches: int
    sole_matches: int


@dataclass(frozen=True)
class Overlap:
    """A file matched by at least one include and at least one exclude rule."""

    path: str
    includes: tuple[str, ...]
    excludes: tuple[str, ...]


@dataclass(frozen=True)
class ScanError:
    """A directory or entry that could not be read."""

    path: str
    error_type: str


def _rule_dict(rule: RuleStats) -> dict[str, Any]:
    return {
        "kind": rule.kind,
        "pattern": _text(rule.pattern),
        "matches": rule.matches,
        "sole_matches": rule.sole_matches,
    }


@dataclass(frozen=True)
class GlobReport:
    """The result of :func:`glob_audit.audit`."""

    files: tuple[FileDecision, ...]
    rules: tuple[RuleStats, ...]
    unmatched_rules: tuple[RuleStats, ...]
    overlaps: tuple[Overlap, ...]
    selected_count: int
    total_files: int
    skipped_symlinks: tuple[str, ...]
    errors: tuple[ScanError, ...]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible dictionary."""
        return {
            "schema_version": 1,
            "tool": "glob-audit",
            "files": [
                {
                    "path": _text(f.path),
                    "included_by": _texts(f.included_by),
                    "excluded_by": _texts(f.excluded_by),
                    "selected": f.selected,
                }
                for f in self.files
            ],
            "rules": [_rule_dict(r) for r in self.rules],
            "unmatched_rules": [_rule_dict(r) for r in self.unmatched_rules],
            "overlaps": [
                {
                    "path": _text(o.path),
                    "includes": _texts(o.includes),
                    "excludes": _texts(o.excludes),
                }
                for o in self.overlaps
            ],
            "selected_count": self.selected_count,
            "total_files": self.total_files,
            "skipped_symlinks": _texts(self.skipped_symlinks),
            "errors": [{"path": _text(e.path), "error_type": e.error_type} for e in self.errors],
        }

    def to_json(self) -> str:
        """Return the deterministic JSON form of :meth:`to_dict`."""
        return json.dumps(
            self.to_dict(), sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False
        )
