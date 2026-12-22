import json
import os
import re
import subprocess
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

from glob_audit import RuleStats, audit, matches
from glob_audit._cli import main

README = Path(__file__).resolve().parent.parent / "README.md"


def test_readme_quickstart(capsys: pytest.CaptureFixture[str]) -> None:
    blocks = re.findall(r"```python\n(.*?)```", README.read_text(encoding="utf-8"), re.DOTALL)
    assert len(blocks) == 1
    exec(compile(blocks[0], "README.md", "exec"), {})
    assert capsys.readouterr().out.splitlines() == [
        "['src/a.py', 'src/sub/b.py']",
        "['docs/**']",
    ]


def test_empty_tree_and_no_rules(tmp_path: Path) -> None:
    assert audit(tmp_path, []).to_dict() == {
        "schema_version": 1,
        "tool": "glob-audit",
        "files": [],
        "rules": [],
        "unmatched_rules": [],
        "overlaps": [],
        "selected_count": 0,
        "total_files": 0,
        "skipped_symlinks": [],
        "errors": [],
    }
    assert audit(tmp_path, [], max_entries=0).total_files == 0


def test_empty_include_selects_nothing(tmp_path: Path) -> None:
    (tmp_path / "a").write_text("")
    report = audit(tmp_path, [])
    assert (report.total_files, report.selected_count) == (1, 0)


def test_rule_order_is_irrelevant_to_selection(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("")
    (tmp_path / "b.py").write_text("")
    first = audit(tmp_path, ["*.py", "a*"], ["b*", "zz"])
    second = audit(tmp_path, ["a*", "*.py"], ["zz", "b*"])
    assert [f.selected for f in first.files] == [f.selected for f in second.files]
    assert [r.pattern for r in second.rules] == ["a*", "*.py", "zz", "b*"]


def test_duplicate_rules_are_kept_and_never_sole(tmp_path: Path) -> None:
    (tmp_path / "a").write_text("")
    report = audit(tmp_path, ["a", "a"])
    assert report.rules == (RuleStats("include", "a", 1, 0),) * 2
    assert report.files[0].included_by == ("a", "a")


def test_directories_are_not_matched(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    report = audit(tmp_path, ["empty"])
    assert report.total_files == 0
    assert report.unmatched_rules == (RuleStats("include", "empty", 0, 0),)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
def test_non_regular_files_are_ignored(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe")
    assert audit(tmp_path, ["**"]).total_files == 0


@pytest.mark.parametrize(
    ("args", "kwargs", "error"),
    [
        (("a",), {}, TypeError),
        ((["a"], "b"), {}, TypeError),
        (([1],), {}, TypeError),
        ((None,), {}, TypeError),
        ((["a"],), {"max_entries": True}, TypeError),
        ((["a"],), {"max_entries": 1.0}, TypeError),
        ((["a"],), {"max_entries": -1}, ValueError),
    ],
)
def test_invalid_arguments(
    tmp_path: Path, args: tuple[Any, ...], kwargs: dict[str, Any], error: type[Exception]
) -> None:
    with pytest.raises(error):
        audit(tmp_path, *args, **kwargs)


def test_bytes_root_and_non_str_match_arguments() -> None:
    with pytest.raises(TypeError):
        audit(b".", ["a"])  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        matches(1, "a")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        matches("a", b"a")  # type: ignore[arg-type]


def test_inputs_are_consumed_once_and_not_modified(tmp_path: Path) -> None:
    (tmp_path / "a").write_text("")
    include = ["a"]
    report = audit(tmp_path, iter(include))  # type: ignore[arg-type]
    assert report.selected_count == 1 and include == ["a"]


def test_report_is_frozen(tmp_path: Path) -> None:
    report = audit(tmp_path, [])
    with pytest.raises(FrozenInstanceError):
        report.total_files = 1  # type: ignore[misc]


def test_non_ascii_names_are_written_as_is(tmp_path: Path) -> None:
    (tmp_path / "árvíz.txt").write_text("")
    assert "árvíz.txt" in audit(tmp_path, ["*.txt"]).to_json()


@pytest.mark.skipif(sys.platform != "linux", reason="needs arbitrary byte file names")
def test_undecodable_name_is_a_flagged_repr(tmp_path: Path) -> None:
    with open(os.fsencode(tmp_path) + b"/bad\xff", "w"):
        pass
    report = audit(tmp_path, ["bad*"])
    assert report.files[0].path == "bad\udcff"
    text = report.to_json()
    text.encode("utf-8")
    assert json.loads(text)["files"][0]["path"] == {"repr": True, "value": "'bad\\udcff'"}


_CLI = [sys.executable, "-c", "import sys; from glob_audit._cli import main; sys.exit(main())"]


@pytest.mark.parametrize("files", [1, 2000])  # below and above the stdout buffer size
@pytest.mark.parametrize("include", ["**", "nothing"])
def test_cli_broken_pipe_exits_2(tmp_path: Path, files: int, include: str) -> None:
    for index in range(files):
        (tmp_path / f"private-value{index}").touch()
    read, write = os.pipe()
    os.close(read)
    try:
        done = subprocess.run(
            [*_CLI, str(tmp_path), "--include", include, "--fail-on-unmatched"],
            stdout=write,
            stderr=subprocess.PIPE,
        )
    finally:
        os.close(write)
    assert done.returncode == 2
    assert b"Traceback" not in done.stderr and b"Exception ignored" not in done.stderr
    assert b"private-value" not in done.stderr


@pytest.mark.parametrize(
    "args", [[".", "--include", "**"], ["missing", "--include", "**"], ["--bad"], ["--help"]]
)
def test_cli_both_streams_broken_exits_2(tmp_path: Path, args: list[str]) -> None:
    read, write = os.pipe()
    os.close(read)
    try:
        done = subprocess.run([*_CLI, *args], stdout=write, stderr=write, cwd=tmp_path)
    finally:
        os.close(write)
    assert done.returncode == 2


def test_cli_help_to_broken_pipe_exits_2() -> None:
    read, write = os.pipe()
    os.close(read)
    try:
        done = subprocess.run([*_CLI, "--help"], stdout=write, stderr=subprocess.PIPE)
    finally:
        os.close(write)
    assert done.returncode == 2
    assert b"Exception ignored" not in done.stderr


@pytest.mark.skipif(os.name != "posix", reason="needs preexec_fn")
def test_cli_closed_stdout_exits_2(tmp_path: Path) -> None:
    done = subprocess.run(
        [*_CLI, str(tmp_path), "--include", "**"],
        stderr=subprocess.PIPE,
        preexec_fn=lambda: os.close(1),
    )
    assert done.returncode == 2
    assert b"Traceback" not in done.stderr


def test_cli_internal_error_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object) -> None:
        raise RuntimeError("private-value")

    monkeypatch.setattr("glob_audit._cli.audit", broken)
    monkeypatch.setattr("glob_audit._cli._discard", lambda stream: None)
    assert main([str(tmp_path), "--include", "**"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "glob-audit: error: RuntimeError\n"
