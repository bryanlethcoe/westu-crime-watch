"""Quiet-day placeholders are not incidents. A blank offense cell is."""

from __future__ import annotations

import csv
import importlib
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

scrape_westu = importlib.import_module("scrape_westu")
offense_normalize = importlib.import_module("offense_normalize")
publish = importlib.import_module("publish")

PLUMB = (
    "An officer conducted a traffic stop in the 2800 block of Plumb. "
    "Upon contact with the driver, it was found that they intentionally "
    "placed license plates registered to a different vehicle onto the one "
    "they were currently driving."
)

QUIET_PHRASES = [
    "No Reported Offense",
    "No reported Offense",
    "No Offense Reported",
    "No Crime Reported",
    "No crimes reported.",
    "No reported response",
    "No Offences/Offence",
    "No Offence",
    "No Offenses Reported",
    "No Report",
    "No reported offense",
    "none",
    "N/A",
]


def _table(rows):
    body = []
    for row in rows:
        cells = "".join("<td>%s</td>" % cell for cell in row)
        body.append("<tr>%s</tr>" % cells)
    return "<table>%s</table>" % "".join(body)


class QuietDayFilterTest(unittest.TestCase):
    def test_known_placeholder_phrases_are_skipped(self):
        for phrase in QUIET_PHRASES:
            hits = scrape_westu.extract_inline_incidents(
                _table([["12/19/24", phrase]]))
            self.assertEqual(hits, [], phrase)

    def test_timestamp_is_stripped_before_the_phrase_check(self):
        stamped = [
            ["08/10/23", "3:01 PM", "No Reported Offense"],
            ["08/10/23 12:56 PM", "No Report"],
            ["11/04/21", "No crimes reported."],
            ["07/14/22 10:36 PM", "No reported response"],
        ]
        for row in stamped:
            hits = scrape_westu.extract_inline_incidents(_table([row]))
            self.assertEqual(hits, [], row)

    def test_case_number_keeps_a_row_even_when_the_offense_cell_is_blank(self):
        html = _table([["06/14/26", "03:32 AM", "26-0339", "", PLUMB]])
        hits = scrape_westu.extract_inline_incidents(html, 2026)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["case_number"], "26-0339")
        self.assertEqual(hits[0]["offense"], "")
        self.assertIn("2800 block of Plumb", hits[0]["summary"])

    def test_phrase_with_a_case_number_is_not_a_placeholder(self):
        self.assertFalse(scrape_westu.is_quiet_day_placeholder(
            "24-1000", "No Reported Offense", "Kept because it has a case number."))
        html = _table([
            ["12/19/24", "24-1000", "No Reported Offense", "Kept because it has a case number."],
        ])
        hits = scrape_westu.extract_inline_incidents(html, 2024)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["case_number"], "24-1000")

    def test_real_incident_without_a_case_number_is_kept(self):
        summary = (
            "An officer was dispatched to the West University Place Police "
            "Department in reference to a disturbance that had already occurred."
        )
        self.assertFalse(scrape_westu.is_quiet_day_placeholder(
            None, "Assault", summary))
        self.assertFalse(scrape_westu.is_quiet_day_placeholder(
            "", "2-0765",
            "Possession of a Controlled Substance An officer conducted a traffic stop."))
        self.assertFalse(scrape_westu.is_quiet_day_placeholder(
            None, "BMV", "No reported items were taken."))
        self.assertFalse(scrape_westu.is_quiet_day_placeholder(
            None, "No Driver's License", "An officer conducted a traffic stop."))
        html = _table([["08/15/24 8:27 AM", "Assault", summary]])
        hits = scrape_westu.extract_inline_incidents(html, 2024)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["offense"], "Assault")
        self.assertIn("dispatched", hits[0]["summary"])

    def test_phrase_inside_a_real_narrative_is_not_the_whole_row(self):
        summary = "The narrative mentions No Reported Offense and then describes a package."
        self.assertFalse(scrape_westu.is_quiet_day_placeholder(None, "Theft", summary))

    def test_publish_filter_matches_the_scraper(self):
        self.assertFalse(publish.include_incident(None, "", "No Crime Reported"))
        self.assertFalse(publish.include_incident("", "", "No Report"))
        self.assertTrue(publish.include_incident("26-0339", "", PLUMB))


