"""The public disclaimer has one wording and one test."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent

DISCLAIMER = (
    "<strong>Unofficial community project.</strong> Data is scraped from publicly posted "
    "West University Place PD weekly crime reports. Listed incidents are alleged offenses "
    "reported to police; they are not evidence of guilt, and not all reported incidents "
    "result in charges. This site is not affiliated with or endorsed by the City of "
    "West University Place or its police department."
)

PAGES = ("index.html", "sources.html", "trends.html")
MARK = "Unofficial community project"


def files_repeating_the_disclaimer() -> list[str]:
    hits = []
    for path in sorted(TESTS.glob("*.py")):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        if MARK in text or "DISCLAIMER" in text:
            hits.append(path.name)
    return hits


class DisclaimerTest(unittest.TestCase):
    def test_public_pages_show_the_disclaimer(self) -> None:
        for name in PAGES:
            html = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn(DISCLAIMER, html, name)

    def test_disclaimer_is_not_copied_into_another_test(self) -> None:
        self.assertEqual(files_repeating_the_disclaimer(), [])


if __name__ == "__main__":
    unittest.main()
