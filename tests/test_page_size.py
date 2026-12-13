"""Incidents table page size is 10, 25, 50, or 100, and 10 is the default."""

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
    "pageSizes",
    "defaultPageSize",
    "normalizePageSize",
    "pageWindow",
    "pageInfoText",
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


def _line_containing(html: str, needle: str) -> str:
    for line in html.splitlines():
        if needle in line:
            return line
    raise AssertionError(f"index.html is missing {needle}")


class PageSizeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")

    def test_disclaimer_is_intact(self) -> None:
        self.assertIn(DISCLAIMER, self.html)

    def test_selector_offers_10_25_50_100_and_defaults_to_10(self) -> None:
        self.assertIn('id="pagesize"', self.html)
        self.assertIn('for="pagesize"', self.html)
        self.assertIn("Rows per page", self.html)
        self.assertIn('aria-label="Rows per page"', self.html)
        self.assertIn('<option value="10" selected>10</option>', self.html)
        for size in ("25", "50", "100"):
            self.assertIn(f'<option value="{size}">{size}</option>', self.html)
        self.assertEqual(len(re.findall(r"<option\b[^>]*\bselected\b", self.html)), 1)
        self.assertIn("pageSize: defaultPageSize()", self.html)
        self.assertNotIn("var PAGE", self.html)

    def test_changing_page_size_resets_to_the_first_page(self) -> None:
        line = _line_containing(self.html, 'pageSizeEl.addEventListener("change"')
        handler = self.html[self.html.find(line):self.html.find("});", self.html.find(line)) + 3]
        self.assertIn("state.pageSize = normalizePageSize(pageSizeEl.value)", handler)
        self.assertIn("state.page = 0", handler)
        self.assertIn("renderTable(filtered())", handler)

    def test_reset_restores_the_default_page_size(self) -> None:
        line = _line_containing(self.html, 'getElementById("reset").addEventListener("click"')
        handler = self.html[self.html.find(line):self.html.find("});", self.html.find(line)) + 3]
        self.assertIn("state.page = 0", handler)
        self.assertIn("state.pageSize = defaultPageSize()", handler)
        self.assertIn('state.dir = "desc"', handler)
        self.assertIn('sortEl.value = "desc"', handler)
        self.assertNotIn("pageSizeEl.value", handler)

    def test_search_year_and_sort_reset_the_page_and_keep_page_size(self) -> None:
        needles = (
            'qEl.addEventListener("input"',
            'yearEl.addEventListener("change"',
            'sortEl.addEventListener("change"',
            'th.dataset.sort === "date"',
        )
        for needle in needles:
            line = _line_containing(self.html, needle)
            self.assertIn("state.page = 0", line)
            self.assertNotIn("pageSize", line)

    def test_category_changes_reset_the_page_and_keep_page_size(self) -> None:
        for name in ("toggleCategory", "clearCategories"):
            body = _extract_function(self.html, name)
            self.assertIn("state.page = 0", body)
            self.assertNotIn("pageSize", body)
        line = _line_containing(self.html, 'categoryListEl.addEventListener("change"')
        handler = self.html[self.html.find(line):self.html.find("});", self.html.find(line)) + 3]
        self.assertIn("state.page = 0", handler)
        self.assertNotIn("pageSize", handler)

    def test_table_render_uses_the_page_window(self) -> None:
        render = _extract_function(self.html, "render")
        table = _extract_function(self.html, "renderTable")
        self.assertIn("syncPageSize()", render)
        self.assertIn("syncPageSize()", table)
        self.assertIn("pageWindow(rows.length, state.page, state.pageSize)", table)
        self.assertIn("pageInfoText(rows.length, state.page, state.pageSize)", table)
        self.assertIn("rows.slice(win.start, win.end)", table)

    def test_page_window_counts_for_each_page_size(self) -> None:
        source = "\n".join(_extract_function(self.html, name) for name in FUNCTIONS)
        script = source + r"""
const assert = require("assert");
assert.deepStrictEqual(pageSizes(), [10, 25, 50, 100]);
assert.strictEqual(defaultPageSize(), 10);
[10, 25, 50, 100].forEach(function (size) {
  assert.strictEqual(normalizePageSize(size), size);
  assert.strictEqual(normalizePageSize(String(size)), size);
});
[0, 1, 15, 20, 75, 200, -10, NaN, null, undefined, "", "10px", "foo"].forEach(function (size) {
  assert.strictEqual(normalizePageSize(size), 10, String(size));
});

function visible(rowCount, page, size) {
  const win = pageWindow(rowCount, page, size);
  return win.end - win.start;
}
assert.strictEqual(visible(3081, 0, 10), 10);
assert.strictEqual(visible(3081, 0, 25), 25);
assert.strictEqual(visible(3081, 0, 50), 50);
assert.strictEqual(visible(3081, 0, 100), 100);
assert.strictEqual(visible(3081, 308, 10), 1);
assert.strictEqual(visible(3081, 30, 100), 81);
assert.strictEqual(visible(7, 0, 50), 7);
assert.strictEqual(visible(0, 2, 25), 0);

const first = pageWindow(100, 0, 10);
assert.strictEqual(first.page, 0);
assert.strictEqual(first.pages, 10);
assert.strictEqual(first.from, 1);
assert.strictEqual(first.to, 10);
assert.strictEqual(first.prevDisabled, true);
assert.strictEqual(first.nextDisabled, false);

const middle = pageWindow(100, 2, 25);
assert.strictEqual(middle.from, 51);
assert.strictEqual(middle.to, 75);
assert.strictEqual(middle.prevDisabled, false);
assert.strictEqual(middle.nextDisabled, false);

const last = pageWindow(100, 99, 25);
assert.strictEqual(last.page, 3);
assert.strictEqual(last.from, 76);
assert.strictEqual(last.to, 100);
assert.strictEqual(last.prevDisabled, false);
assert.strictEqual(last.nextDisabled, true);

const exact = pageWindow(10, 0, 10);
assert.strictEqual(exact.prevDisabled, true);
assert.strictEqual(exact.nextDisabled, true);

const empty = pageWindow(0, 4, 100);
assert.strictEqual(empty.page, 0);
assert.strictEqual(empty.from, 0);
assert.strictEqual(empty.to, 0);
assert.strictEqual(empty.prevDisabled, true);
assert.strictEqual(empty.nextDisabled, true);

assert.strictEqual(pageWindow(-3, -1, 15).page, 0);
assert.strictEqual(pageWindow(40, -4, "50").size, 50);
assert.strictEqual(pageWindow(40, 0, "nope").size, 10);

const dash = "\u2013";
assert.strictEqual(pageInfoText(0, 3, 10), "0 results");
assert.strictEqual(pageInfoText(40, 0, 10), "1" + dash + "10 of 40");
assert.strictEqual(pageInfoText(40, 1, 10), "11" + dash + "20 of 40");
assert.strictEqual(pageInfoText(40, 3, 10), "31" + dash + "40 of 40");
assert.strictEqual(pageInfoText(40, 9, 10), "31" + dash + "40 of 40");
assert.strictEqual(pageInfoText(40, 0, 25), "1" + dash + "25 of 40");
assert.strictEqual(pageInfoText(40, 1, 25), "26" + dash + "40 of 40");
assert.strictEqual(pageInfoText(40, 0, 50), "1" + dash + "40 of 40");
assert.strictEqual(pageInfoText(40, 0, 100), "1" + dash + "40 of 40");
assert.strictEqual(pageInfoText(3081, 0, 10), "1" + dash + "10 of " + (3081).toLocaleString());
assert.strictEqual(pageInfoText(3081, 0, 25), "1" + dash + "25 of " + (3081).toLocaleString());
assert.strictEqual(pageInfoText(3081, 0, 50), "1" + dash + "50 of " + (3081).toLocaleString());
assert.strictEqual(pageInfoText(3081, 0, 100), "1" + dash + "100 of " + (3081).toLocaleString());
const lastShown = (3081).toLocaleString();
assert.strictEqual(
  pageInfoText(3081, 308, 10),
  lastShown + dash + lastShown + " of " + lastShown
);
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
