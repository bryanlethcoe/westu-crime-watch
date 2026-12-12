"""The Source Data page is served with the site and linked from the homepage."""

from __future__ import annotations

import fnmatch
import re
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

NEWSFLASH = "https://www.westutx.gov/m/newsflash"
SOURCE_LINK = re.compile(
    r'<a\b[^>]*\bhref="sources\.html"[^>]*>\s*Source Data\s*</a>'
)
BACK_LINK = re.compile(r'<a\b[^>]*\bhref="index\.html"[^>]*>')


def _region(html: str, tag: str) -> str:
    match = re.search(rf"<{tag}\b[^>]*>(.*)</{tag}>", html, flags=re.S)
    if not match:
        raise AssertionError(f"missing <{tag}>")
    return match.group(1)


def _ignore_patterns(text: str) -> list[str]:
    patterns = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line and not line.startswith("!"):
            patterns.append(line)
    return patterns


class SourceDataPageTest(unittest.TestCase):
    def test_sources_page_names_the_official_source_and_disclaimer(self) -> None:
        page = ROOT / "sources.html"
        self.assertTrue(page.is_file(), "sources.html must live at the repo root")
        html = page.read_text(encoding="utf-8")
        self.assertIn(NEWSFLASH, html)
        self.assertIn(DISCLAIMER, html)
        self.assertIn("https://www.westutx.gov/223/Crime-Reports", html)
        self.assertIn("https://www.westutx.gov/215/Police-Department", html)
        self.assertIn("https://github.com/bryanlethcoe/westu-crime-watch", html)
        self.assertIn('href="data.csv"', html)
        self.assertIn("No Reported Offense", html)
        self.assertIn("Offense Not Listed", html)
        self.assertIn("alleged", html.lower())
        for region in (_region(html, "header"), _region(html, "footer")):
            self.assertRegex(region, BACK_LINK)

    def test_homepage_links_source_data_at_top_and_bottom(self) -> None:
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn(DISCLAIMER, html)
        for tag in ("header", "footer"):
            region = _region(html, tag)
            self.assertRegex(region, SOURCE_LINK, tag)

    def test_vercelignore_does_not_exclude_sources_page(self) -> None:
        ignore = ROOT / ".vercelignore"
        self.assertTrue(ignore.is_file())
        for pattern in _ignore_patterns(ignore.read_text(encoding="utf-8")):
            cleaned = pattern.rstrip("/")
            self.assertFalse(
                fnmatch.fnmatch("sources.html", pattern)
                or fnmatch.fnmatch("sources.html", cleaned),
                pattern,
            )


if __name__ == "__main__":
    unittest.main()
