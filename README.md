# repoC — Doxygen warnings log parser

A small Python 3 CLI that turns a Doxygen warnings log (`WARN_LOGFILE`) into CSV.

## Requirements

- Python 3.8+
- No runtime dependencies (standard library only). `requirements.txt` pins `pytest`,
  which is only needed to run the unit tests.

```bash
pip install -r requirements.txt   # tests only
```

## Usage

```bash
python doxygen_log_parser.py <warnings_log> [-o OUTPUT] [-s all|warning|error]
```

| Option | Description |
| --- | --- |
| `warnings_log` | **required** — the log file produced by Doxygen |
| `-o, --output` | CSV output path; `-` (default) writes to stdout |
| `-s, --severity` | keep only `warning` or `error` records (default `all`) |
| `--encoding` | log file encoding (default `utf-8`) |
| `--fail-on-warnings` | exit `2` when at least one record was parsed |
| `-q, --quiet` | suppress the summary line on stderr |

Exit codes: `0` success, `1` log file unreadable/missing, `2` records found with
`--fail-on-warnings`.

### Example

```bash
$ python doxygen_log_parser.py tests/fixtures/sample_warnings.log -o warnings.csv
parsed 13 lines: 6 records (6 written), 2 continuation lines, 5 ignored
```

`warnings.csv`:

```csv
Line,File,Message
42,/workspace/repoA/src/core/lib/surface/call.h,"Member grpc_call_arena_alloc(grpc_call *, size_t) (function) has @param documentation sections but no @brief"
118,/workspace/repoA/src/core/lib/channel/channel_stack.cc,argument 'elem' of command @param is not found in the argument list of grpc_channel_next_op(grpc_channel_element *elem)
77,/workspace/repoA/src/cpp/client/channel_cc.cc,The following parameters of grpc::Channel::CreateCall are not documented: parameter 'method' parameter 'context'
```

## How the parsing works

A standard Doxygen record looks like this — the separator between the fields is `:`:

```
/workspace/repoA/src/core/lib/surface/call.h:42: warning: Member foo() is not documented.
└──────────────── File ───────────────────────┘ └Line┘  └severity┘ └────── Message ─────┘
```

The line is **not** split naively on `:`, because a Windows drive letter
(`C:\src\foo.cpp`) and the message itself (`candidates are: foo(), bar()`) also
contain colons. Instead the record head is anchored on the last `:<digits>:`
group, with an optional `warning`/`error`/`notice` severity.

Handled cases:

- **Continuation lines** — indented follow-up lines (e.g. the `parameter 'x'`
  list of an undocumented-parameters warning) are folded into the message of the
  record above them, so one diagnostic stays one CSV row.
- **Non standard lines are ignored** — blank lines, Doxygen progress output
  (`Searching for include files...`), `warning:` lines that carry no `file:line`
  prefix, and lines whose "line number" is not numeric.
- **Windows paths** are normalised to forward slashes so the CSV is stable across
  Linux and Windows executor nodes.

Output columns are `Line`, `File`, `Message`, in that order, written with
Python's `csv` module so messages containing commas or quotes are escaped
correctly.

## Tests

```bash
python -m pytest tests -q
```

25 unit tests cover record recognition (warning/error, missing severity, colons
in the message, Windows drive letters), rejection of non standard lines,
continuation folding, CSV shape/quoting, and the CLI exit codes. See TaskD in the
pipelines repo for the full testing write-up.