class BlankOffenseTest(unittest.TestCase):
    def test_blank_offense_is_offense_not_listed(self):
        self.assertEqual(
            offense_normalize.normalize("", PLUMB),
            ["Offense Not Listed"])
        self.assertNotIn("No Reported Offense", offense_normalize.CATEGORIES)
        self.assertIn("Offense Not Listed", offense_normalize.CATEGORIES)

    def test_blank_offense_is_not_inferred_from_the_narrative(self):
        cats = offense_normalize.normalize("", PLUMB)
        self.assertNotIn("Traffic Violations", cats)
        self.assertNotIn("Theft", cats)

    def test_a_posted_offense_still_normalizes(self):
        self.assertEqual(offense_normalize.normalize("Theft", PLUMB), ["Theft"])

    def test_ampersand_is_part_of_fsgi_not_a_separator(self):
        self.assertEqual(
            offense_normalize.normalize("Failure to Stop & Give Information"),
            ["Minor Accident / FSGI"],
        )

    def test_a_space_inside_a_synonym_still_matches(self):
        self.assertEqual(offense_normalize.normalize("purs uit"), ["Evading / Pursuit"])


class PdfCacheTest(unittest.TestCase):
    def test_cache_directory_is_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "pdfs")
            self.assertFalse(os.path.exists(missing))
            path = scrape_westu.cache_pdf(2070, 12203, b"%PDF-1.4\n", dest_dir=missing)
            self.assertTrue(os.path.isfile(path))
            self.assertEqual(os.path.basename(path), "2070_12203.pdf")
            self.assertTrue(path.startswith(missing))


class PlaceholderPurgeTest(unittest.TestCase):
    def test_purge_removes_placeholders_and_keeps_the_blank_offense_case(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript(scrape_westu.SCHEMA)
        conn.execute(
            "INSERT INTO reports (newsflash_id, title, incident_count) VALUES (1, 'week', 2)")
        conn.execute(
            """INSERT INTO incidents
               (newsflash_id, incident_date, case_number, offense, summary)
               VALUES (1, '2021-06-19', NULL, '', 'No Crime Reported')""")
        conn.execute(
            """INSERT INTO incidents
               (newsflash_id, incident_date, incident_time, case_number, offense, summary)
               VALUES (1, '2026-06-14', '03:32 AM', '26-0339', '', ?)""",
            (PLUMB,))
        removed = scrape_westu.delete_quiet_day_placeholders(conn)
        self.assertEqual(removed, 1)
        left = list(conn.execute("SELECT case_number, offense FROM incidents"))
        self.assertEqual(left, [("26-0339", "")])
        count = conn.execute("SELECT incident_count FROM reports").fetchone()[0]
        self.assertEqual(count, 1)
        conn.close()


class PublishedDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (ROOT / "data.csv").open(encoding="utf-8", newline="") as handle:
            cls.csv_text = handle.read()
        cls.js_text = (ROOT / "data.js").read_text(encoding="utf-8")
        cls.rows = list(csv.DictReader(io.StringIO(cls.csv_text, newline="")))

    def test_crime_db_has_no_quiet_day_placeholders(self):
        conn = sqlite3.connect("file:%s?mode=ro" % (ROOT / "data" / "crime.db"), uri=True)
        bad = [
            row for row in conn.execute(
                "SELECT id, case_number, offense, summary FROM incidents")
            if scrape_westu.is_quiet_day_placeholder(row[1], row[2] or "", row[3] or "")
        ]
        conn.close()
        self.assertEqual(bad, [])

    def test_case_26_0339_is_offense_not_listed(self):
        conn = sqlite3.connect("file:%s?mode=ro" % (ROOT / "data" / "crime.db"), uri=True)
        stored = conn.execute(
            "SELECT offense, incident_date, summary FROM incidents WHERE case_number='26-0339'"
        ).fetchone()
        conn.close()
        self.assertIsNotNone(stored)
        self.assertEqual(stored[0], "")
        self.assertEqual(stored[1], "2026-06-14")
        self.assertIn("2800 block of Plumb", stored[2])

        matches = [row for row in self.rows if row["case_number"] == "26-0339"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["categories"], "Offense Not Listed")
        self.assertEqual(matches[0]["offense_raw"], "")
        self.assertEqual(matches[0]["report_id"], "2070")
        self.assertIn("2800 block of Plumb", matches[0]["summary"])

    def test_no_reported_offense_is_not_published(self):
        self.assertIsNone(re.search(r"no reported offense", self.js_text, re.I))
        self.assertIsNone(re.search(r"no reported offense", self.csv_text, re.I))
        payload = self.js_text.split("=", 1)[1].strip()
        if payload.endswith(";"):
            payload = payload[:-1]
        data = json.loads(payload)
        self.assertNotIn("No Reported Offense", data["categories"])
        self.assertIn("Offense Not Listed", data["categories"])
        for row in self.rows:
            self.assertFalse(scrape_westu.is_quiet_day_placeholder(
                row["case_number"], row["offense_raw"], row["summary"]))


if __name__ == "__main__":
    unittest.main()
