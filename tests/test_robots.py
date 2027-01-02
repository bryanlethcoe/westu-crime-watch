"""Crawler rules allow the public pages and keep filter query URLs out."""

from __future__ import annotations

import fnmatch
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROBOTS = ROOT / "robots.txt"


def _ignore_patterns(text: str) -> list[str]:
    patterns = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line and not line.startswith("!"):
            patterns.append(line)
    return patterns


class RobotsTxtTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = ROBOTS.read_text(encoding="utf-8")
        cls.lines = [line.strip() for line in cls.text.splitlines() if line.strip()]

    def test_robots_file_lives_at_the_site_root(self) -> None:
        self.assertTrue(ROBOTS.is_file(), "robots.txt must live at the repo root")

    def test_all_crawlers_may_fetch_the_public_pages(self) -> None:
        self.assertIn("User-Agent: *", self.lines)
        self.assertIn("Allow: /", self.lines)
        self.assertNotIn("Disallow: /", self.lines)
        self.assertNotIn("Disallow: /sources.html", self.lines)
        self.assertNotIn("Disallow: /trends.html", self.lines)
        self.assertNotIn("Disallow: /data.csv", self.lines)
        self.assertNotIn("Disallow: /data.js", self.lines)

    def test_api_and_search_or_year_filters_are_disallowed(self) -> None:
        self.assertIn("Disallow: /api/", self.lines)
        for param in ("q", "year", "from", "to", "cats", "block", "street", "offense", "dir"):
            self.assertIn(f"Disallow: /*?{param}=", self.lines)
            self.assertIn(f"Disallow: /*&{param}=", self.lines)

    def test_ordinary_paging_stays_crawlable(self) -> None:
        self.assertNotIn("Disallow: /*?page=", self.lines)
        self.assertNotIn("Disallow: /*&page=", self.lines)

    def test_crawl_delay_and_canonical_host(self) -> None:
        self.assertIn("Crawl-delay: 10", self.lines)
        self.assertIn("Host: https://www.westucrimewatch.com", self.lines)
        self.assertNotIn("Sitemap:", self.text)

    def test_vercelignore_does_not_exclude_robots_txt(self) -> None:
        ignore = ROOT / ".vercelignore"
        self.assertTrue(ignore.is_file())
        for pattern in _ignore_patterns(ignore.read_text(encoding="utf-8")):
            cleaned = pattern.rstrip("/")
            self.assertFalse(
                fnmatch.fnmatch("robots.txt", pattern)
                or fnmatch.fnmatch("robots.txt", cleaned),
                pattern,
            )


if __name__ == "__main__":
    unittest.main()
