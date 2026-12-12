#!/usr/bin/env python3
"""Fail when a table header looks sortable but the viewer does not sort by it.

Date sorting is real: incidents are chronological, and the Date header toggles
state.dir. Offense, Case, and Summary currently do not sort. data-sort on
those headers, and cursor:pointer on every th, makes them look like they do.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


class SortAffordanceError(Exception):
    """index.html advertises a sort it does not implement."""


def affordance_errors(html: str) -> list[str]:
    errors: list[str] = []
    declared = re.findall(r"<th\b[^>]*\bdata-sort=\"([^\"]+)\"", html)
    handled = set(re.findall(r"dataset\.sort\s*===?\s*([\"'])(.*?)\1", html))
    handled_keys = {value for _, value in handled}

    if "date" not in declared or "date" not in handled_keys:
        errors.append(
            'The Date column sorts by toggling state.dir (filtered() reverses the '
            'chronological incidents when dir is "desc"). Keep data-sort="date" on '
            'the Date header and keep the click listener comparing dataset.sort to "date".'
        )
    if not re.search(r"state\.dir", html):
        errors.append(
            "Date order is state.dir. Keep the toggle that sets state.dir; "
            "do not delete it to satisfy this check."
        )

    for key in declared:
        if key not in handled_keys:
            errors.append(
                f'<th data-sort="{key}"> is not sorted. The click listener only '
                'toggles state.dir when dataset.sort is "date". Remove data-sort '
                f'from the {key} header, or sort by "{key}" in that same listener.'
            )

    for selector in _pointer_selectors(html):
        if _selects_unsorted_header(selector):
            errors.append(
                f"CSS sets cursor:pointer on `{selector}`, so a header that does not "
                "sort still looks clickable. Set cursor:pointer only on th[data-sort]."
            )
    return errors


def _pointer_selectors(html: str) -> list[str]:
    style = "\n".join(re.findall(r"<style>(.*?)</style>", html, flags=re.S))
    style = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    selectors: list[str] = []
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", style):
        if re.search(r"cursor\s*:\s*pointer", body):
            selectors.extend(part.strip() for part in selector.split(",") if part.strip())
    return selectors


def _selects_unsorted_header(selector: str) -> bool:
    """True when `selector` matches a th that is not limited to [data-sort]."""
    return re.search(r"(?:^|[\s>+~])th(?!\[data-sort\])(?![-\w])", selector) is not None


def check_file(path: Path) -> None:
    errors = affordance_errors(path.read_text(encoding="utf-8"))
    if errors:
        raise SortAffordanceError("\n".join(errors))


def main() -> int:
    path = Path(__file__).resolve().parents[1] / "index.html"
    try:
        check_file(path)
    except SortAffordanceError as exc:
        print(f"sort affordance:\n{exc}", file=sys.stderr)
        return 1
    print("sort affordance: every pointer header sorts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
