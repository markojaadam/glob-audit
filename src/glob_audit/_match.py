"""The pattern dialect: validation and segment-wise matching."""

from collections.abc import Sequence
from fnmatch import fnmatchcase


def _split(value: str, what: str) -> tuple[str, ...]:
    # Messages never include the value itself.
    if not isinstance(value, str):
        raise TypeError(f"{what} must be a str")
    if not value:
        raise ValueError(f"{what} must not be empty")
    segments = tuple(value.split("/"))
    if "" in segments:
        raise ValueError(f"{what} must not have a leading, trailing or doubled '/'")
    if "." in segments or ".." in segments:
        raise ValueError(f"{what} must not contain '.' or '..' segments")
    return segments


def compile_pattern(pattern: str) -> tuple[str, ...]:
    """Validate a pattern and return its segments."""
    segments = _split(pattern, "pattern")
    if "\\" in pattern:
        raise ValueError("pattern must not contain a backslash")
    return segments


def match_segments(pattern: Sequence[str], path: Sequence[str]) -> bool:
    """Bottom-up DP in O(len(pattern) * len(path)) segment steps, without recursion."""
    size = len(path)
    # reach[j]: the pattern segments handled so far can consume exactly path[:j].
    reach = [True] + [False] * size
    last = len(pattern) - 1
    for index, segment in enumerate(pattern):
        if segment == "**":
            step = 1 if index == last else 0  # a final '**' must consume something
            following = [False] * (size + 1)
            seen = False
            for j in range(step, size + 1):
                seen = seen or reach[j - step]
                following[j] = seen
        else:
            following = [False] + [reach[j] and fnmatchcase(path[j], segment) for j in range(size)]
        if not any(following):
            return False
        reach = following
    return reach[size]


def matches(pattern: str, path: str) -> bool:
    """Return whether the relative, '/'-separated ``path`` matches ``pattern``.

    A backslash is rejected in patterns but is an ordinary character in paths,
    because POSIX file names may contain it.
    """
    compiled = compile_pattern(pattern)
    return match_segments(compiled, _split(path, "path"))
