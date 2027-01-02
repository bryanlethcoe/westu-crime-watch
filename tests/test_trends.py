"""The trends page is a public static page with the recorded-time views."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TrendsPageTest(unittest.TestCase):
    def test_trends_page_has_recorded_time_views(self) -> None:
        html = (ROOT / "trends.html").read_text(encoding="utf-8")
        self.assertIn("Day of week and recorded time", html)
        self.assertIn("usable recorded time", html)
        self.assertIn("missing AM/PM", html)
        self.assertIn('src="data.js"', html)
        self.assertIn('src="assets/analytics.js"', html)
        self.assertIn("function fields(row)", html)
        self.assertIn("Category trend small multiples", html)
        self.assertIn("reported incidents", html)
        self.assertIn("Most frequent specific offenses", html)
        self.assertIn("Seasonal patterns", html)
        self.assertIn("not a forecast", html)
        self.assertIn("Compare views", html)
        self.assertIn("All reported incidents", html)

    def test_homepage_links_trends_at_top_and_bottom(self) -> None:
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="trends.html"', html)
        header = html.split("<header>", 1)[1].split("</header>", 1)[0]
        footer = html.split("<footer>", 1)[1].split("</footer>", 1)[0]
        self.assertIn('href="trends.html"', header)
        self.assertIn('href="trends.html"', footer)


if __name__ == "__main__":
    unittest.main()
