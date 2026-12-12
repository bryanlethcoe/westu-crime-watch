"""The data contract must reject the shifted CSV header that shipped in git."""

from __future__ import annotations

import csv
import importlib.util
import io
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_data", ROOT / "scripts" / "check_data.py")
assert _spec is not None and _spec.loader is not None
check_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_data)

# Column positions from the first incident since the initial commit.
# The summary text below is shortened; the field positions are the ones that shipped.
# Report id 1327 sits where a 7-column header thinks the raw offense is.
HISTORICAL_ROW = [
    "2021-12-16",
    "2020-12-28",
    "",
    "21-0855",
    "1327",
    "Identity Theft",
    "Fraud / Identity Theft",
    "An officer was dispatched to 3900 block of Coleridge in regards to an identity theft.",
]

MIN_DATA = {
    "meta": {
        "total_incidents": 1,
        "total_weeks": 1,
        "first_week": "2021-12-16",
        "last_week": "2021-12-16",
    },
    "categories": ["Fraud / Identity Theft"],
    "offenses": ["Identity Theft"],
    "summaries": [HISTORICAL_ROW[-1]],
    "weeks": [["2021-12-16", 1]],
    "incidents": [
        ["2020-12-28", "", "21-0855", 0, [0], 0, "2021-12-16", 1327]
    ],
}


def _reader_row(header: list[str], row: list[str]) -> dict:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerow(row)
    out.seek(0)
    return next(csv.DictReader(out))


class DataContractTest(unittest.TestCase):
    def test_historical_shifted_header_is_rejected(self):
        with self.assertRaises(check_data.ContractError) as caught:
            check_data.explain_header(list(check_data.SHIFTED_HEADER))
        message = str(caught.exception)
        self.assertIn("report_id", message)
        self.assertIn("between case_number and offense_raw", message)
        self.assertIn("Do not append it at the end", message)

    def test_historical_row_reads_report_id_as_the_offense(self):
        """DictReader on the shipped header names the report id 'offense_raw'."""
        parsed = _reader_row(check_data.SHIFTED_HEADER, HISTORICAL_ROW)
        self.assertEqual(parsed["offense_raw"], "1327")
        self.assertEqual(parsed["categories"], "Identity Theft")
        self.assertEqual(parsed["summary"], "Fraud / Identity Theft")
        self.assertNotIn("report_id", parsed)

    def test_report_id_appended_at_the_end_is_rejected(self):
        header = check_data.SHIFTED_HEADER + ["report_id"]
        with self.assertRaises(check_data.ContractError) as caught:
            check_data.explain_header(header)
        self.assertIn("wrong position", str(caught.exception))
        self.assertIn("5th", str(caught.exception))

    def test_canonical_header_round_trips_the_historical_incident(self):
        parsed = _reader_row(check_data.CANONICAL_HEADER, HISTORICAL_ROW)
        self.assertEqual(parsed["report_id"], "1327")
        self.assertEqual(parsed["offense_raw"], "Identity Theft")
        self.assertEqual(parsed["categories"], "Fraud / Identity Theft")
        self.assertTrue(parsed["summary"].startswith("An officer was dispatched"))
        check_data.check_pair(check_data.CANONICAL_HEADER, [HISTORICAL_ROW], MIN_DATA)

    def test_csv_value_that_disagrees_with_data_js_is_rejected(self):
        bad = list(HISTORICAL_ROW)
        bad[3] = "26-9999"
        with self.assertRaises(check_data.ContractError) as caught:
            check_data.check_pair(check_data.CANONICAL_HEADER, [bad], MIN_DATA)
        message = str(caught.exception)
        self.assertIn("case_number", message)
        self.assertIn("26-9999", message)
        self.assertIn("Regenerate", message)

    def test_repo_csv_and_data_js_match(self):
        check_data.check_repo(ROOT)


if __name__ == "__main__":
    unittest.main()
