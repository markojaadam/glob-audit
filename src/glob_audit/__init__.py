"""Explain include and exclude glob rules against a directory tree."""

from ._audit import audit
from ._match import matches
from ._model import (
    FileDecision,
    GlobReport,
    LimitExceeded,
    Overlap,
    RuleStats,
    ScanError,
)

__all__ = [
    "FileDecision",
    "GlobReport",
    "LimitExceeded",
    "Overlap",
    "RuleStats",
    "ScanError",
    "audit",
    "matches",
]
