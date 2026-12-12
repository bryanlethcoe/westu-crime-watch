#!/usr/bin/env python3
"""Fail when the viewer reads an incident tuple by numeric index.

data.js stores each incident as an 8-element array. The only place that
should know those positions is function fields(row). Everywhere else uses
the names. A comment that lists the positions, or a new r[0], is the same
class of mistake: the next column shift will render the wrong cell and
nothing will say so.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# data.js incidents[i] is [date, time, case, offense index, category indexes,
# summary index, week, report id]. The CSV lists week first and the report id
# next to the case number; do not copy that column order into this map.
FIELDS = (
    ("date", 0),
    ("time", 1),
    ("caseNo", 2),
    ("offense", 3),
    ("categories", 4),
    ("summary", 5),
    ("week", 6),
    ("report", 7),
)


class FieldAccessError(Exception):
    """index.html reads an incident field by position outside fields()."""


def field_errors(html: str) -> list[str]:
    errors: list[str] = []
    for lineno, line in enumerate(html.splitlines(), 1):
        if re.match(r"\s*//\s*-{4,}", line):
            errors.append(
                f"index.html:{lineno} section banner restates the code under it. Delete the comment."
            )
        if re.search(r"\[\s*date\s*,\s*time\s*,\s*case\b", line):
            errors.append(
                f"index.html:{lineno} comment restates the incident tuple. "
                "Unpack it in function fields(row) and delete the comment."
            )

    span = _fields_span(html)
    if span is None:
        errors.append(
            "index.html must define function fields(row) that returns "
            + ", ".join(f"{name}: row[{index}]" for name, index in FIELDS)
            + ", and must set incidents from D.incidents.map(fields). "
            "Do not read r[0] through r[7] at the call site."
        )
        outside = html
    else:
        start, end = span
        body = html[start:end]
        found = re.findall(r"(\w+)\s*:\s*row\[(\d+)\]", body)
        expected = [(name, str(index)) for name, index in FIELDS]
        if found != expected:
            errors.append(
                "function fields(row) must map "
                + ", ".join(f"{name}: row[{index}]" for name, index in FIELDS)
                + f". Got {found or 'nothing'}. That is the data.js tuple order; "
                "do not reorder it here and do not read those indexes anywhere else."
            )
        if not re.search(r"\bD\.incidents\.map\(\s*fields\s*\)", html):
            errors.append(
                "Set incidents with D.incidents.map(fields). "
                "Leaving D.incidents as raw tuples forces every reader to use numeric indexes."
            )
        outside = html[:start] + html[end:]

    for match in re.finditer(r"\b(?:r|row)\[(\d+)\]", outside):
        errors.append(
            f"index.html uses {match.group(0)} outside function fields. "
            "Use .date, .time, .caseNo, .offense, .categories, .summary, .week, or .report."
        )
    return errors


def _fields_span(html: str) -> tuple[int, int] | None:
    match = re.search(r"function fields\s*\(\s*row\s*\)\s*\{", html)
    if not match:
        return None
    depth = 0
    for index in range(match.end() - 1, len(html)):
        char = html[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return match.start(), index + 1
    return None


def check_file(path: Path) -> None:
    errors = field_errors(path.read_text(encoding="utf-8"))
    if errors:
        raise FieldAccessError("\n".join(errors))


def main() -> int:
    path = Path(__file__).resolve().parents[1] / "index.html"
    try:
        check_file(path)
    except FieldAccessError as exc:
        print(f"incident fields:\n{exc}", file=sys.stderr)
        return 1
    print("incident fields: viewer reads named fields")
    return 0


if __name__ == "__main__":
    sys.exit(main())
