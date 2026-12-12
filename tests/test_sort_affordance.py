"""Headers that do not sort must not look clickable."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_sort", ROOT / "scripts" / "check_sort.py")
assert _spec is not None and _spec.loader is not None
check_sort = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_sort)

# The viewer as it shipped: Offense and Case declare data-sort, every th shows
# a pointer, and the listener only toggles direction for "date".
SHIPPED = """
<style>
  th { cursor: pointer; user-select: none; }
  .chip { cursor: pointer; }
  .catrow { cursor: pointer; }
</style>
<th data-sort="date">Date</th>
<th data-sort="offense">Offense</th>
<th data-sort="case">Case #</th>
<th>Summary</th>
<script>
  document.querySelectorAll("th[data-sort]").forEach(function (th) {
    th.addEventListener("click", function () {
      if (th.dataset.sort === "date") { state.dir = state.dir === "desc" ? "asc" : "desc"; }
    });
  });
</script>
"""


class SortAffordanceTest(unittest.TestCase):
    def test_shipped_headers_are_rejected(self):
        errors = check_sort.affordance_errors(SHIPPED)
        text = "\n".join(errors)
        self.assertIn('data-sort="offense"', text)
        self.assertIn('data-sort="case"', text)
        self.assertIn("Remove data-sort", text)
        self.assertIn("th[data-sort]", text)
        self.assertTrue(any("cursor:pointer on `th`" in error for error in errors))

    def test_date_sort_cannot_be_deleted_to_silence_the_check(self):
        html = SHIPPED.replace('data-sort="date"', "")
        html = html.replace('data-sort="offense"', "").replace('data-sort="case"', "")
        html = html.replace("cursor: pointer", "cursor: default")
        errors = check_sort.affordance_errors(html)
        self.assertTrue(any('data-sort="date"' in error for error in errors), errors)

    def test_index_html(self):
        errors = check_sort.affordance_errors((ROOT / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(errors, [], "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
