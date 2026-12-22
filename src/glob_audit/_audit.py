"""Read-only tree walk and rule attribution."""

import os
import stat
from collections.abc import Sequence
from typing import Literal

from ._match import compile_pattern, match_segments
from ._model import (
    FileDecision,
    GlobReport,
    LimitExceeded,
    Overlap,
    RuleStats,
    ScanError,
)

_Kind = Literal["include", "exclude"]
_MOUNT_POINT = 0xA0000003  # stat.IO_REPARSE_TAG_MOUNT_POINT, defined on Windows only


def _is_link(entry: "os.DirEntry[str]") -> bool:
    if entry.is_symlink():
        return True
    if os.name != "nt":
        return False
    # Windows directory junctions are not reported as symlinks but redirect like them.
    tag: int = getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0)
    return tag == _MOUNT_POINT


def _walk(root: str, max_entries: int) -> tuple[list[str], list[str], list[ScanError]]:
    files: list[str] = []
    links: list[str] = []
    errors: list[ScanError] = []
    pending = [""]  # relative directory prefixes, each empty or ending in '/'
    count = 0
    while pending:
        prefix = pending.pop()
        try:
            with os.scandir(os.path.join(root, prefix) if prefix else root) as entries:
                for entry in entries:
                    count += 1
                    if count > max_entries:
                        raise LimitExceeded("directory tree has more than max_entries entries")
                    path = prefix + entry.name
                    try:
                        if _is_link(entry):
                            links.append(path)
                        elif entry.is_dir(follow_symlinks=False):
                            pending.append(path + "/")
                        elif stat.S_ISREG(entry.stat(follow_symlinks=False).st_mode):
                            files.append(path)
                    except OSError as exc:
                        errors.append(ScanError(path, type(exc).__name__))
        except OSError as exc:
            errors.append(ScanError(prefix.rstrip("/") or ".", type(exc).__name__))
    return files, links, errors


def _patterns(value: Sequence[str], name: str) -> list[tuple[str, tuple[str, ...]]]:
    if isinstance(value, (str, bytes)):
        raise TypeError(f"{name} must be a sequence of patterns, not a single string")
    return [(pattern, compile_pattern(pattern)) for pattern in value]


def audit(
    root: str | os.PathLike[str],
    include: Sequence[str],
    exclude: Sequence[str] = (),
    *,
    max_entries: int = 100_000,
) -> GlobReport:
    """Explain which files under ``root`` the rules select, without changing anything.

    A file is selected if at least one include rule and no exclude rule matches it.

    Raises:
        TypeError: an argument has the wrong type.
        ValueError: a pattern is invalid, or ``root`` is not an existing directory.
        LimitExceeded: the tree holds more than ``max_entries`` entries.
    """
    directory = os.fspath(root)
    if not isinstance(directory, str):
        raise TypeError("root must be a str path")
    if isinstance(max_entries, bool) or not isinstance(max_entries, int):
        raise TypeError("max_entries must be an int")
    if max_entries < 0:
        raise ValueError("max_entries must not be negative")
    rules: list[tuple[_Kind, str, tuple[str, ...]]] = [
        ("include", pattern, segments) for pattern, segments in _patterns(include, "include")
    ]
    rules += [("exclude", pattern, segments) for pattern, segments in _patterns(exclude, "exclude")]
    if not os.path.isdir(directory):
        raise ValueError("root does not exist or is not a directory")

    paths, links, errors = _walk(directory, max_entries)

    totals = [0] * len(rules)
    sole = [0] * len(rules)
    files: list[FileDecision] = []
    overlaps: list[Overlap] = []
    for path in sorted(paths):
        segments = path.split("/")
        hits: dict[_Kind, list[int]] = {"include": [], "exclude": []}
        for index, (kind, _, pattern_segments) in enumerate(rules):
            if match_segments(pattern_segments, segments):
                hits[kind].append(index)
                totals[index] += 1
        for indexes in hits.values():
            if len(indexes) == 1:
                sole[indexes[0]] += 1
        included_by = tuple(rules[i][1] for i in hits["include"])
        excluded_by = tuple(rules[i][1] for i in hits["exclude"])
        selected = bool(included_by) and not excluded_by
        files.append(FileDecision(path, included_by, excluded_by, selected))
        if included_by and excluded_by:
            overlaps.append(Overlap(path, included_by, excluded_by))

    stats = tuple(
        RuleStats(kind, pattern, totals[i], sole[i]) for i, (kind, pattern, _) in enumerate(rules)
    )
    return GlobReport(
        files=tuple(files),
        rules=stats,
        unmatched_rules=tuple(rule for rule in stats if not rule.matches),
        overlaps=tuple(overlaps),
        selected_count=sum(f.selected for f in files),
        total_files=len(files),
        skipped_symlinks=tuple(sorted(links)),
        errors=tuple(sorted(errors, key=lambda e: (e.path, e.error_type))),
    )
