import json
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from glob_audit import (
    FileDecision,
    LimitExceeded,
    Overlap,
    RuleStats,
    ScanError,
    audit,
    matches,
)
from glob_audit._cli import main

FILES = ["src/a.py", "src/.env", "src/sub/b.py", "tests/test_a.py", "README.md"]
INCLUDE = ["src/**", "**/*.py"]
EXCLUDE = ["tests/**", "**/.*", "docs/**"]


def make(root: Path, *names: str) -> Path:
    for name in names:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(name, encoding="utf-8")
    return root


def snapshot(root: Path) -> list[tuple[str, bytes | None, int]]:
    return sorted(
        (str(p), p.read_bytes() if p.is_file() else None, p.stat().st_mtime_ns)
        for p in [root, *root.rglob("*")]
    )


def symlink(link: Path, target: Path | str, is_dir: bool = False) -> None:
    try:
        os.symlink(target, link, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    return make(tmp_path, *FILES)


def test_ac01_example_attribution_and_sole_matches(tree: Path) -> None:
    report = audit(tree, INCLUDE, EXCLUDE)
    assert report.files == (
        FileDecision("README.md", (), (), False),
        FileDecision("src/.env", ("src/**",), ("**/.*",), False),
        FileDecision("src/a.py", ("src/**", "**/*.py"), (), True),
        FileDecision("src/sub/b.py", ("src/**", "**/*.py"), (), True),
        FileDecision("tests/test_a.py", ("**/*.py",), ("tests/**",), False),
    )
    assert report.rules == (
        RuleStats("include", "src/**", 3, 1),
        RuleStats("include", "**/*.py", 3, 1),
        RuleStats("exclude", "tests/**", 1, 1),
        RuleStats("exclude", "**/.*", 1, 1),
        RuleStats("exclude", "docs/**", 0, 0),
    )
    assert report.unmatched_rules == (RuleStats("exclude", "docs/**", 0, 0),)
    assert report.overlaps == (
        Overlap("src/.env", ("src/**",), ("**/.*",)),
        Overlap("tests/test_a.py", ("**/*.py",), ("tests/**",)),
    )
    assert (report.selected_count, report.total_files) == (2, 5)
    assert report.skipped_symlinks == () and report.errors == ()


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        # separated by '/', case-sensitive
        ("src/a.py", "src/a.py", True),
        ("SRC/a.py", "src/a.py", False),
        ("*.PY", "a.py", False),
        # *, ?, [...], [!...] within a segment
        ("a*.py", "abc.py", True),
        ("a*", "a", True),
        ("a?c", "abc", True),
        ("a?c", "ac", False),
        ("[ab].py", "a.py", True),
        ("[ab].py", "c.py", False),
        ("[!ab].py", "c.py", True),
        ("[!ab].py", "a.py", False),
        ("[*]", "*", True),
        ("[*]", "x", False),
        ("[", "[", True),
        # never crossing '/'
        ("*", "a/b", False),
        ("src/*", "src/sub/b.py", False),
        ("a?b", "a/b", False),
        ("a[!x]b", "a/b", False),
        ("*.py", "src/a.py", False),
        # '**' segment: zero or more, except last needs one
        ("**/a", "a", True),
        ("**/a", "x/y/a", True),
        ("a/**/b", "a/b", True),
        ("a/**/b", "a/x/y/b", True),
        ("a/**/b", "a/x/y/c", False),
        ("src/**", "src", False),
        ("src/**", "src/a", True),
        ("src/**", "src/a/b", True),
        ("**", "a", True),
        ("**", "a/b/c", True),
        ("**/**", "a", True),
        ("a/**/**", "a", False),
        # '**' inside a longer segment behaves as '*'
        ("a**", "abc", True),
        ("a**", "a/b", False),
        ("**.py", "a.py", True),
        ("**.py", "src/a.py", False),
        # wildcards match leading dots
        ("*", ".env", True),
        ("?env", ".env", True),
        ("[.]env", ".env", True),
        ("**/*.py", ".hidden/.a.py", True),
        # a backslash in a path is an ordinary character
        ("a*b", "a\\b", True),
    ],
)
def test_ac02_dialect(pattern: str, path: str, expected: bool) -> None:
    assert matches(pattern, path) is expected


@pytest.mark.parametrize(
    "pattern",
    ["", "/", "/a", "a/", "a//b", ".", "..", "./a", "a/.", "a/../b", "a\\b", "\\*"],
)
def test_ac03_rejected_patterns(tmp_path: Path, pattern: str) -> None:
    with pytest.raises(ValueError):
        matches(pattern, "a")
    with pytest.raises(ValueError):
        audit(tmp_path, [pattern])
    with pytest.raises(ValueError):
        audit(tmp_path, [], [pattern])


