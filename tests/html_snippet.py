"""Pull one JavaScript function out of a page, brace-matched."""

from __future__ import annotations

import re


def extract_function(html: str, name: str) -> str:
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
