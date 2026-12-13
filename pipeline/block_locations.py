#!/usr/bin/env python3
"""Block-level locations for the public incident map.

Weekly reports name a block ("4200 block of University"), an intersection,
or occasionally a direct block address. This module normalizes those to a
stable label, drops reports taken at the West U PD lobby / station (so
3800 University does not become a false hotspot), and reads coordinates
from data/block-geocodes.json.

publish.py calls ensure_geocoded(). New labels are geocoded with the US
Census Geocoder, then OpenStreetMap Nominatim if Census has no match.
Results must fall inside a buffered West University Place bounding box.
Network failures are not fatal: publish keeps the coordinates it already
has and leaves new labels unmapped until a later run.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
CACHE_PATH = os.path.join(ROOT, "data", "block-geocodes.json")

# Nominatim relation 2947146 (West University Place administrative boundary).
PLACE_SOUTH = 29.7059025
PLACE_WEST = -95.4476426
PLACE_NORTH = 29.7254611
PLACE_EAST = -95.4182091
BUFFER_M = 120

USER_AGENT = "westu-crime-watch/1.0 (community archive; block geocoding)"
CENSUS_BATCH = "https://geocoding.geo.census.gov/geocoder/locations/addressbatch"
CENSUS_ONELINE = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
NOMINATIM_SEARCH = "https://nominatim.openstreetmap.org/search"

# Census often files boundary streets under Houston or the neighboring ZIP.
CENSUS_PLACES = (
    ("West University Place", "TX", "77005"),
    ("Houston", "TX", "77005"),
    ("Houston", "TX", "77025"),
    ("Houston", "TX", ""),
)

STATION_BLOCK = "3800 block of University Boulevard"
NOTE = (
    "Pre-geocoded West University Place block midpoints for the public map. "
    "pipeline/publish.py reads this cache and geocodes only labels it has "
    "not seen. Coordinates outside the buffered city bounding box are stored "
    "with status \"outside\" and are not plotted. Do not edit by hand."
)

# A trailing word that is a street suffix, not part of the base name.
# "speedway" is a name (Buffalo Speedway), not a suffix.
SUFFIX_ALIAS = {
    "st": "street",
    "street": "street",
    "rd": "road",
    "road": "road",
    "dr": "drive",
    "drive": "drive",
    "blvd": "boulevard",
    "boulevard": "boulevard",
    "ave": "avenue",
    "avenue": "avenue",
    "ln": "lane",
    "lane": "lane",
    "ct": "court",
    "court": "court",
    "way": "way",
    "pkwy": "parkway",
    "parkway": "parkway",
    "fwy": "freeway",
    "freeway": "freeway",
    "frwy": "freeway",
    "cir": "circle",
    "circle": "circle",
    "pl": "place",
    "place": "place",
    "hwy": "highway",
    "highway": "highway",
    "trl": "trail",
    "trail": "trail",
}

# OpenStreetMap names inside West University Place, plus boundary and
# pursuit streets that show up in the weekly reports. Outside streets are
# still extracted so they can be geocoded and rejected by the bounding box
# instead of being mistaken for a city street.
_STREETS = [
    "Academy Street",
    "Addison Road",
    "Albans Road",
    "Amherst Street",
    "Annapolis Court",
    "Annapolis Street",
    "Arbuckle Street",
    "Arnold Street",
    "Auburn Place",
    "Auden Street",
    "Barbara Lane",
    "Bellaire Boulevard",
    "Belmont Street",
    "Bellefontaine Street",
    "Beechnut Street",
    "Bissonnet Street",
    "Bolsover Street",
    "Braeswood Boulevard",
    "Brompton Road",
    "Browning Street",
    "Buffalo Speedway",
    "Byron Street",
    "Carnegie Street",
    "Carolina Way",
    "Cartwright Road",
    "Case Street",
    "Cason Street",
    "Centenary Street",
    "Charlotte Street",
    "Childress Street",
    "Coleridge Street",
    "College Street",
    "Community Drive",
    "Corondo Court",
    "Dartmouth Street",
    "Dincans Street",
    "Drake Street",
    "Dryden Road",
    "Duke Street",
    "Dunstan Road",
    "East College Street",
    "Edloe Street",
    "Emory Street",
    "Fairdale Lane",
    "Fairhaven Street",
    "Fairmont Street",
    "Fannin Street",
    "Fenwood Road",
    "Fondren Road",
    "Fordham Street",
    "Georgetown Street",
    "Glen Haven Boulevard",
    "Goldsmith Street",
    "Goode Street",
    "Gramercy Street",
    "Greenbriar Drive",
    "Harwin Drive",
    "Holcombe Boulevard",
    "Jane Austen Street",
    "Jarrard Street",
    "Judson Street",
    "Katy Freeway",
    "Kirby Drive",
    "Knudsen Track",
    "Lafayette Street",
    "Lake Street",
    "Law Street",
    "Lehigh Street",
    "Main Street",
    "Marlowe Street",
    "Maroneal Street",
    "Marquette Street",
    "McClendon Street",
    "Mercer Street",
    "Milton Street",
    "Newcastle Street",
    "North Boulevard",
    "North Braeswood Boulevard",
    "Northwestern Street",
    "Nottingham Street",
    "Oberlin Street",
    "Pemberton Drive",
    "Pine Street",
    "Pittsburg Street",
    "Plumb Street",
    "Quenby Avenue",
    "Quenby Street",
    "Rice Boulevard",
    "Richmond Avenue",
    "Riley Street",
    "Robinhood Street",
    "Ruskin Street",
    "Rutgers Place",
    "Rutgers Street",
    "Sewanee Street",
    "Shakespeare Street",
    "Sheridan Street",
    "Simmons Street",
    "South Braeswood Boulevard",
    "South Judson Street",
    "South Loop Freeway",
    "South Rice Avenue",
    "Southgate Boulevard",
    "Southwest Freeway",
    "Southwestern Street",
    "Spelman Street",
    "Stella Link Road",
    "Sugar Ridge Boulevard",
    "Sunset Boulevard",
    "Swarthmore Street",
    "Swift Boulevard",
    "Talbott Street",
    "Tangley Street",
    "Tennyson Street",
    "Times Boulevard",
    "University Boulevard",
    "Vanderbilt Street",
    "Villanova Street",
    "Virginia Court",
    "Wakeforest Street",
    "Watts Street",
    "Werlein Street",
    "Weslayan Street",
    "West College Street",
    "West Holcombe Boulevard",
    "West Loop South",
    "West Park Drive",
    "West Point Street",
    "Westchester Courts",
    "Westchester Street",
    "Westpark Drive",
    "Wordsworth Street",
    "Wroxton Road",
]

# Prefer the through-street when a short court shares the base name.
_SECONDARY = {
    "Annapolis Court",
    "Quenby Avenue",
    "Rutgers Place",
    "Westchester Courts",
}

# Typos and abbreviations seen in the weekly PD text.
_ALIASES = {
    "bissonnett": "Bissonnet Street",
    "bissonet": "Bissonnet Street",
    "pittsburgh": "Pittsburg Street",
    "vanderbuilt": "Vanderbilt Street",
    "wesleyan": "Weslayan Street",
    "weslyan": "Weslayan Street",
    "wesayan": "Weslayan Street",
    "belalire": "Bellaire Boulevard",
    "holcome": "Holcombe Boulevard",
    "arkbuckle": "Arbuckle Street",
    "darthmouth": "Dartmouth Street",
    "sewanne": "Sewanee Street",
    "layfette": "Lafayette Street",
    "lafayette": "Lafayette Street",
    "jarrad": "Jarrard Street",
    "westpoint": "West Point Street",
    "new castle": "Newcastle Street",
    "wake forest": "Wakeforest Street",
    "w holcombe": "West Holcombe Boulevard",
    "w college": "West College Street",
    "e college": "East College Street",
    "talbot": "Talbott Street",
    "dustan": "Dunstan Road",
    "west loop": "West Loop South",
    "braes": "Braeswood Boulevard",
    "s rice": "South Rice Avenue",
    "south rice": "South Rice Avenue",
    "n braeswood": "North Braeswood Boulevard",
    "s braeswood": "South Braeswood Boulevard",
    "bellfontaine": "Bellefontaine Street",
    "bellefontaine": "Bellefontaine Street",
    "corondo": "Corondo Court",
    "coronado": "Corondo Court",
    "greenbriar": "Greenbriar Drive",
    "westpark": "Westpark Drive",
}

DEFAULT: dict[tuple[str, ...], str] = {}
SPECIFIC: dict[tuple[tuple[str, ...], str], str] = {}
SQUASH: dict[str, str] = {}

TOKEN_RE = re.compile(r"[A-Za-z0-9]+")
BLOCK_RE = re.compile(r"(?i)\b(\d{3,5})\s+block\s+of\s+")
OF_RE = re.compile(r"(?i)\b(\d{3,5})\s+of\s+")
ADDR_RE = re.compile(r"(?i)\b(\d{3,5})\s+(?!block\b|of\b)")
INTER_RE = re.compile(r"(?i)\bintersection\s+of\s+")
AREA_RE = re.compile(r"(?i)\b(?:area|corner)\s+of\s+")
AND_SPLIT_RE = re.compile(r"(?i)\s+(?:and|&)\s+")
SEP_RE = re.compile(r"(?i)\s*(?://|/|&|\band\b)\s*")
FILLER_RE = re.compile(r"(?i)\s*(?:the\s+)?")
BLOCK_PREFIX_RE = re.compile(
    r"(?i)\s*(?:the\s+)?(?:\d{3,5}\s+block\s+of\s+|\d{3,5}\s+of\s+)?"
)

SCENE_RE = re.compile(
    r"(?i)(traffic stop|\bresidence\b|\bresidents?\b|\balarm\b|flagged down|"
    r"suspicious|front door|vehicle door|in the 3800|on the 3800)"
)
WALKIN_OFFENSE_RE = re.compile(
    r"(?i)(identity theft|id theft|identifying information|\bforgery\b|"
    r"\bforged\b|\bfraud\b|found property)"
)
STATION_RE = re.compile(
    r"(?ix)"
    r"dispatched\ to\ (?:the\s+)?(?:west\s+university(?:\s+place)?\s+)?"
    r"police\s+department\b"
    r"|dispatched\ to\ (?:the\s+)?pd\b"
    r"|dispatched\ to\ (?:the\s+)?(?:police\s+|pd\s+)?lobby\b"
    r"|dispatched\ to\ (?:the\s+)?station\b"
    r"|dispatched\ to\ (?:the\s+)?police\s+station(?:\s+lobby)?\b"
    r"|police\s+station(?:\s+lobby)?\b"
    r"|(?:police\s+department|police|pd)\s+lobby\b"
    r"|in[-\s]station\s+report\b"
    r"|to\ the\ station\b"
    r"|located\ at\ 3800\ university\b"
    r"|dispatched\ to\ 3800\ university\b"
    r"|at\ the\ (?:west\s+university(?:\s+place)?\s+)?police\s+department\b"
)

_WEAK_TOKENS = {"west", "south", "north", "east", "the", "loop", "old", "new"}


class GeocodeUnavailable(Exception):
    """Census or Nominatim could not be reached. Publish must continue."""


def _tokens(phrase: str) -> tuple[str, ...]:
    return tuple(t.lower() for t in TOKEN_RE.findall(phrase))


def _register(name: str, default: bool) -> None:
    tokens = _tokens(name)
    if not tokens:
        return
    if tokens[-1] in SUFFIX_ALIAS and len(tokens) >= 2:
        base = tokens[:-1]
        SPECIFIC[(base, SUFFIX_ALIAS[tokens[-1]])] = name
        if default or base not in DEFAULT:
            DEFAULT[base] = name
        squash_key = "".join(base)
    else:
        if default or tokens not in DEFAULT:
            DEFAULT[tokens] = name
        squash_key = "".join(tokens)
    full = re.sub(r"[^a-z]", "", name.lower())
    if len(full) >= 5:
        SQUASH.setdefault(full, name)
    if len(squash_key) >= 5:
        SQUASH.setdefault(squash_key, name)


def _alias(phrase: str, name: str) -> None:
    tokens = _tokens(phrase)
    if not tokens:
        return
    if tokens[-1] in SUFFIX_ALIAS and len(tokens) >= 2:
        base = tokens[:-1]
        SPECIFIC.setdefault((base, SUFFIX_ALIAS[tokens[-1]]), name)
        DEFAULT.setdefault(base, name)
        squash_key = "".join(base)
    else:
        DEFAULT.setdefault(tokens, name)
        squash_key = "".join(tokens)
    if len(squash_key) >= 5:
        SQUASH.setdefault(squash_key, name)


for _name in _STREETS:
    _register(_name, default=_name not in _SECONDARY)
for _phrase, _name in _ALIASES.items():
    _alias(_phrase, _name)


def _lookup(window: list[str]) -> str | None:
    tup = tuple(window)
    if tup and tup[-1] in SUFFIX_ALIAS and len(tup) >= 2:
        base = tup[:-1]
        specific = SPECIFIC.get((base, SUFFIX_ALIAS[tup[-1]]))
        if specific:
            return specific
        return DEFAULT.get(base)
    return DEFAULT.get(tup)


def _token_spans(text: str, start: int) -> list[tuple[str, int, int]]:
    spans = []
    for match in TOKEN_RE.finditer(text, start, min(len(text), start + 80)):
        # A large gap means the next sentence, not the street name.
        if spans and match.start() - spans[-1][2] > 2 and not text[spans[-1][2]:match.start()].strip(" .,;"):
            break
        spans.append((match.group(0).lower(), match.start(), match.end()))
        if len(spans) >= 6:
            break
    return spans


def _match_squash(text: str, start: int) -> tuple[str, int] | None:
    chars = []
    positions = []
    i = start
    limit = min(len(text), start + 48)
    while i < limit and len(chars) < 32:
        ch = text[i].lower()
        if "a" <= ch <= "z":
            chars.append(ch)
            positions.append(i)
        elif chars and ch.isdigit():
            break
        i += 1
    if len(chars) < 5:
        return None
    squashed = "".join(chars)
    best_key = ""
    best_name = ""
    for key, name in SQUASH.items():
        if len(key) > len(best_key) and squashed.startswith(key):
            best_key = key
            best_name = name
    if len(best_key) < 5:
        return None
    end = positions[len(best_key) - 1] + 1
    return best_name, end


def match_street(text: str, start: int) -> tuple[str, int] | None:
    """Return the canonical street and the index just past its name."""
    filler = FILLER_RE.match(text, start)
    pos = filler.end() if filler else start
    spans = _token_spans(text, pos)
    while spans and spans[0][0] in {"the", "a", "an"}:
        spans = spans[1:]
    for n in range(min(4, len(spans)), 0, -1):
        name = _lookup([span[0] for span in spans[:n]])
        if name:
            return name, spans[n - 1][2]
    return _match_squash(text, pos)


def valid_block_number(number: int) -> bool:
    return 2200 <= number <= 7800 and number % 100 == 0


def distinctive_tokens(*names: str) -> list[str]:
    tokens: list[str] = []
    for name in names:
        for part in TOKEN_RE.findall(name):
            low = part.lower()
            if low in _WEAK_TOKENS or low in SUFFIX_ALIAS or len(part) < 4:
                continue
            token = part.upper()
            if token not in tokens:
                tokens.append(token)
    if tokens:
        return tokens
    for name in names:
        for part in TOKEN_RE.findall(name):
            if len(part) >= 3 and part.upper() not in tokens:
                tokens.append(part.upper())
    return tokens


def _candidate(label: str, address: str, names: list[str]) -> dict:
    return {
        "label": label,
        "address": address,
        "tokens": distinctive_tokens(*names),
    }


def _block_candidate(number: int, street: str) -> dict:
    return _candidate(
        "%d block of %s" % (number, street),
        "%d %s" % (number, street),
        [street],
    )


def _intersection_candidate(street_a: str, street_b: str) -> dict:
    names = sorted((street_a, street_b))
    return _candidate(
        "intersection of %s and %s" % (names[0], names[1]),
        "%s & %s" % (names[0], names[1]),
        names,
    )


def preprocess(text: str) -> str:
    """Repair the spacing the PDF extractor inserts inside 'block' and numbers."""
    cleaned = (
        text.replace("\u00a0", " ")
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
    )
    cleaned = re.sub(r"(?i)\bblo\s+ck\b", "block", cleaned)
    cleaned = re.sub(r"(?i)\bbl\s+ock\b", "block", cleaned)
    cleaned = re.sub(r"(?i)\bb\s+lock\b", "block", cleaned)
    cleaned = re.sub(r"(?i)\bbock\b", "block", cleaned)
    cleaned = re.sub(r"\b(\d)\s+(\d{3})\s+(?=block\b)", r"\1\2 ", cleaned, flags=re.I)
    cleaned = re.sub(r"\b(\d{2})\s+(\d{2})\s+(?=block\b)", r"\1\2 ", cleaned, flags=re.I)
    return cleaned


def _parse_street_phrase(text: str, pos: int) -> tuple[str, int] | None:
    prefix = BLOCK_PREFIX_RE.match(text, pos)
    start = prefix.end() if prefix else pos
    hit = match_street(text, start)
    if not hit:
        return None
    return hit


def _parse_intersection(text: str, pos: int) -> tuple[dict, int] | None:
    first = _parse_street_phrase(text, pos)
    if not first:
        return None
    street_a, cursor = first
    sep = SEP_RE.match(text, cursor)
    if not sep:
        return None
    second = _parse_street_phrase(text, sep.end())
    if not second:
        return None
    street_b, end = second
    if street_a == street_b:
        return None
    return _intersection_candidate(street_a, street_b), end


def _number_at(text: str, match: re.Match[str], kind: str) -> tuple[dict, int] | None:
    number = int(match.group(1))
    if not valid_block_number(number):
        return None
    hit = match_street(text, match.end())
    if not hit:
        return None
    street, end = hit
    # 3800 University is the police station address. "3800 block of University"
    # is a real block and is filtered later, only when it is the reporting
    # station rather than a scene.
    if kind != "block" and number == 3800 and street == "University Boulevard":
        return None
    return _block_candidate(number, street), end


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(not (end <= left or start >= right) for left, right in spans)


def _and_intersections(text: str) -> list[tuple[int, int, dict]]:
    """'Buffalo Speedway and Bissonnet' with no other location words."""
    found = []
    if not re.search(r"(?i)\band\b|&", text):
        return found
    for match in re.finditer(r"(?i)(?<![A-Za-z0-9])[A-Za-z]", text):
        start = match.start()
        first = match_street(text, start)
        if not first:
            continue
        street_a, end = first
        if end <= start:
            continue
        # match_street may skip a leading "the"; the name has to begin here.
        if text[start:start + 1].lower() != street_a[0].lower() and not text[start:].lower().startswith("the"):
            continue
        sep = AND_SPLIT_RE.match(text, end)
        if not sep:
            continue
        pre = text[max(0, start - 16):start].lower()
        if "block of" in pre or re.search(r"\dof\s+$", pre):
            continue
        second = match_street(text, sep.end())
        if not second or second[0] == street_a:
            continue
        street_b, tail = second
        if re.match(r"(?i)\s*(?:\d{3,5}\s+)?block\b", text[sep.end():]):
            continue
        found.append((start, tail, _intersection_candidate(street_a, street_b)))
    return found


def extract_candidates(summary: str) -> list[dict]:
    """Block and intersection labels in the order they appear."""
    text = preprocess(summary or "")
    found: list[tuple[int, int, dict]] = []
    spans: list[tuple[int, int]] = []

    for regex in (INTER_RE, AREA_RE):
        for match in regex.finditer(text):
            parsed = _parse_intersection(text, match.end())
            if not parsed:
                continue
            cand, end = parsed
            if _overlaps(match.start(), end, spans):
                continue
            found.append((match.start(), end, cand))
            spans.append((match.start(), end))

    for start, end, cand in _and_intersections(text):
        if _overlaps(start, end, spans):
            continue
        found.append((start, end, cand))
        spans.append((start, end))

    for regex, kind in ((BLOCK_RE, "block"), (OF_RE, "of"), (ADDR_RE, "addr")):
        for match in regex.finditer(text):
            if _overlaps(match.start(), match.end(), spans):
                continue
            parsed = _number_at(text, match, kind)
            if not parsed:
                continue
            cand, end = parsed
            if _overlaps(match.start(), end, spans):
                continue
            found.append((match.start(), end, cand))
            spans.append((match.start(), end))

    found.sort(key=lambda item: item[0])
    ordered: list[dict] = []
    seen: set[str] = set()
    for _start, _end, cand in found:
        if cand["label"] in seen:
            continue
        seen.add(cand["label"])
        ordered.append(cand)
    return ordered


def _station_only(summary: str, candidates: list[dict]) -> bool:
    """True when the only place named is the PD block used as a reporting station."""
    if [c["label"] for c in candidates] != [STATION_BLOCK]:
        return False
    if SCENE_RE.search(summary):
        return False
    return bool(WALKIN_OFFENSE_RE.search(summary) or STATION_RE.search(summary))


def locate(summary: str) -> dict:
    """Classify one narrative.

    kind is "walkin" (do not plot), "place" (candidates may be plotted),
    or "none" (no block-level location).
    """
    text = summary or ""
    candidates = extract_candidates(text)
    others = [c for c in candidates if c["label"] != STATION_BLOCK]
    station = [c for c in candidates if c["label"] == STATION_BLOCK]
    if others:
        # A second location is the scene. The station block is not.
        candidates = others
    elif station and _station_only(text, station):
        return {"kind": "walkin", "candidates": []}
    elif station:
        candidates = station
    if not candidates and STATION_RE.search(preprocess(text)):
        return {"kind": "walkin", "candidates": []}
    if not candidates:
        return {"kind": "none", "candidates": []}
    return {"kind": "place", "candidates": candidates}


def _lat_buffer() -> float:
    return BUFFER_M / 111320.0


def _lng_buffer() -> float:
    mid = (PLACE_SOUTH + PLACE_NORTH) / 2.0
    return BUFFER_M / (111320.0 * math.cos(math.radians(mid)))


def bbox() -> dict:
    lat_pad = _lat_buffer()
    lng_pad = _lng_buffer()
    return {
        "south": round(PLACE_SOUTH - lat_pad, 7),
        "west": round(PLACE_WEST - lng_pad, 7),
        "north": round(PLACE_NORTH + lat_pad, 7),
        "east": round(PLACE_EAST + lng_pad, 7),
        "buffer_m": BUFFER_M,
        "source": "OpenStreetMap Nominatim relation 2947146, buffered",
    }


def inside_bbox(lat: float, lng: float) -> bool:
    box = bbox()
    return box["south"] <= lat <= box["north"] and box["west"] <= lng <= box["east"]


def fresh_cache() -> dict:
    return {"note": NOTE, "bbox": bbox(), "locations": {}}


def load_cache(path: str | None = None) -> dict:
    path = path or CACHE_PATH
    if not os.path.exists(path):
        return fresh_cache()
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return fresh_cache()
    if not isinstance(data, dict) or not isinstance(data.get("locations"), dict):
        return fresh_cache()
    data["note"] = NOTE
    data["bbox"] = bbox()
    return data


def _dump_cache(cache: dict) -> str:
    return json.dumps(cache, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def save_cache(cache: dict, path: str | None = None) -> bool:
    """Write the cache when it changed. Return True if a write happened."""
    path = path or CACHE_PATH
    text = _dump_cache(cache)
    try:
        with open(path, encoding="utf-8") as handle:
            current = handle.read()
    except OSError:
        current = None
    if current == text:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)
    return True


def cached_point(cache: dict, label: str) -> tuple[float, float] | None:
    rec = (cache.get("locations") or {}).get(label)
    if not isinstance(rec, dict) or rec.get("status") != "ok":
        return None
    lat = rec.get("lat")
    lng = rec.get("lng")
    if isinstance(lat, bool) or isinstance(lng, bool):
        return None
    if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
        return None
    if not inside_bbox(float(lat), float(lng)):
        return None
    return float(lat), float(lng)


def choose_label(located: dict, cache: dict) -> str | None:
    """First candidate that already has an in-bounds coordinate."""
    if located.get("kind") != "place":
        return None
    for cand in located.get("candidates") or []:
        if cached_point(cache, cand.get("label") or ""):
            return cand["label"]
    return None


def _missing_candidates(candidates: list[dict], cache: dict) -> list[dict]:
    locations = cache.setdefault("locations", {})
    uniq: dict[str, dict] = {}
    for cand in candidates:
        label = cand.get("label") or ""
        if not label or label in uniq:
            continue
        rec = locations.get(label)
        if isinstance(rec, dict) and rec.get("status") in {"ok", "outside", "miss"}:
            continue
        uniq[label] = cand
    return [uniq[label] for label in sorted(uniq)]


def _token_ok(tokens: list[str], matched: str) -> bool:
    if not tokens:
        return True
    upper = (matched or "").upper()
    return any(token in upper for token in tokens)


def _record(status: str, provider: str, query: str, lat: float | None,
            lng: float | None, matched: str) -> dict:
    rec = {
        "lat": None if lat is None else round(lat, 6),
        "lng": None if lng is None else round(lng, 6),
        "matched": matched,
        "provider": provider,
        "query": query,
        "status": status,
    }
    return rec


def _decide(cand: dict, variants: list[dict | None]) -> dict | str:
    """A cache record, or \"nominatim\" when Census did not settle it."""
    outside = None
    for variant in variants:
        if not variant or variant.get("status") != "Match":
            continue
        if not _token_ok(cand.get("tokens") or [], variant.get("matched") or ""):
            continue
        lat = variant["lat"]
        lng = variant["lng"]
        query = variant["query"]
        matched = variant.get("matched") or ""
        if inside_bbox(lat, lng):
            return _record("ok", "census", query, lat, lng, matched)
        if outside is None:
            outside = _record("outside", "census", query, lat, lng, matched)
    if outside:
        return outside
    return "nominatim"


