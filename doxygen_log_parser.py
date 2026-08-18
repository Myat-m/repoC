#!/usr/bin/env python3
"""Parse a Doxygen warnings log file and emit it as CSV.

Doxygen writes one diagnostic per "record" into the file configured by
WARN_LOGFILE. The standard shape of a record is::

    <file>:<line>: <severity>: <message>

Some records carry extra continuation lines (the explanation of the
diagnostic, a list of candidates, ...). Those lines do not repeat the
``file:line:`` prefix, are indented, and are folded into the message of the
record they belong to. Everything else -- blank lines, Doxygen's own output,
``warning:`` records with no file/line at all -- is not a standard record
and is ignored.

Usage::

    python doxygen_log_parser.py doxygen_warnings.log
    python doxygen_log_parser.py doxygen_warnings.log -o warnings.csv
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass, field
from typing import Iterable, Iterator, List, Sequence, TextIO

__version__ = "1.0.0"

CSV_FIELDS = ("Line", "File", "Message")

# The separator between the fields of a Doxygen record is ":".
#
# It cannot be split on naively, because both a Windows drive letter
# ("C:\src\foo.cpp") and the message itself ("...: candidates are: ...")
# contain colons as well. So the record head is anchored instead:
#
#   file        greedy up to the last ":<digits>:" on the line
#   line        the digits
#   severity    optional "warning" / "error" / "notice"  (Doxygen emits
#               "warning" and "error"; the group stays generic on purpose)
#   message     the rest of the line
RECORD_RE = re.compile(
    r"""^\s*
    (?P<file>\S.*?)                       # file path (may contain ':')
    :(?P<line>\d+)                        # ':' + line number
    :\s*
    (?:(?P<severity>warning|error|notice)\s*:\s*)?   # optional severity
    (?P<message>.*)$
    """,
    re.VERBOSE | re.IGNORECASE,
)

# A record without a file/line prefix, e.g.
#   "warning: Tag file 'x.tag' does not exist"
# Kept as a separate pattern so those lines are *skipped* rather than
# accidentally folded into the previous record as a continuation.
FILELESS_RE = re.compile(r"^\s*(warning|error|notice)\s*:", re.IGNORECASE)

# Doxygen indents the follow-up lines of a multi line diagnostic. Requiring
# the indentation keeps unrelated tool output that happens to sit after a
# record from being swallowed into its message.
CONTINUATION_RE = re.compile(r"^[ \t]+\S")


@dataclass
class Warning:
    """A single Doxygen diagnostic."""

    file: str
    line: int
    severity: str = "warning"
    message: str = ""
    continuations: List[str] = field(default_factory=list)

    @property
    def full_message(self) -> str:
        """Message with its continuation lines folded in, single line."""
        parts = [self.message.strip()]
        parts.extend(c.strip() for c in self.continuations)
        return " ".join(p for p in parts if p)

    def as_row(self) -> dict:
        return {"Line": self.line, "File": self.file, "Message": self.full_message}


@dataclass
class ParseStats:
    """Counters describing what the parser did with the input."""

    total_lines: int = 0
    records: int = 0
    continuations: int = 0
    ignored: int = 0


def normalize_path(path: str) -> str:
    """Normalise a path for stable output: forward slashes, no trailing space."""
    return path.strip().replace("\\", "/")


def parse_lines(lines: Iterable[str], stats: ParseStats | None = None) -> Iterator[Warning]:
    """Yield a :class:`Warning` per standard record found in ``lines``.

    Non standard lines are ignored. Lines that follow a record and do not
    themselves start a new record are treated as continuations of it.
    """
    stats = stats if stats is not None else ParseStats()
    current: Warning | None = None

    for raw in lines:
        stats.total_lines += 1
        line = raw.rstrip("\r\n")

        if not line.strip():
            # Blank line closes the current record.
            if current is not None:
                yield current
                current = None
            stats.ignored += 1
            continue

        match = RECORD_RE.match(line)
        if match:
            if current is not None:
                yield current
            current = Warning(
                file=normalize_path(match.group("file")),
                line=int(match.group("line")),
                severity=(match.group("severity") or "warning").lower(),
                message=match.group("message"),
            )
            stats.records += 1
            continue

        if current is not None and CONTINUATION_RE.match(line) and not FILELESS_RE.match(line):
            # Indented follow-up line: continuation of the current record.
            current.continuations.append(line)
            stats.continuations += 1
            continue

        # Anything else is not a standard record.
        stats.ignored += 1
        if current is not None:
            yield current
            current = None

    if current is not None:
        yield current


def parse_file(path: str, encoding: str = "utf-8", stats: ParseStats | None = None) -> List[Warning]:
    """Parse the log file at ``path`` and return its records."""
    with open(path, "r", encoding=encoding, errors="replace") as handle:
        return list(parse_lines(handle, stats=stats))


def write_csv(warnings: Sequence[Warning], stream: TextIO) -> None:
    """Write ``warnings`` to ``stream`` as CSV with a Line,File,Message header."""
    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    for warning in warnings:
        writer.writerow(warning.as_row())


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="doxygen_log_parser",
        description="Parse a Doxygen warnings log file into CSV (Line,File,Message).",
    )
    parser.add_argument(
        "warnings_log",
        help="path to the warnings log file produced by Doxygen (WARN_LOGFILE)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="-",
        help="CSV output file; '-' (default) writes to stdout",
    )
    parser.add_argument(
        "-s",
        "--severity",
        choices=("all", "warning", "error"),
        default="all",
        help="only emit records of this severity (default: all)",
    )
    parser.add_argument(
        "--encoding",
        default="utf-8",
        help="encoding of the log file (default: utf-8)",
    )
    parser.add_argument(
        "--fail-on-warnings",
        action="store_true",
        help="exit with code 2 when at least one record was parsed",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="do not print the summary to stderr",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)

    stats = ParseStats()
    try:
        warnings = parse_file(args.warnings_log, encoding=args.encoding, stats=stats)
    except FileNotFoundError:
        print(f"error: no such warnings log file: {args.warnings_log}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: cannot read {args.warnings_log}: {exc}", file=sys.stderr)
        return 1

    if args.severity != "all":
        warnings = [w for w in warnings if w.severity == args.severity]

    if args.output == "-":
        write_csv(warnings, sys.stdout)
    else:
        with open(args.output, "w", encoding="utf-8", newline="") as handle:
            write_csv(warnings, handle)

    if not args.quiet:
        print(
            f"parsed {stats.total_lines} lines: {stats.records} records "
            f"({len(warnings)} written), {stats.continuations} continuation lines, "
            f"{stats.ignored} ignored",
            file=sys.stderr,
        )

    if args.fail_on_warnings and warnings:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