@pytest.mark.parametrize("path", ["", "/a", "a/", "a//b", "./a", "a/.."])
def test_ac03_rejected_paths(path: str) -> None:
    with pytest.raises(ValueError):
        matches("**", path)


def test_ac04_symlinks_are_skipped(tmp_path: Path) -> None:
    outside = make(tmp_path / "outside", "secret.py")
    root = make(tmp_path / "root", "d/real.py")
    symlink(root / "d" / "loop", root, is_dir=True)
    symlink(root / "file_link.py", root / "d" / "real.py")
    symlink(root / "dir_link", outside, is_dir=True)
    symlink(root / "dangling", "nowhere")
    report = audit(root, ["**"])
    assert [f.path for f in report.files] == ["d/real.py"]
    assert report.skipped_symlinks == ("d/loop", "dangling", "dir_link", "file_link.py")
    assert report.errors == ()


def test_ac05_many_double_stars_finish_fast() -> None:
    path = "/".join(["a"] * 2000)
    start = time.perf_counter()
    assert not matches("**/" * 20 + "b", path)
    assert not matches("**/a/" * 20 + "b", path)
    assert not matches("**/a*a*a*a*b/" * 20 + "**", path + "/" + "a" * 200)
    assert time.perf_counter() - start < 10


@pytest.mark.parametrize("name", ["missing", "a_file"])
def test_ac06_bad_root(tmp_path: Path, name: str) -> None:
    make(tmp_path, "a_file")
    with pytest.raises(ValueError) as info:
        audit(tmp_path / name, ["**"])
    assert name not in str(info.value)


@pytest.fixture
def locked(tmp_path: Path) -> Iterator[Path]:
    if sys.platform == "win32" or os.geteuid() == 0:
        pytest.skip("needs POSIX permissions and a non-root user")
    make(tmp_path, "open/a", "locked/b")
    (tmp_path / "locked").chmod(0)
    yield tmp_path
    (tmp_path / "locked").chmod(0o755)


def test_ac06_unreadable_directory_is_reported(locked: Path) -> None:
    report = audit(locked, ["**"])
    assert [f.path for f in report.files] == ["open/a"]
    assert report.errors == (ScanError("locked", "PermissionError"),)


def test_ac06_unreadable_root_is_reported(locked: Path) -> None:
    report = audit(locked / "locked", ["**"])
    assert report.errors == (ScanError(".", "PermissionError"),)
    assert report.total_files == 0


def test_ac07_cli_exit_codes(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tree), "--include", *INCLUDE, "--exclude", *EXCLUDE]) == 0
    out = capsys.readouterr().out
    assert out == audit(tree, INCLUDE, EXCLUDE).to_json() + "\n"
    assert main([str(tree), "--include", "**", "--fail-on-unmatched"]) == 0
    assert main([str(tree), "--include", "nothing", "--fail-on-unmatched"]) == 1
    assert main([str(tree), "--include", "nothing"]) == 0
    capsys.readouterr()


def test_ac07_cli_repeated_options_accumulate(
    tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [str(tree), "--include", "src/**", "--include", "**/*.py"]
    argv += ["--exclude", "tests/**", "--exclude", "**/.*"]
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["selected_count"] == 2


@pytest.mark.parametrize(
    "extra",
    [
        [],
        ["--include"],
        ["--include", "/private-value"],
        ["--include", "a", "--private-value"],
        ["--incl", "a"],
    ],
)
def test_ac07_cli_usage_errors(
    tree: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    try:
        code = main([str(tree), *extra])
    except SystemExit as exc:
        code = int(str(exc.code))
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "private-value" not in captured.err


def test_ac07_cli_missing_root(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path / "private-value"), "--include", "**"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "private-value" not in captured.err


def test_ac07_max_entries(tmp_path: Path) -> None:
    make(tmp_path, "d/a", "b")  # three entries: d, d/a, b
    assert audit(tmp_path, ["**"], max_entries=3).total_files == 2
    with pytest.raises(LimitExceeded):
        audit(tmp_path, ["**"], max_entries=2)
    assert issubclass(LimitExceeded, ValueError)


def test_ac07_cli_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def too_many(*args: object) -> None:
        raise LimitExceeded("too many")

    monkeypatch.setattr("glob_audit._cli.audit", too_many)
    assert main([str(tmp_path), "--include", "**"]) == 2
    assert capsys.readouterr().out == ""


def test_ac07_determinism_and_tree_unchanged(
    tree: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    before = snapshot(tree)
    first = audit(tree, INCLUDE, EXCLUDE).to_json()
    assert audit(tree, list(INCLUDE), list(EXCLUDE)).to_json() == first
    assert snapshot(tree) == before
    # Same content created in another order and place gives the same bytes.
    other = make(tmp_path_factory.mktemp("other"), *reversed(FILES))
    assert audit(other, INCLUDE, EXCLUDE).to_json() == first
    assert str(tree) not in first
