"""Published report week_end values and coverage-gap helpers."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_data() -> dict:
    text = (ROOT / "data.js").read_text(encoding="utf-8")
    body = text.split("=", 1)[1].strip()
    if body.endswith(";"):
        body = body[:-1]
    return json.loads(body)


class PublishedReportsTest(unittest.TestCase):
    def test_reports_publish_week_end_without_changing_incident_tuples(self) -> None:
        data = _load_data()
        self.assertEqual(len(data["incidents"][0]), 8)
        self.assertEqual(len(data["reports"]), data["meta"]["total_weeks"])
        self.assertEqual(data["meta"]["last_week_end"], data["reports"][-1][1])
        self.assertEqual(data["reports"][0][0], data["meta"]["first_week"])
        self.assertEqual(data["reports"][-1][0], data["meta"]["last_week"])
        for start, end, report_id in data["reports"]:
            self.assertRegex(start, r"^\d{4}-\d{2}-\d{2}$")
            self.assertRegex(end, r"^\d{4}-\d{2}-\d{2}$")
            self.assertGreaterEqual(end, start)
            self.assertIsInstance(report_id, int)

    def test_homepage_and_sources_load_coverage_helpers(self) -> None:
        index = (ROOT / "index.html").read_text(encoding="utf-8")
        sources = (ROOT / "sources.html").read_text(encoding="utf-8")
        self.assertIn('src="assets/analytics.js"', index)
        self.assertIn('id="yoy-cards"', index)
        self.assertIn("Year-over-year by category", index)
        self.assertIn("All reported incidents", index)
        self.assertIn('id="from-month"', index)
        self.assertIn('id="to-month"', index)
        self.assertIn("Download filtered CSV", index)
        self.assertIn("history.replaceState", index)
        self.assertIn("Coverage notes", index)
        self.assertIn('src="assets/analytics.js"', sources)
        self.assertIn("coverage-gaps", sources)
        self.assertTrue((ROOT / "assets" / "analytics.js").is_file())


class CoverageHelperTest(unittest.TestCase):
    def test_gaps_percent_and_leap_day_windows(self) -> None:
        script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");
const context = { window: {}, console };
vm.createContext(context);
vm.runInContext(fs.readFileSync("assets/analytics.js", "utf8"), context);
const A = context.window.WESTU_ANALYTICS;
const coverage = A.buildCoverage([
  ["2021-06-18", "2021-08-27", 1],
  ["2021-11-04", "2021-11-10", 2]
]);
assert.strictEqual(JSON.stringify(A.coverageGaps(coverage)), JSON.stringify([
  { start: "2021-08-28", end: "2021-11-03" }
]));
assert.strictEqual(A.periodHasGap(coverage, "2021-06-18", "2021-08-27"), false);
assert.strictEqual(A.periodHasGap(coverage, "2021-08-01", "2021-08-31"), true);
assert.strictEqual(A.sameMonthDay("2024-02-29", 2023), "2023-02-28");
assert.strictEqual(A.sameMonthDay("2024-02-29", 2024), "2024-02-29");
assert.strictEqual(A.parseRecordedTime("").status, "blank");
assert.strictEqual(A.parseRecordedTime("10:05").status, "unclear");
assert.strictEqual(A.parseRecordedTime("85:50 PM").status, "unclear");
assert.strictEqual(A.parseRecordedTime("12:00 AM").hour, 0);
assert.strictEqual(A.parseRecordedTime("12:15 PM").hour, 12);
assert.strictEqual(A.parseRecordedTime("1:26 PM").hour, 13);
const hidden = A.changeText(10, 0, false);
assert.strictEqual(hidden.percent, null);
const gapped = A.changeText(12, 10, true);
assert.strictEqual(gapped.percent, null);
const shown = A.changeText(12, 10, false);
assert.ok(shown.text.includes("%"));
const windows = A.yoyWindows({
  reports: [["2026-12-17", "2026-12-29", 9]],
  meta: { last_week_end: "2026-12-29" },
  year: ""
});
assert.strictEqual(windows.currentStart, "2026-01-01");
assert.strictEqual(windows.currentEnd, "2026-12-29");
assert.strictEqual(windows.prevStart, "2025-01-01");
assert.strictEqual(windows.prevEnd, "2025-12-29");
const selected = A.yoyWindows({
  reports: [["2026-12-17", "2026-12-29", 9]],
  meta: { last_week_end: "2026-12-29" },
  year: "2024"
});
assert.strictEqual(selected.currentEnd, "2024-12-31");
assert.strictEqual(selected.prevEnd, "2023-12-31");
const month = A.bucketCoverage(coverage, "2021-09", "month", coverage.first, coverage.last);
assert.strictEqual(month.incomplete, true);
"""
        result = subprocess.run(
            ["node", "-e", script],
            check=False,
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


if __name__ == "__main__":
    unittest.main()
