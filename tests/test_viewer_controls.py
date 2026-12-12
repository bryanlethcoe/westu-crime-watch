"""Category filter is a dropdown, and the trend chart can change period."""

from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DISCLAIMER = (
    "<strong>Unofficial community project.</strong> Data is scraped from publicly posted "
    "West University Place PD weekly crime reports. Listed incidents are alleged offenses "
    "reported to police; they are not evidence of guilt, and not all reported incidents "
    "result in charges. This site is not affiliated with or endorsed by the City of "
    "West University Place or its police department."
)

FUNCTIONS = [
    "pad2",
    "nextMonth",
    "nextQuarter",
    "bucketOf",
    "fillBuckets",
    "countBuckets",
    "periodTitle",
    "periodNote",
    "monthShort",
    "monthFull",
    "fullDate",
    "fullMonth",
    "tickLabel",
    "tooltipText",
    "chooseTicks",
    "categorySummary",
    "incidentMatchesCategories",
]


def _extract_function(html: str, name: str) -> str:
    match = re.search(rf"function {name}\s*\(", html)
    if not match:
        raise AssertionError(f"index.html is missing function {name}")
    brace = html.find("{", match.end())
    depth = 0
    for index in range(brace, len(html)):
        char = html[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return html[match.start():index + 1]
    raise AssertionError(f"function {name} is missing its closing brace")


class ViewerControlsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")

    def test_disclaimer_is_intact(self) -> None:
        self.assertIn(DISCLAIMER, self.html)

    def test_category_dropdown_replaces_pills(self) -> None:
        self.assertIn('id="category"', self.html)
        self.assertIn('aria-haspopup="true"', self.html)
        self.assertIn('aria-expanded="false"', self.html)
        self.assertIn('type="checkbox"', self.html)
        self.assertIn('id="category-all"', self.html)
        self.assertIn('id="category-clear"', self.html)
        self.assertIn("All categories", self.html)
        self.assertIn("state.cats.clear()", self.html)
        self.assertIn("incidentMatchesCategories", self.html)
        self.assertIn('e.key === "Escape"', self.html)
        self.assertNotIn('class="chips"', self.html)
        self.assertNotIn('class="chip', self.html)
        self.assertNotIn("renderCatChips", self.html)
        self.assertNotIn("<select id=\"category\"", self.html)

    def test_period_selector_offers_week_month_quarter_year(self) -> None:
        for period in ("week", "month", "quarter", "year"):
            self.assertIn(f'data-period="{period}"', self.html)
        self.assertIn("Incidents per week", self.html)
        self.assertIn("Incidents per month", self.html)
        self.assertIn("Incidents per quarter", self.html)
        self.assertIn("Incidents per year", self.html)
        self.assertIn("svg.chart[hidden]", self.html)
        self.assertIn('trendEl.setAttribute("hidden", "")', self.html)
        self.assertNotIn("trendEl.hidden", self.html)

    def test_buckets_follow_period_and_leave_gaps_only_on_the_calendar(self) -> None:
        source = "\n".join(_extract_function(self.html, name) for name in FUNCTIONS)
        script = source + r"""
const assert = require("assert");
const rows = [
  { date: "2024-01-15", week: "2024-01-11" },
  { date: "2024-01-22", week: "2024-01-18" },
  { date: "2024-03-02", week: "2024-01-18" },
  { date: "", week: "2024-04-01" },
  { date: "2025-01-05", week: "" }
];
assert.deepStrictEqual(countBuckets([], "month"), []);
assert.deepStrictEqual(countBuckets(rows, "week"), [
  { key: "2024-01-11", n: 1 },
  { key: "2024-01-18", n: 2 },
  { key: "2024-04-01", n: 1 }
]);
const months = countBuckets(rows, "month");
assert.strictEqual(months[0].key, "2024-01");
assert.strictEqual(months[0].n, 2);
assert.strictEqual(months[1].key, "2024-02");
assert.strictEqual(months[1].n, 0);
assert.strictEqual(months[2].key, "2024-03");
assert.strictEqual(months[2].n, 1);
assert.strictEqual(months[months.length - 1].key, "2025-01");
assert.strictEqual(months[months.length - 1].n, 1);
assert.ok(months.every((bucket, index) => index === 0 || bucket.key > months[index - 1].key));
assert.strictEqual(months.filter((bucket) => bucket.key === "2024-12")[0].n, 0);
const quarters = countBuckets(rows, "quarter");
assert.deepStrictEqual(quarters.map((bucket) => bucket.key), [
  "2024-Q1", "2024-Q2", "2024-Q3", "2024-Q4", "2025-Q1"
]);
assert.deepStrictEqual(quarters.map((bucket) => bucket.n), [3, 0, 0, 0, 1]);
assert.deepStrictEqual(countBuckets(rows, "year"), [
  { key: "2024", n: 3 },
  { key: "2025", n: 1 }
]);
assert.strictEqual(bucketOf({ date: "2024-11-05", week: "2024-12-01" }, "month"), "2024-11");
assert.strictEqual(bucketOf({ date: "2024-11-05", week: "2024-12-01" }, "week"), "2024-12-01");
assert.strictEqual(bucketOf({ date: "2024-11-05", week: "2024-12-01" }, "quarter"), "2024-Q4");
assert.strictEqual(periodTitle("week"), "Incidents per week");
assert.strictEqual(periodTitle("month"), "Incidents per month");
assert.strictEqual(periodTitle("quarter"), "Incidents per quarter");
assert.strictEqual(periodTitle("year"), "Incidents per year");
assert.ok(periodNote("week").includes("published weekly report"));
assert.ok(periodNote("month").includes("incident date"));
assert.ok(periodNote("quarter").includes("filters above"));
assert.strictEqual(tooltipText("2024-01-18", "week", 2), "Week of January 18, 2024: 2 incidents");
assert.strictEqual(tooltipText("2024-03", "month", 1), "March 2024: 1 incident");
assert.strictEqual(tooltipText("2024-Q1", "quarter", 0), "Q1 2024: 0 incidents");
assert.strictEqual(tooltipText("2025", "year", 4), "2025: 4 incidents");
assert.strictEqual(tickLabel("2024-01-18", "week", "", true), "Jan 18, 2024");
assert.strictEqual(tickLabel("2024-03-02", "week", "2024-01-18", true), "Mar 2");
assert.strictEqual(tickLabel("2024-06", "month", "", false), "Jun 2024");
assert.strictEqual(tickLabel("2024-09", "month", "2024-06", false), "Sep");
assert.strictEqual(tickLabel("2024-Q1", "quarter", "", false), "Q1 2024");
assert.strictEqual(tickLabel("2024-Q3", "quarter", "2024-Q1", false), "Q3");
assert.strictEqual(tickLabel("2024", "year", "", false), "2024");
assert.deepStrictEqual(chooseTicks(0, 800, 72), []);
assert.deepStrictEqual(chooseTicks(1, 800, 72), [0]);
const yearTicks = chooseTicks(7, 800, 44);
assert.strictEqual(yearTicks[0], 0);
assert.strictEqual(yearTicks[yearTicks.length - 1], 6);
assert.strictEqual(yearTicks.length, 7);
assert.strictEqual(categorySummary([]), "All categories");
assert.strictEqual(categorySummary(["Burglary"]), "Burglary");
assert.strictEqual(categorySummary(["Burglary", "Theft"]), "2 categories");
assert.strictEqual(categorySummary(["Assault", "Drugs", "Theft"]), "3 categories");
assert.strictEqual(incidentMatchesCategories([1, 4], []), true);
assert.strictEqual(incidentMatchesCategories([1, 4], [4]), true);
assert.strictEqual(incidentMatchesCategories([1, 4], [2, 9]), false);
assert.strictEqual(incidentMatchesCategories([0], [0, 2]), true);
assert.strictEqual(incidentMatchesCategories([], [1]), false);
assert.strictEqual(incidentMatchesCategories([3, 8], [8, 3]), true);
"""
        result = subprocess.run(
            ["node", "-e", script],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


if __name__ == "__main__":
    unittest.main()
