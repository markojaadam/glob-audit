"""The ``glob-audit`` command."""

import argparse
import sys
from collections.abc import Sequence
from typing import NoReturn

from ._audit import audit


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse messages echo argument values, so they are not repeated here.
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: invalid or missing arguments (see --help)\n")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="glob-audit",
        description="Explain include and exclude glob rules against a directory tree.",
        allow_abbrev=False,
    )
    parser.add_argument("root", metavar="ROOT", help="directory to inspect")
    parser.add_argument(
        "--include", metavar="P", nargs="+", action="extend", required=True, help="include rules"
    )
    parser.add_argument(
        "--exclude", metavar="P", nargs="+", action="extend", default=[], help="exclude rules"
    )
    parser.add_argument(
        "--fail-on-unmatched", action="store_true", help="exit 1 if any rule matches no file"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command and return its exit status."""
    args = _parser().parse_args(argv)
    try:
        report = audit(args.root, args.include, args.exclude)
    except ValueError as exc:  # includes LimitExceeded
        print(f"glob-audit: error: {exc}", file=sys.stderr)
        return 2
    # Bytes, so that the output is UTF-8 whatever the console encoding is.
    sys.stdout.flush()
    sys.stdout.buffer.write(report.to_json().encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()
    return 1 if args.fail_on_unmatched and report.unmatched_rules else 0
