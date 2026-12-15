"""One CI workflow runs the unittest suite. Copies must not grow back."""

from __future__ import annotations

import re
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

# tests.yml is the CI suite. weekly-scrape.yml runs the same command only
# as the last check before it commits scraped data; it is not a second CI copy.
ALLOWED = ("tests.yml", "weekly-scrape.yml")

_FULL_SUITE = re.compile(r"python3?\s+-m\s+unittest\s+discover\b")


def workflows_running_full_suite(directory: Path) -> list[str]:
    names = []
    for path in sorted(directory.glob("*.yml")):
        if _FULL_SUITE.search(path.read_text(encoding="utf-8")):
            names.append(path.name)
    return names


class CiWorkflowTest(unittest.TestCase):
    def test_only_the_test_workflow_and_the_scrape_job_run_the_suite(self) -> None:
        found = workflows_running_full_suite(WORKFLOWS)
        extra = [name for name in found if name not in ALLOWED]
        missing = [name for name in ALLOWED if name not in found]
        self.assertEqual(
            extra,
            [],
            "a workflow besides tests.yml and weekly-scrape.yml re-runs the full suite",
        )
        self.assertEqual(missing, [], "the full suite must still run in " + ", ".join(missing))

    def test_checker_rejects_the_copied_suite_workflows(self) -> None:
        copied = {
            "data-contract.yml": textwrap.dedent(
                """\
                name: data-contract
                on:
                  push:
                  pull_request:
                jobs:
                  check:
                    runs-on: ubuntu-latest
                    steps:
                      - name: Data contract
                        run: python3 -m unittest discover -s tests -v
                """
            ),
            "incident-fields.yml": textwrap.dedent(
                """\
                name: incident-fields
                jobs:
                  check:
                    steps:
                      - name: Incident fields
                        run: python3 -m unittest discover -s tests -v
                """
            ),
            "sort-affordance.yml": textwrap.dedent(
                """\
                name: sort-affordance
                jobs:
                  check:
                    steps:
                      - name: Sort affordance
                        run: python3 -m unittest discover -s tests -v
                """
            ),
            "weekly-scrape.yml": "run: python -m unittest discover -s tests -v\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for name, body in copied.items():
                (directory / name).write_text(body, encoding="utf-8")
            found = workflows_running_full_suite(directory)
        self.assertEqual(
            found,
            [
                "data-contract.yml",
                "incident-fields.yml",
                "sort-affordance.yml",
                "weekly-scrape.yml",
            ],
        )
        extra = [name for name in found if name not in ALLOWED]
        self.assertEqual(
            extra,
            ["data-contract.yml", "incident-fields.yml", "sort-affordance.yml"],
        )


if __name__ == "__main__":
    unittest.main()
