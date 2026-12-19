#!/usr/bin/env python3
"""Audit CSV structure without displaying data-record cell contents."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, TextIO


EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2


def _unique_key(prefix: str, occupied: set[str]) -> str:
    key = prefix
    suffix = 0
    while key in occupied:
        suffix += 1
        key = f"{prefix}_{suffix}"
    occupied.add(key)
    return key


def inspect_stream(stream: TextIO, *, source: str = "<stream>", encoding: str = "utf-8-sig") -> dict[str, Any]:
    """Return a value-free structural report for an open text CSV stream."""
    reader = csv.DictReader(stream, restval=None, strict=True)
    original_headers = reader.fieldnames
    headers = list(original_headers or [])

    # DictReader normally collapses repeated keys. Give it unique internal keys
    # so each physical header position can be audited independently.
    occupied = set(headers)
    internal_headers = [
        _unique_key(f"__csv_inspector_column_{index}__", occupied)
        for index in range(len(headers))
    ]
    rest_key = _unique_key("__csv_inspector_extra_fields__", occupied)
    if original_headers is not None:
        reader.fieldnames = internal_headers
        # The extra-field marker is a restkey, not a fieldname.
        reader.restkey = rest_key

    missing_counts = [0 for _ in headers]
    malformed_rows: list[dict[str, int]] = []
    row_count = 0

    for row_count, row in enumerate(reader, start=1):
        values = [row.get(name) for name in internal_headers]
        for index, value in enumerate(values):
            if value is None or value == "":
                missing_counts[index] += 1

        extra = row.get(rest_key)
        actual_width = len(headers) - sum(value is None for value in values)
        if extra:
            actual_width += len(extra)
        if actual_width != len(headers):
            malformed_rows.append({
                "record": row_count,
                "expected_width": len(headers),
                "actual_width": actual_width,
            })

    positions: dict[str, list[int]] = {}
    for index, name in enumerate(headers, start=1):
        positions.setdefault(name, []).append(index)
    duplicate_headers = [
        {"name": name, "indices": indices}
        for name, indices in positions.items()
        if len(indices) > 1
    ]
    columns = [
        {"index": index, "name": name, "missing_count": missing_counts[index - 1]}
        for index, name in enumerate(headers, start=1)
    ]
    warnings: list[str] = []
    if original_headers is None:
        warnings.append("No header row found; the input is empty.")
    for duplicate in duplicate_headers:
        warnings.append(
            f"Duplicate header {duplicate['name']!r} at columns "
            + ", ".join(str(index) for index in duplicate["indices"])
            + "."
        )
    if malformed_rows:
        warnings.append(f"{len(malformed_rows)} data record(s) have a width different from the header.")

    return {
        "input": source,
        "encoding": encoding,
        "rows": row_count,
        "headers": headers,
        "columns": columns,
        "duplicate_headers": duplicate_headers,
        "malformed_rows": malformed_rows,
        "warnings": warnings,
    }


def inspect_file(path: str | Path, *, encoding: str = "utf-8-sig") -> dict[str, Any]:
    """Open and audit a CSV file using newline-safe text handling."""
    with open(path, "r", encoding=encoding, newline="") as stream:
        return inspect_stream(stream, source=str(path), encoding=encoding)


def finding_count(report: dict[str, Any]) -> int:
    """Count structural or missing-value findings for the CLI exit status."""
    return (
        sum(column["missing_count"] for column in report["columns"])
        + len(report["duplicate_headers"])
        + len(report["malformed_rows"])
        + int(not report["headers"])
    )


def _render_text(report: dict[str, Any]) -> str:
    # Paths can contain terminal control characters; repr keeps them visible
    # as escapes instead of letting an untrusted filename inject terminal output.
    lines = [f"CSV audit: {report['input']!r}", f"Data records: {report['rows']}"]
    if not report["headers"]:
        lines.append("Headers: none")
    else:
        lines.append("Headers: " + ", ".join(repr(name) for name in report["headers"]))
        lines.append("Missing values by column:")
        for column in report["columns"]:
            lines.append(f"  {column['index']}. {column['name']!r}: {column['missing_count']}")
    lines.append(f"Duplicate headers: {len(report['duplicate_headers'])}")
    lines.append(f"Malformed-width records: {len(report['malformed_rows'])}")
    for warning in report["warnings"]:
        lines.append(f"Warning: {warning}")
    return "\n".join(lines)


def _safe_error(path: str, exc: Exception) -> str:
    # Do not include decoder/parser exception text: it can expose input bytes.
    if isinstance(exc, FileNotFoundError):
        return f"Cannot open {path!r}: file not found."
    if isinstance(exc, PermissionError):
        return f"Cannot open {path!r}: permission denied."
    if isinstance(exc, UnicodeError):
        return f"Cannot decode {path!r} with the selected encoding."
    if isinstance(exc, csv.Error):
        if str(exc).startswith("field larger than field limit"):
            return f"Cannot parse {path!r} as CSV: a field exceeds Python's CSV field-size limit."
        return f"Cannot parse {path!r} as CSV: malformed CSV syntax."
    if isinstance(exc, OSError):
        return f"Cannot read {path!r}: operating-system I/O error."
    return f"Cannot audit {path!r}: {type(exc).__name__}."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="csv-inspector",
        description="Audit CSV structure and missing values without printing data-record cell contents.",
    )
    parser.add_argument("file", help="CSV file to inspect")
    parser.add_argument("--encoding", default="utf-8-sig", help="text encoding (default: utf-8-sig)")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="output format")
    args = parser.parse_args(argv)

    try:
        report = inspect_file(args.file, encoding=args.encoding)
    except (OSError, UnicodeError, csv.Error, LookupError, ValueError) as exc:
        message = _safe_error(args.file, exc)
        if args.format == "json":
            print(json.dumps({"input": args.file, "error": message}, ensure_ascii=False))
        else:
            print(f"Error: {message}", file=sys.stderr)
        return EXIT_ERROR

    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_render_text(report))
    return EXIT_FINDINGS if finding_count(report) else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
