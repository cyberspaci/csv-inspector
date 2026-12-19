from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import csv_inspector  # noqa: E402


class InspectStreamTests(unittest.TestCase):
    def inspect(self, text: str):
        return csv_inspector.inspect_stream(io.StringIO(text, newline=""))

    def test_empty_file_has_no_header_and_no_rows(self):
        report = self.inspect("")
        self.assertEqual(report["rows"], 0)
        self.assertEqual(report["headers"], [])
        self.assertEqual(report["columns"], [])
        self.assertEqual(csv_inspector.finding_count(report), 1)

    def test_header_only_has_zero_data_rows(self):
        report = self.inspect("id,name\n")
        self.assertEqual(report["rows"], 0)
        self.assertEqual(report["headers"], ["id", "name"])
        self.assertEqual([c["missing_count"] for c in report["columns"]], [0, 0])
        self.assertEqual(csv_inspector.finding_count(report), 0)

    def test_clean_records_report_headers_and_count(self):
        report = self.inspect("id,name\n1,Ada\n2,Lin\n")
        self.assertEqual(report["rows"], 2)
        self.assertEqual(report["headers"], ["id", "name"])
        self.assertEqual([c["missing_count"] for c in report["columns"]], [0, 0])
        self.assertEqual(report["malformed_rows"], [])

    def test_empty_cells_count_as_missing_without_exposing_values(self):
        report = self.inspect("email,note\nprivate@example.test,\n,TOP-SECRET\n")
        self.assertEqual([c["missing_count"] for c in report["columns"]], [1, 1])
        rendered = csv_inspector._render_text(report)
        self.assertNotIn("private@example.test", rendered)
        self.assertNotIn("TOP-SECRET", rendered)

    def test_short_and_long_records_are_reported(self):
        report = self.inspect("a,b,c\n1,2\n3,4,5,6\n")
        self.assertEqual(report["rows"], 2)
        self.assertEqual(report["malformed_rows"], [
            {"record": 1, "expected_width": 3, "actual_width": 2},
            {"record": 2, "expected_width": 3, "actual_width": 4},
        ])
        self.assertEqual([c["missing_count"] for c in report["columns"]], [0, 0, 1])

    def test_duplicate_headers_keep_per_position_counts(self):
        report = self.inspect("x,x,y\n,filled,ok\nnext,,fine\n")
        self.assertEqual(report["duplicate_headers"], [{"name": "x", "indices": [1, 2]}])
        self.assertEqual([c["missing_count"] for c in report["columns"]], [1, 1, 0])

    def test_header_named_like_internal_key_is_safe(self):
        header = "__csv_inspector_column_0__"
        report = self.inspect(f"{header},z\nvalue,ok\n")
        self.assertEqual(report["rows"], 1)
        self.assertEqual(report["headers"], [header, "z"])
        self.assertEqual(report["columns"][0]["missing_count"], 0)

    def test_quoted_commas_and_quotes_are_parsed(self):
        report = self.inspect('name,note\nAda,"likes, commas"\n"Jo ""JJ""",ok\n')
        self.assertEqual(report["rows"], 2)
        self.assertEqual(report["malformed_rows"], [])

    def test_quoted_newline_is_one_logical_record(self):
        report = self.inspect('id,note\n1,"first line\nsecond line"\n2,done\n')
        self.assertEqual(report["rows"], 2)
        self.assertEqual(report["malformed_rows"], [])

    def test_header_with_duplicate_empty_names_is_warned(self):
        report = self.inspect(",,value\na,b,c\n")
        self.assertEqual(report["duplicate_headers"], [{"name": "", "indices": [1, 2]}])
        self.assertTrue(any("Duplicate header" in w for w in report["warnings"]))

    def test_restkey_collision_does_not_hide_extra_values(self):
        key = "__csv_inspector_extra_fields__"
        report = self.inspect(f"a,{key}\n1,2,3\n")
        self.assertEqual(report["malformed_rows"][0]["actual_width"], 3)

    def test_stream_source_and_encoding_are_included(self):
        report = csv_inspector.inspect_stream(io.StringIO("a\n1\n"), source="fixture.csv", encoding="utf-8")
        self.assertEqual(report["input"], "fixture.csv")
        self.assertEqual(report["encoding"], "utf-8")

    def test_text_report_escapes_control_characters_in_source_path(self):
        report = csv_inspector.inspect_stream(
            io.StringIO("a\n1\n"), source="\x1b[31mfile\nforged", encoding="utf-8"
        )
        rendered = csv_inspector._render_text(report)
        self.assertNotIn("\x1b", rendered)
        self.assertNotIn("\nforged", rendered)
        self.assertIn(r"\x1b[31mfile\nforged", rendered)


class FileAndCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "input.csv"

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "csv_inspector.py"), *map(str, args)],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_utf8_bom_is_accepted_by_default(self):
        self.path.write_bytes("\ufeffname\nZoë\n".encode("utf-8"))
        report = csv_inspector.inspect_file(self.path)
        self.assertEqual(report["headers"], ["name"])
        self.assertEqual(report["rows"], 1)

    def test_user_selected_legacy_encoding(self):
        self.path.write_bytes("name\nAndré\n".encode("cp1252"))
        report = csv_inspector.inspect_file(self.path, encoding="cp1252")
        self.assertEqual(report["rows"], 1)
        self.assertEqual(report["encoding"], "cp1252")

    def test_decode_failure_is_error_and_does_not_echo_bytes(self):
        self.path.write_bytes(b"name\n\xffSENSITIVE\n")
        result = self.run_cli(self.path, "--format", "json")
        self.assertEqual(result.returncode, csv_inspector.EXIT_ERROR)
        payload = json.loads(result.stdout)
        self.assertIn("error", payload)
        self.assertNotIn("SENSITIVE", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_json_output_has_machine_readable_report_and_findings_exit(self):
        self.path.write_text("a,b\nSUPERSECRET,\n", encoding="utf-8")
        result = self.run_cli(self.path, "--format", "json")
        self.assertEqual(result.returncode, csv_inspector.EXIT_FINDINGS)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["rows"], 1)
        self.assertEqual(payload["columns"][1]["missing_count"], 1)
        self.assertNotIn("SUPERSECRET", result.stdout)

    def test_clean_cli_exit_is_zero_and_text_hides_cells(self):
        self.path.write_text("name\nSENSITIVE-CELL\n", encoding="utf-8")
        result = self.run_cli(self.path)
        self.assertEqual(result.returncode, csv_inspector.EXIT_OK)
        self.assertIn("Data records: 1", result.stdout)
        self.assertNotIn("SENSITIVE-CELL", result.stdout)

    def test_missing_file_returns_error_code_and_json(self):
        absent = Path(self.temp.name) / "missing.csv"
        result = self.run_cli(absent, "--format", "json")
        self.assertEqual(result.returncode, csv_inspector.EXIT_ERROR)
        self.assertIn("file not found", json.loads(result.stdout)["error"])

    def test_strict_csv_syntax_error_is_reported_without_echoing_content(self):
        self.path.write_text('a,b\n1,"unterminated SECRET\n', encoding="utf-8")
        result = self.run_cli(self.path, "--format", "json")
        self.assertEqual(result.returncode, csv_inspector.EXIT_ERROR)
        self.assertNotIn("SECRET", result.stdout)
        self.assertIn("malformed CSV syntax", json.loads(result.stdout)["error"])

    def test_oversized_field_has_a_specific_safe_error(self):
        value = "SECRET_FIELD_" + ("x" * (csv.field_size_limit() + 1))
        self.path.write_text(f"a\n{value}\n", encoding="utf-8")
        result = self.run_cli(self.path, "--format", "json")
        self.assertEqual(result.returncode, csv_inspector.EXIT_ERROR)
        self.assertIn("field-size limit", json.loads(result.stdout)["error"])
        self.assertNotIn("SECRET_FIELD_", result.stdout)


if __name__ == "__main__":
    unittest.main()
