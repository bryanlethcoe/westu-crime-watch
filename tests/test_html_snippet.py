"""extract_function lives in one module."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
DEFINITION = re.compile(r"^def _?extract_function\s*\(")
HOME = "html_snippet.py"


def extract_function_definitions() -> list[str]:
    found = []
    for path in sorted(TESTS.glob("*.py")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if DEFINITION.match(line):
                found.append(path.name)
                break
    return found


class ExtractFunctionTest(unittest.TestCase):
    def test_extract_function_is_defined_once(self) -> None:
        self.assertEqual(extract_function_definitions(), [HOME])


if __name__ == "__main__":
    unittest.main()
