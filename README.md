# csv-inspector

A dependency-free Python 3 command-line utility for auditing CSV structure and missing values. It reports record counts, headers, empty/missing cells per column, duplicate headers, and rows whose field count differs from the header. It never prints data-record cell values. Header labels and the input path are included in reports, so avoid sharing a report if those identifiers are sensitive.

## Requirements

- Python 3.10 or newer (standard library only)
- No package installation or network access required

## Usage

```sh
python3 csv_inspector.py path/to/data.csv
python3 csv_inspector.py examples/sample.csv --format json
python3 csv_inspector.py export.csv --encoding cp1252
```

The default encoding is `utf-8-sig`, which accepts ordinary UTF-8 and UTF-8 files with a byte-order mark. Choose `--encoding` for another text encoding. Files are opened with newline handling suitable for quoted fields containing line breaks. CSV quoting is interpreted by Python's standard `csv` module, including its default field-size limit; inputs exceeding that limit fail with an error rather than a partial report.

### Text report

```text
CSV audit: 'examples/sample.csv'
Data records: 3
Headers: 'order_id', 'customer', 'notes'
Missing values by column:
  1. 'order_id': 0
  2. 'customer': 1
  3. 'notes': 1
Duplicate headers: 0
Malformed-width records: 0
```

### JSON report

`--format json` emits a JSON object with `input`, `encoding`, `rows`, `headers`, `columns` (one entry per header position), `duplicate_headers`, `malformed_rows`, and `warnings`. A missing cell is an empty field (`""`) or a field omitted at the end of a short record; whitespace-only cells are not considered empty. Duplicate header positions are preserved separately in `columns`, even though their names repeat. Record numbers in `malformed_rows` are 1-based data-record numbers, not physical line numbers; a quoted newline remains part of one record.

Data-record cell values are not included in text or JSON reports. Header labels and the input path are included so the report can identify columns and source. Text output escapes control characters in the displayed path to prevent terminal-control injection.

## Exit codes

- `0`: no findings
- `1`: one or more empty/missing cells, duplicate headers, malformed-width records, or an input with no header row
- `2`: input/encoding/CSV syntax or field-size error, or command-line usage error

On an input error, `--format json` writes a machine-readable object containing `input` and `error` to stdout. Error messages are intentionally generic and do not include CSV data.

## Tests

Run the offline standard-library test suite:

```sh
python3 -m unittest discover -s tests -v
```

The tests use temporary fixtures and require no network or external dependencies.
