"""Block labels, station walk-ins, and the published map lookup."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

import block_locations

DISCLAIMER = (
    "<strong>Unofficial community project.</strong> Data is scraped from publicly posted "
    "West University Place PD weekly crime reports. Listed incidents are alleged offenses "
    "reported to police; they are not evidence of guilt, and not all reported incidents "
    "result in charges. This site is not affiliated with or endorsed by the City of "
    "West University Place or its police department."
)


def _load_data():
    text = (ROOT / "data.js").read_text(encoding="utf-8")
    body = text.split("=", 1)[1].strip()
    if body.endswith(";"):
        body = body[:-1]
    return json.loads(body)


def _labels(summary: str) -> list[str]:
    located = block_locations.locate(summary)
    return [cand["label"] for cand in located["candidates"]]


class LocateTest(unittest.TestCase):
    def test_block_suffixes_collapse_to_one_label(self):
        a = _labels("An officer was dispatched to the 4200 block of Bellaire Blvd.")
        b = _labels("An officer was dispatched to the 4200 block of Bellaire.")
        self.assertEqual(a, ["4200 block of Bellaire Boulevard"])
        self.assertEqual(a, b)

    def test_lowercase_speedway_and_spaced_block_number(self):
        self.assertEqual(
            _labels("observed in the 5300 block of buffalo speedway."),
            ["5300 block of Buffalo Speedway"],
        )
        self.assertEqual(
            _labels("An officer was dispatched to the 27 00 block of Arbuckle."),
            ["2700 block of Arbuckle Street"],
        )

    def test_coleridge_block_is_a_scene(self):
        located = block_locations.locate(
            "An officer was dispatched to 3900 block of Coleridge in regards to an identity theft."
        )
        self.assertEqual(located["kind"], "place")
        self.assertEqual(located["candidates"][0]["label"], "3900 block of Coleridge Street")

    def test_intersection_uses_canonical_street_names(self):
        self.assertEqual(
            _labels("dispatched to the intersection of Albans and Belmont St."),
            ["intersection of Albans Road and Belmont Street"],
        )
        self.assertEqual(
            _labels("dispatched to the area of Weslayan and Marquette St."),
            ["intersection of Marquette Street and Weslayan Street"],
        )

    def test_lobby_and_exact_station_address_are_walkins(self):
        samples = [
            "An officer was dispatched to the West University Place Police Department "
            "in reference to a case of identity theft.",
            "An officer was dispatched to the station to speak with a victim of Identity Theft.",
            "obtained an in station report for ID Theft.",
            "dispatched to the police station lobby in regards to a theft.",
            "A police officer was dispatched to 3800 University, in regards to a theft, "
            "which had already occurred.",
            "An officer was dispatched to the 3800 block of University in reference to "
            "an identity theft that had already occurred.",
        ]
        for sample in samples:
            located = block_locations.locate(sample)
            self.assertEqual(located["kind"], "walkin", sample)
            self.assertEqual(located["candidates"], [], sample)

    def test_station_report_keeps_a_separate_scene(self):
        located = block_locations.locate(
            "An officer was dispatched to the West University Place Police Department "
            "in reference to a theft in the 3500 block of University."
        )
        self.assertEqual(located["kind"], "place")
        self.assertEqual(_labels(
            "An officer was dispatched to 3800 University in regards to a burglary "
            "which had already occurred in the 3500 block of Robinhood Street."
        ), ["3500 block of Robinhood Street"])
        self.assertEqual(located["candidates"][0]["label"], "3500 block of University Boulevard")

    def test_scene_on_the_station_block_is_kept(self):
        located = block_locations.locate(
            "An officer conducted a traffic stop in the 3800 block of University Blvd."
        )
        self.assertEqual(located["kind"], "place")
        self.assertEqual(
            located["candidates"][0]["label"],
            "3800 block of University Boulevard",
        )

    def test_department_as_the_actor_is_not_a_walkin(self):
        located = block_locations.locate(
            "An officer with the West University Place Police Department observed a "
            "vehicle in the 4100 block of Bissonnet."
        )
        self.assertEqual(located["kind"], "place")
        self.assertEqual(located["candidates"][0]["label"], "4100 block of Bissonnet Street")

    def test_bounding_box_rejects_downtown_houston(self):
        self.assertTrue(block_locations.inside_bbox(29.7157, -95.4329))
        self.assertFalse(block_locations.inside_bbox(29.758, -95.367))
        self.assertFalse(block_locations.inside_bbox(29.706, -95.50))


class CacheTest(unittest.TestCase):
    def test_outage_leaves_publish_with_the_cache_it_has(self):
        cache = block_locations.fresh_cache()
        candidates = block_locations.locate(
            "An officer was dispatched to the 4200 block of University."
        )["candidates"]

        def boom(_missing):
            raise block_locations.GeocodeUnavailable("offline")

        block_locations.ensure_geocoded(candidates, cache, geocode_fn=boom)
        self.assertEqual(cache["locations"], {})

    def test_cached_inside_point_is_not_geocoded_again(self):
        cache = block_locations.fresh_cache()
        label = "4200 block of University Boulevard"
        cache["locations"][label] = {
            "lat": 29.714625,
            "lng": -95.445363,
            "status": "ok",
            "provider": "census",
            "query": "cached",
            "matched": "4200 UNIVERSITY BLVD",
        }

        def boom(_missing):
            raise AssertionError("cached label should not be geocoded")

        blocks, block_at, stats = block_locations.publish_fields(
            ["An officer was dispatched to the 4200 block of University."],
            cache,
            geocode_fn=boom,
        )
        self.assertEqual(block_at, [0])
        self.assertEqual(blocks[0][0], label)
        self.assertEqual(stats["mapped"], 1)
        self.assertTrue(block_locations.inside_bbox(blocks[0][1], blocks[0][2]))

    def test_outside_and_walkin_records_are_not_plotted(self):
        cache = block_locations.fresh_cache()
        cache["locations"]["4200 block of Bellaire Boulevard"] = {
            "lat": 29.80,
            "lng": -95.30,
            "status": "ok",
            "provider": "census",
            "query": "bad",
            "matched": "somewhere else",
        }
        cache["locations"]["3800 block of University Boulevard"] = {
            "lat": 29.717,
            "lng": -95.432,
            "status": "ok",
            "provider": "census",
            "query": "station",
            "matched": "3800 UNIVERSITY BLVD",
        }
        _blocks, block_at, stats = block_locations.publish_fields(
            [
                "An officer was dispatched to the 4200 block of Bellaire.",
                "An officer was dispatched to the 3800 block of University "
                "in reference to an identity theft that had already occurred.",
            ],
            cache,
            geocode_fn=lambda _missing: {},
        )
        self.assertEqual(block_at, [None, None])
        self.assertEqual(stats["mapped"], 0)
        self.assertEqual(stats["walkins"], 1)


class PublishedMapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = _load_data()
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")

    def test_viewer_keeps_the_disclaimer_and_hosts_the_map(self):
        self.assertIn(DISCLAIMER, self.html)
        self.assertIn('class="vizgrid"', self.html)
        self.assertIn('id="map"', self.html)
        self.assertIn('id="map-note"', self.html)
        self.assertIn("station walk-in reports excluded", self.html)
        self.assertIn("approximate block midpoints", self.html)
        self.assertIn("assets/vendor/leaflet-heat/leaflet-heat.js", self.html)
        self.assertIn("tile.openstreetmap.org", self.html)
        self.assertIn("state.block = null", self.html)
        self.assertIn("renderMap(rows)", self.html)

    def test_archive_extracts_blocks_and_walkins(self):
        incidents = self.data["incidents"]
        kinds = {"place": 0, "walkin": 0, "none": 0}
        for incident in incidents:
            summary = self.data["summaries"][incident[5]]
            kinds[block_locations.locate(summary)["kind"]] += 1
        self.assertGreater(kinds["place"], len(incidents) * 0.45)
        self.assertGreater(kinds["walkin"], 100)
        self.assertLess(kinds["walkin"], len(incidents) * 0.5)

    def test_published_lookup_matches_the_cache_and_stays_inside_the_city(self):
        data = self.data
        self.assertEqual(len(data["blockAt"]), len(data["incidents"]))
        self.assertEqual(len(data["incidents"][0]), 8)
        cache = block_locations.load_cache()
        for entry in data["blocks"]:
            self.assertEqual(len(entry), 3)
            self.assertTrue(
                block_locations.inside_bbox(entry[1], entry[2]),
                entry,
            )
        for index, incident in enumerate(data["incidents"]):
            summary = data["summaries"][incident[5]]
            chosen = block_locations.choose_label(block_locations.locate(summary), cache)
            slot = data["blockAt"][index]
            if chosen is None:
                self.assertIsNone(slot, summary[:120])
            else:
                self.assertEqual(data["blocks"][slot][0], chosen)

    def test_explicit_lobby_reports_are_not_plotted(self):
        data = self.data
        lobby = block_locations.STATION_RE
        for index, incident in enumerate(data["incidents"]):
            summary = data["summaries"][incident[5]]
            if not lobby.search(summary):
                continue
            if block_locations.extract_candidates(summary):
                others = [
                    cand for cand in block_locations.extract_candidates(summary)
                    if cand["label"] != block_locations.STATION_BLOCK
                ]
                if others:
                    continue
            self.assertIsNone(data["blockAt"][index], summary[:140])


if __name__ == "__main__":
    unittest.main()