def _census_batch(rows: list[list[str]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerows(rows)
    payload = buffer.getvalue().encode("utf-8")
    boundary = "----westublockgeocode"
    head = (
        "--%s\r\n"
        "Content-Disposition: form-data; name=\"benchmark\"\r\n\r\n"
        "Public_AR_Current\r\n"
        "--%s\r\n"
        "Content-Disposition: form-data; name=\"addressFile\"; filename=\"blocks.csv\"\r\n"
        "Content-Type: text/csv\r\n\r\n" % (boundary, boundary)
    ).encode("utf-8")
    body = head + payload + ("\r\n--%s--\r\n" % boundary).encode("utf-8")
    req = urllib.request.Request(
        CENSUS_BATCH,
        data=body,
        headers={
            "Content-Type": "multipart/form-data; boundary=%s" % boundary,
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            return response.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GeocodeUnavailable("census batch: %s" % exc) from exc


def _parse_census(text: str) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 6:
            continue
        ident, _query, status, _kind, matched, coord = row[:6]
        if status != "Match" or "," not in (coord or ""):
            found[ident] = {"status": status or "No_Match"}
            continue
        lon_s, lat_s = coord.split(",", 1)
        try:
            lng = float(lon_s)
            lat = float(lat_s)
        except ValueError:
            found[ident] = {"status": "No_Match"}
            continue
        found[ident] = {
            "status": "Match",
            "lat": lat,
            "lng": lng,
            "matched": matched,
        }
    return found


def _census_variants(missing: list[dict]) -> dict[str, list[dict | None]]:
    rows = []
    for index, cand in enumerate(missing):
        for variant, (city, state, zipcode) in enumerate(CENSUS_PLACES):
            rows.append([
                "%d-%d" % (index, variant),
                cand["address"],
                city,
                state,
                zipcode,
            ])
    parsed: dict[str, dict] = {}
    # The batch endpoint accepts thousands of rows; chunk so a timeout
    # does not drop the whole set.
    step = 2000
    for start in range(0, len(rows), step):
        chunk = rows[start:start + step]
        text = _census_batch(chunk)
        parsed.update(_parse_census(text))
    queries = {row[0]: ", ".join(part for part in row[1:] if part) for row in rows}
    by_label: dict[str, list[dict | None]] = {}
    for index, cand in enumerate(missing):
        variants: list[dict | None] = []
        for variant in range(len(CENSUS_PLACES)):
            ident = "%d-%d" % (index, variant)
            rec = parsed.get(ident)
            if rec and rec.get("status") == "Match":
                rec = dict(rec)
                rec["query"] = queries.get(ident, cand["address"])
                variants.append(rec)
            else:
                variants.append(None)
        by_label[cand["label"]] = variants
    return by_label


def _nominatim(cand: dict, place: str) -> dict | None:
    query = "%s, %s, Texas" % (cand["address"], place)
    url = NOMINATIM_SEARCH + "?" + urllib.parse.urlencode({
        "format": "jsonv2",
        "limit": "1",
        "countrycodes": "us",
        "q": query,
    })
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise GeocodeUnavailable("nominatim: %s" % exc) from exc
    if not isinstance(payload, list) or not payload:
        return None
    item = payload[0]
    try:
        lat = float(item["lat"])
        lng = float(item["lon"])
        south, north, west, east = (float(v) for v in item.get("boundingbox") or [])
    except (KeyError, TypeError, ValueError):
        return None
    if north - south > 0.008 or east - west > 0.008:
        return None
    display = item.get("display_name") or ""
    if not _token_ok(cand.get("tokens") or [], display):
        return None
    if cand["address"][:1].isdigit():
        number = cand["address"].split()[0]
        if number not in re.findall(r"\d+", display):
            return None
    status = "ok" if inside_bbox(lat, lng) else "outside"
    return _record(status, "nominatim", query, lat, lng, display)


def _census_oneline(address: str, city: str, state: str, zipcode: str) -> dict | None:
    query = ", ".join(part for part in (address, city, state, zipcode) if part)
    url = CENSUS_ONELINE + "?" + urllib.parse.urlencode({
        "address": query,
        "benchmark": "Public_AR_Current",
        "format": "json",
    })
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise GeocodeUnavailable("census oneline: %s" % exc) from exc
    matches = ((payload.get("result") or {}).get("addressMatches") or [])
    if not matches:
        return None
    match = matches[0]
    coords = match.get("coordinates") or {}
    try:
        lat = float(coords["y"])
        lng = float(coords["x"])
    except (KeyError, TypeError, ValueError):
        return None
    return {
        "status": "Match",
        "lat": lat,
        "lng": lng,
        "matched": match.get("matchedAddress") or "",
        "query": query,
    }


def _oneline_decide(cand: dict) -> dict | None:
    """Single-address Census lookup for labels the batch call left unmatched."""
    outside = None
    for city, state, zipcode in CENSUS_PLACES:
        variant = _census_oneline(cand["address"], city, state, zipcode)
        if not variant:
            continue
        decision = _decide(cand, [variant])
        if isinstance(decision, dict) and decision.get("status") == "ok":
            return decision
        if isinstance(decision, dict) and outside is None:
            outside = decision
    return outside


def geocode_labels(missing: list[dict]) -> dict[str, dict]:
    """Geocode labels. Raises GeocodeUnavailable if Census cannot be reached."""
    if not missing:
        return {}
    print("geocoding %d new block label(s)" % len(missing), file=sys.stderr)
    variants = _census_variants(missing)
    updates: dict[str, dict] = {}
    needs_nominatim: list[dict] = []
    for cand in missing:
        decision = _decide(cand, variants.get(cand["label"]) or [])
        if decision == "nominatim":
            try:
                decision = _oneline_decide(cand) or "nominatim"
            except GeocodeUnavailable as exc:
                print("census oneline unavailable (%s); keeping batch results"
                      % exc, file=sys.stderr)
                decision = "nominatim"
        if decision == "nominatim":
            needs_nominatim.append(cand)
        else:
            updates[cand["label"]] = decision
    for cand in needs_nominatim:
        try:
            rec = _nominatim(cand, "West University Place")
            if rec is None or rec.get("status") != "ok":
                time.sleep(1.1)
                alt = _nominatim(cand, "Houston")
                if alt is not None and (rec is None or alt.get("status") == "ok"):
                    rec = alt
        except GeocodeUnavailable as exc:
            print("nominatim unavailable (%s); remaining labels stay uncached"
                  % exc, file=sys.stderr)
            break
        if rec is None:
            updates[cand["label"]] = _record(
                "miss", "nominatim", cand["address"], None, None, "")
        else:
            updates[cand["label"]] = rec
        time.sleep(1.1)
    ok = sum(1 for rec in updates.values() if rec.get("status") == "ok")
    outside = sum(1 for rec in updates.values() if rec.get("status") == "outside")
    miss = sum(1 for rec in updates.values() if rec.get("status") == "miss")
    print("geocode results: %d inside, %d outside, %d unmatched"
          % (ok, outside, miss), file=sys.stderr)
    return updates


def ensure_geocoded(candidates: list[dict], cache: dict,
                    geocode_fn=None) -> None:
    """Fill the cache for labels it does not already know. Never raises."""
    missing = _missing_candidates(candidates, cache)
    if not missing:
        return
    fn = geocode_fn or geocode_labels
    try:
        updates = fn(missing)
    except GeocodeUnavailable as exc:
        print("block geocoder unavailable (%s); using cached coordinates only"
              % exc, file=sys.stderr)
        return
    if not isinstance(updates, dict):
        return
    locations = cache.setdefault("locations", {})
    for label, rec in updates.items():
        if isinstance(rec, dict) and rec.get("status") in {"ok", "outside", "miss"}:
            locations[label] = rec


def publish_fields(summaries: list[str], cache: dict, geocode_fn=None):
    """Return (blocks, block_at, stats) aligned with summaries.

    blocks is a list of [label, lat, lng]. block_at is a parallel list of
    indexes into blocks, or None when the incident is not plotted.
    """
    located = [locate(summary) for summary in summaries]
    candidates = []
    for loc in located:
        if loc["kind"] == "place":
            candidates.extend(loc["candidates"])
    ensure_geocoded(candidates, cache, geocode_fn=geocode_fn)

    chosen = [choose_label(loc, cache) for loc in located]
    used = sorted({label for label in chosen if label})
    blocks = []
    index = {}
    for label in used:
        lat, lng = cached_point(cache, label)
        index[label] = len(blocks)
        blocks.append([label, round(lat, 6), round(lng, 6)])
    block_at = [index[label] if label else None for label in chosen]

    unique = set()
    geocoded = set()
    stats = {
        "incidents": len(summaries),
        "walkins": 0,
        "extracted": 0,
        "mapped": 0,
        "ungeocoded": 0,
        "no_location": 0,
    }
    for loc, label in zip(located, chosen):
        if loc["kind"] == "walkin":
            stats["walkins"] += 1
            continue
        if loc["kind"] != "place":
            stats["no_location"] += 1
            continue
        stats["extracted"] += 1
        for cand in loc["candidates"]:
            unique.add(cand["label"])
            if cached_point(cache, cand["label"]):
                geocoded.add(cand["label"])
        if label:
            stats["mapped"] += 1
        else:
            stats["ungeocoded"] += 1
    stats["unique_labels"] = len(unique)
    stats["unique_geocoded"] = len(geocoded)
    stats["unmapped_remainder"] = stats["incidents"] - stats["mapped"] - stats["walkins"]
    return blocks, block_at, stats


def format_stats(stats: dict) -> str:
    return "\n".join([
        "block locations: %d incidents" % stats["incidents"],
        "  station walk-ins excluded: %d" % stats["walkins"],
        "  incidents with an extracted block or intersection: %d" % stats["extracted"],
        "  unique extracted labels: %d" % stats["unique_labels"],
        "  unique labels geocoded inside West University Place: %d"
        % stats["unique_geocoded"],
        "  incidents plotted: %d" % stats["mapped"],
        "  extracted but not inside the city or not geocoded: %d" % stats["ungeocoded"],
        "  no block-level location: %d" % stats["no_location"],
        "  unmapped remainder (not plotted, excluding walk-ins): %d"
        % stats["unmapped_remainder"],
    ])
