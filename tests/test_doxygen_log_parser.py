"""Unit tests for doxygen_log_parser."""

import csv
import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from doxygen_log_parser import (  # noqa: E402
    ParseStats,
    Warning,
    main,
    parse_file,
    parse_lines,
    write_csv,
)

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "sample_warnings.log")


def parse(text):
    return list(parse_lines(io.StringIO(text)))


# --- record recognition ---------------------------------------------------


def test_parses_a_standard_record():
    (warning,) = parse("/src/core/call.h:42: warning: Member foo() is not documented.\n")
    assert warning.file == "/src/core/call.h"
    assert warning.line == 42
    assert warning.severity == "warning"
    assert warning.full_message == "Member foo() is not documented."


def test_parses_an_error_record():
    (warning,) = parse("/src/a.cc:7: error: unable to resolve reference\n")
    assert warning.severity == "error"
    assert warning.line == 7


def test_message_containing_colons_is_not_split():
    (warning,) = parse("/src/a.cc:7: warning: candidates are: foo(), bar()\n")
    assert warning.full_message == "candidates are: foo(), bar()"


def test_windows_path_with_drive_letter():
    (warning,) = parse(r"C:\src\core\tcp_windows.cc:203: warning: unknown command" "\n")
    assert warning.file == "C:/src/core/tcp_windows.cc"
    assert warning.line == 203


def test_record_without_severity_is_still_parsed():
    (warning,) = parse("/src/a.cc:12: something went sideways\n")
    assert warning.severity == "warning"
    assert warning.full_message == "something went sideways"


# --- non standard lines ---------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "Searching for include files...\n",
        "\n",
        "   \n",
        "Generating docs for compound grpc::Channel...\n",
        "warning: Tag file 'x.tag' does not exist\n",  # no file:line prefix
        "/src/a.cc: warning: no line number\n",
        "/src/a.cc:notanumber: warning: bad line number\n",
    ],
)
def test_non_standard_lines_are_ignored(line):
    assert parse(line) == []


def test_stats_count_ignored_lines():
    stats = ParseStats()
    list(parse_lines(io.StringIO("noise\n/src/a.cc:1: warning: x\nmore noise\n"), stats=stats))
    assert stats.records == 1
    assert stats.ignored == 2


# --- continuation lines ---------------------------------------------------


def test_continuation_lines_are_folded_into_the_message():
    (warning,) = parse(
        "/src/a.cc:77: warning: The following parameters are not documented:\n"
        "  parameter 'method'\n"
        "  parameter 'context'\n"
    )
    assert warning.full_message == (
        "The following parameters are not documented: parameter 'method' parameter 'context'"
    )


def test_continuation_does_not_leak_into_the_next_record():
    first, second = parse(
        "/src/a.cc:1: warning: first\n  detail\n/src/b.cc:2: warning: second\n"
    )
    assert first.full_message == "first detail"
    assert second.full_message == "second"


def test_unindented_noise_after_a_record_is_not_a_continuation():
    (warning,) = parse("/src/a.cc:1: warning: first\nGenerating docs...\n")
    assert warning.full_message == "first"


def test_fileless_warning_terminates_the_record():
    (warning,) = parse(
        "/src/a.cc:1: warning: first\nwarning: Tag file 'x.tag' does not exist\n"
    )
    assert warning.full_message == "first"


# --- CSV output -----------------------------------------------------------


def test_csv_has_line_file_message_header_and_rows():
    buffer = io.StringIO()
    write_csv([Warning(file="/src/a.cc", line=3, message="msg")], buffer)
    rows = list(csv.reader(io.StringIO(buffer.getvalue())))
    assert rows[0] == ["Line", "File", "Message"]
    assert rows[1] == ["3", "/src/a.cc", "msg"]


def test_csv_quotes_messages_containing_commas():
    buffer = io.StringIO()
    write_csv([Warning(file="/src/a.cc", line=1, message="candidates are: foo, bar")], buffer)
    rows = list(csv.reader(io.StringIO(buffer.getvalue())))
    assert rows[1][2] == "candidates are: foo, bar"


def test_empty_log_still_writes_the_header(tmp_path):
    empty = tmp_path / "empty.log"
    empty.write_text("", encoding="utf-8")
    out = tmp_path / "out.csv"
    assert main([str(empty), "-o", str(out), "-q"]) == 0
    assert out.read_text(encoding="utf-8") == "Line,File,Message\n"


# --- fixture / CLI --------------------------------------------------------


def test_fixture_parses_the_expected_records():
    warnings = parse_file(FIXTURE)
    assert len(warnings) == 6
    assert [w.line for w in warnings] == [42, 118, 77, 9, 203, 355]
    assert sum(1 for w in warnings if w.severity == "error") == 1


def test_cli_writes_csv_file(tmp_path):
    out = tmp_path / "warnings.csv"
    assert main([FIXTURE, "-o", str(out), "-q"]) == 0
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert len(rows) == 6
    assert rows[0]["File"].endswith("src/core/lib/surface/call.h")
    assert rows[0]["Line"] == "42"


def test_cli_severity_filter(tmp_path):
    out = tmp_path / "errors.csv"
    main([FIXTURE, "-o", str(out), "-s", "error", "-q"])
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert len(rows) == 1
    assert "http_client_filter" in rows[0]["File"]


def test_cli_missing_file_returns_1(tmp_path, capsys):
    assert main([str(tmp_path / "nope.log"), "-q"]) == 1
    assert "no such warnings log file" in capsys.readouterr().err


def test_cli_fail_on_warnings_returns_2(tmp_path):
    out = tmp_path / "warnings.csv"
    assert main([FIXTURE, "-o", str(out), "-q", "--fail-on-warnings"]) == 2
