"""The viewer must unpack an incident tuple in one function, not in a comment."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_fields", ROOT / "scripts" / "check_fields.py")
assert _spec is not None and _spec.loader is not None
check_fields = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_fields)

# The inline comment and the r[n] reads that shipped with the viewer.
SHIPPED = """
  // ---- derived indexes -------------------------------------------------
  var incidents = D.incidents; // [date, time, case, offIdx, catIdxs, sumIdx, week, rid]
  var y = r[0] ? r[0].slice(0, 4) : "unknown";
  r[4].forEach(function (ci) {});
  var hay = (D.offenses[r[3]] + " " + D.summaries[r[5]] + " " + r[2]);
  if (r[6]) weeks[r[6]] = 1;
  var rid = r[7];
"""

GOOD = """
  function fields(row) {
    return {
      date: row[0],
      time: row[1],
      caseNo: row[2],
      offense: row[3],
      categories: row[4],
      summary: row[5],
      week: row[6],
      report: row[7]
    };
  }
  var incidents = D.incidents.map(fields);
  var y = r.date ? r.date.slice(0, 4) : "unknown";
"""


class IncidentFieldsTest(unittest.TestCase):
    def test_shipped_comment_and_indexes_are_rejected(self):
        errors = check_fields.field_errors(SHIPPED)
        text = "\n".join(errors)
        self.assertIn("section banner", text)
        self.assertIn("comment restates the incident tuple", text)
        self.assertIn("function fields(row)", text)
        self.assertIn("r[0]", text)
        self.assertIn("outside function fields", text)

    def test_wrong_tuple_order_is_rejected(self):
        html = GOOD.replace("date: row[0]", "date: row[1]").replace("time: row[1]", "time: row[0]")
        errors = check_fields.field_errors(html)
        self.assertTrue(any("data.js tuple order" in error for error in errors), errors)

    def test_index_read_outside_fields_is_rejected(self):
        errors = check_fields.field_errors(GOOD + "\n  var date = r[0];\n")
        self.assertTrue(any("r[0]" in error and "outside function fields" in error for error in errors), errors)

    def test_named_fields_pass(self):
        self.assertEqual(check_fields.field_errors(GOOD), [])

    def test_index_html(self):
        errors = check_fields.field_errors((ROOT / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(errors, [], "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
