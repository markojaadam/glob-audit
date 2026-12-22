# glob-audit

Explain include and exclude glob rules against a directory tree.

It answers "why was this file (not) selected?" for include/exclude configuration: which rules
matched each file, which rules matched nothing, and where include and exclude rules overlap.

## Install

    pip install glob-audit

Requires Python 3.11 or newer. No runtime dependencies.

## Quickstart

```python
import tempfile
from pathlib import Path

from glob_audit import audit

with tempfile.TemporaryDirectory() as root:
    for name in ["src/a.py", "src/.env", "src/sub/b.py", "tests/test_a.py", "README.md"]:
        path = Path(root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    report = audit(root, ["src/**", "**/*.py"], ["tests/**", "**/.*", "docs/**"])

print([f.path for f in report.files if f.selected])
print([rule.pattern for rule in report.unmatched_rules])
```

Output:

    ['src/a.py', 'src/sub/b.py']
    ['docs/**']

On the command line:

    glob-audit ROOT --include 'src/**' '**/*.py' --exclude 'tests/**' '**/.*' --fail-on-unmatched

The JSON report is written to standard output. Quote patterns so that the shell does not expand
them. Put `ROOT` before `--include`/`--exclude`, which take all following non-option arguments
and may be repeated. A pattern that starts with `-` must be written as `--include=-name`.

Exit status: `0` success; `1` `--fail-on-unmatched` is set and some rule matched no file; `2`
usage error, invalid pattern, missing or non-directory root, entry limit exceeded, output that
cannot be written (for example a broken pipe) or an internal error. Unreadable directories are
listed in `errors` and do not change the exit status.

## Dialect

Patterns and reported paths are relative to `root`, separated by `/` on every OS, case-sensitive
everywhere. Within a segment `*`, `?`, `[...]`, `[!...]` behave as `fnmatch.fnmatchcase` and never
cross `/`. A segment equal to `**` matches zero or more segments, except as the last segment where
it requires at least one. `**` inside a longer segment behaves as `*`. Wildcards match leading
dots. Empty pattern, leading or trailing `/`, `.`/`..` segments and any backslash → `ValueError`.

Also:

- An empty segment in the middle (`a//b`) is a `ValueError` too.
- Patterns are split at every `/` first, so `/` cannot appear inside `[...]`.
- To match a literal `*`, `?` or `[`, put it in brackets: `[*]`, `[?]`, `[[]`.
- `matches(pattern, path)` also raises `ValueError` for a path that is empty, has a leading,
  trailing or doubled `/`, or has a `.`/`..` segment. A backslash in a path is an ordinary
  character, because POSIX file names may contain it.

## Selection

selected = (matches >= 1 include) and (matches no exclude). Empty include selects nothing. Rule
order is irrelevant. Only files are matched.

## API

```text
matches(pattern: str, path: str) -> bool
audit(root: str | os.PathLike[str], include: Sequence[str], exclude: Sequence[str] = (), *,
      max_entries: int = 100_000) -> GlobReport
```

Invalid arguments raise `TypeError` or `ValueError` before the tree is read (a single string
instead of a sequence of patterns is a `TypeError`). A tree with more than `max_entries` entries
raises `LimitExceeded`, a subclass of `ValueError`.

## Report

`GlobReport` is a frozen dataclass with `to_dict()` and `to_json()`. The dictionary starts with
`schema_version` (1) and `tool` (`"glob-audit"`). It does not contain `root`. The report holds
counts only, no ratios.

| Field | Meaning |
| --- | --- |
| `files` | One `FileDecision` per regular file, sorted by `path`: `path`, `included_by`, `excluded_by` (matching patterns in input order), `selected`. |
| `rules` | One `RuleStats` per rule, includes then excludes, each in input order: `kind` (`include`/`exclude`), `pattern`, `matches` (files matched, out of `total_files`), `sole_matches` (files where it is the only matching rule of its kind). |
| `unmatched_rules` | The `RuleStats` entries with `matches == 0`. |
| `overlaps` | One `Overlap` (`path`, `includes`, `excludes`) per file matched by both kinds. |
| `selected_count` | Number of selected files. |
| `total_files` | Number of regular files found. |
| `skipped_symlinks` | Sorted paths of symlinks (and Windows directory junctions), which are not followed or matched. |
| `errors` | `ScanError` (`path`, `error_type`) for unreadable directories or entries; `.` is the root itself. Sorted. |

A rule given twice appears twice, in `rules` and in the per-file lists, and neither copy gets a
sole match for the files both match.

A file name or pattern that is not valid Unicode (for example undecodable bytes in a POSIX file
name) keeps its original `str` value on the dataclass; in `to_dict()` it appears as
`{"repr": true, "value": "..."}`.

## Limitations

- Nothing is deleted or written; the tool only reads directory entries.
- The dialect is not gitignore, shell or any other tool's semantics, so a result here does not
  predict what another tool will select.
- No negation and no brace expansion; `!` outside `[!...]` and `{}` are literal characters.
- A `root` that is itself a symlink to a directory is followed; nothing below it is.
- The tree is read without locking. If it changes during a run, the report may be inconsistent,
  and a directory replaced by a symlink during the walk could be followed.
- If `errors` is not empty, files are missing from the report, so a rule listed as unmatched may
  match something in the unread part.
- Symlinked files are never selected, even if the tool you configure would follow them.
- Names are compared as the file system returns them; there is no Unicode normalisation.
- The command line uses the default `max_entries`; only the Python API can change it.

## Alternatives

- `pathspec`: path matching with gitignore semantics.
- `wcmatch`: a rich pattern matcher.
- `pathpick`: path selection.

These select paths. `glob-audit` reports per-rule attribution, unmatched rules and overlaps for
its own small dialect.

## Complexity and limits

- `max_entries` (default 100,000) counts every directory entry: files, directories, symlinks and
  others. The root is not counted.
- Matching one rule against one path takes O(pattern segments × path segments) segment
  comparisons, without recursion. Each comparison is an `fnmatch` match of one name.
- A run compares every file with every rule. The whole report is held in memory.
