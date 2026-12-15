"""pipeline/ comments name a source quirk or a constraint.

A section banner, a one-to-three-word label, or a short docstring that
only restates the function is a weed. A comment that quotes source text
or states a constraint (not, never, only, must, no, before, ...) stays.
"""

from __future__ import annotations

import ast
import re
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "pipeline"

_QUOTE = re.compile(r"['\"`]")
_CONSTRAINT = re.compile(
    r"\b(not|never|only|must|except|unless|cannot|without|before|no)\b",
    re.I,
)
_BANNER = re.compile(r"^\s*#\s*[-=]{3,}\s*$")
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")


def _concrete(text: str, *, digits: bool) -> bool:
    if _QUOTE.search(text) or _CONSTRAINT.search(text):
        return True
    return bool(digits and re.search(r"\d", text))


def _comment_blocks(lines: list[str]) -> list[tuple[int, list[str]]]:
    blocks = []
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not (stripped.startswith("#") and not stripped.startswith("#!")):
            index += 1
            continue
        start = index
        block = []
        while index < len(lines):
            stripped = lines[index].strip()
            if not (stripped.startswith("#") and not stripped.startswith("#!")):
                break
            block.append(lines[index])
            index += 1
        blocks.append((start + 1, block))
    return blocks


def banner_weeds(text: str) -> list[str]:
    weeds = []
    for lineno, block in _comment_blocks(text.splitlines()):
        bodies = [line.split("#", 1)[1].strip() for line in block]
        if any(_BANNER.match(line) for line in block):
            weeds.append(f"L{lineno}: section banner")
            continue
        words = _WORD.findall(" ".join(bodies))
        if len(words) <= 3 and not _concrete(" ".join(bodies), digits=True):
            weeds.append(f"L{lineno}: section label {bodies[0][:80]!r}")
    return weeds


def docstring_weeds(text: str) -> list[str]:
    weeds = []
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        doc = ast.get_docstring(node, clean=False)
        if not doc:
            continue
        lines = [line.strip() for line in doc.strip().splitlines() if line.strip()]
        if len(lines) > 2 or _concrete(" ".join(lines), digits=False):
            continue
        weeds.append(f"L{node.lineno}: {node.name} restates itself: {lines[0][:80]}")
    return weeds


def pipeline_weeds(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    return [f"{path.name}:{item}" for item in banner_weeds(text) + docstring_weeds(text)]


class PipelineCommentTest(unittest.TestCase):
    def test_pipeline_has_no_section_banners_or_restating_docstrings(self) -> None:
        weeds = []
        for path in sorted(PIPELINE.glob("*.py")):
            weeds.extend(pipeline_weeds(path))
        self.assertEqual(weeds, [])

    def test_checker_rejects_a_banner_and_a_restating_docstring(self) -> None:
        sample = textwrap.dedent(
            '''\
            # ---------------------------------------------------------------------------
            # PDF parsing
            # ---------------------------------------------------------------------------

            def http_get(url):
                """GET with retries. Returns bytes, or None for HTTP 404."""
                return url
            '''
        )
        self.assertEqual(
            banner_weeds(sample),
            ["L1: section banner"],
        )
        self.assertEqual(
            docstring_weeds(sample),
            ["L5: http_get restates itself: GET with retries. Returns bytes, or None for HTTP 404."],
        )


if __name__ == "__main__":
    unittest.main()
