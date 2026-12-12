#!/usr/bin/env python3
"""
West University Place, TX — Weekly Crime Report scraper.

Data sources (all public):
  1. News Flash listing:      https://www.westutx.gov/m/newsflash            (latest ~100 articles)
  2. Crime category archive:   /m/newsflash/Home/Items?cat=45&page=N         (legacy archive, needs HX-Request header)
  3. Direct article probe:     /m/newsflash/Home/Detail/{id}                 (deep-scan mode for historical ranges)

Article content comes in two eras:
  - Legacy (Jun 2021 -> ~spring 2025): crime table rendered INLINE in the article HTML.
  - Modern  (~mid 2025 -> present):     crime report attached as a PDF via /DocumentCenter/View/{id}.

Everything is stored in SQLite (data/crime.db at the repo root). The scraper
is idempotent: re-running it only fetches/parses what changed. Downloaded
PDFs are cached under data/pdfs/ (created on demand, not part of the site).

Usage (from the repo root):
  python3 pipeline/scrape_westu.py run                     # sync everything the site currently lists
  python3 pipeline/scrape_westu.py deep-scan --from 1201 --to 1888   # probe article ID range
  python3 pipeline/scrape_westu.py status                   # DB summary
  python3 pipeline/scrape_westu.py export --csv incidents.csv
  python3 pipeline/scrape_westu.py purge-placeholders       # drop quiet-day placeholder rows
"""

import argparse
import hashlib
import html as html_mod
import logging
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from html.parser import HTMLParser

BASE = "https://www.westutx.gov"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
DEFAULT_DB = os.path.join(ROOT, "data", "crime.db")
PDF_DIR = os.path.join(ROOT, "data", "pdfs")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

log = logging.getLogger("westu")

# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def http_get(url, timeout=45, retries=3, backoff=2.0, headers=None):
    """GET with retries. Returns bytes, or None for HTTP 404."""
    hdrs = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
    if headers:
        hdrs.update(headers)
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            last_err = e
        except Exception as e:  # URLError, timeout, connection reset...
            last_err = e
        wait = backoff * attempt
        log.warning("GET %s failed (%s); retry %d/%d in %.1fs", url, last_err, attempt, retries, wait)
        time.sleep(wait)
    raise RuntimeError("GET %s failed after %d attempts: %s" % (url, retries, last_err))


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

# unanchored; 4-digit year preferred over 2; slash-, dot- AND dash-separated
# (2022-era tables use "1.27.22"; late-2023 tables use "11-9-23").
# Case numbers (NN-NNNN, two components) can't match: this needs 3 components.
DATE_RE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})")
CASE_RE = re.compile(r"\b(\d{2})-(\d{4})\b")
TIME_RE = re.compile(r"\b(\d{1,2}:\d{2})\s*([AaPp][Mm])?\b")
# Some PDFs render the year of a date cell split across runs ("01/20/202" +
# orphan "6", or "07/07/20" + orphan "26"). The orphan run(s) hold the trailing
# digit(s) of the 4-digit year and sit in the dead zone between the date and
# case columns.
TRUNC_YEAR_RUN_RE = re.compile(r"^(\d{1,2})[/.](\d{1,2})[/.](\d{1,3})$")
ORPHAN_RUN_RE = re.compile(r"^\d+$")


def _squash(text):
    """Remove all whitespace — PDF/HTML runs are often split mid-token ('26 - 0710')."""
    return re.sub(r"\s+", "", text)

# Superscript ordinal suffix ("3" + small "rd"). pypdf delivers it as its own
# run, ~4pt above the baseline; it must stay glued to its base text.
ORDINAL_SUFFIXES = ("st", "nd", "rd", "th")


class _Sup(str):
    """A text run that is a superscript ordinal suffix."""


DATE_FULL_RE = re.compile(r"\d{1,2}[/.-]\d{1,2}[/.-](?:\d{4}|\d{2})")
# A date or case number that is still being assembled from split runs.
PARTIAL_TOKEN_RE = re.compile(
    r"\d{1,2}(?:[/.-]\d{0,2}(?:[/.-]\d{0,3})?)?[/.-]?|\d{2}-?\d{0,3}")
CONTINUATION_RE = re.compile(r"[\d/.\-]+")
# Case numbers the PD typed with fewer than 4 digits ("21-560", "26-105") or
# a slash ("21/0765"). Matched against a whole cell only.
LOOSE_CASE_RE = re.compile(r"(\d{2})\s*[-/]\s*(\d{2,4})")


def _is_partial_token(squashed):
    if DATE_FULL_RE.fullmatch(squashed) or re.fullmatch(r"\d{2}-\d{4}", squashed):
        return False
    return bool(PARTIAL_TOKEN_RE.fullmatch(squashed))


def _loose_case(text):
    """'21-560' / '21/0765' / '26 - 105' -> (yy, digits) or None. Strict
    YY-NNNN cells are NOT loose; callers try CASE_RE first."""
    m = LOOSE_CASE_RE.fullmatch(_squash(text))
    if not m or len(m.group(2)) == 4 and "/" not in text and "-" in text:
        return None
    return m.group(1), m.group(2)


def _resolve_loose_case(loose, known_cases):
    """Zero-pad a short case number only when the result is consistent with
    the report's own strict case numbers (same year, within +-10 of their
    range). Otherwise return None: never guess a case number."""
    yy, digits = loose
    cand = "%s-%04d" % (yy, int(digits))
    nums = [int(c[3:]) for c in known_cases if c and c[:2] == yy]
    if not nums:
        return cand
    return cand if min(nums) - 10 <= int(digits) <= max(nums) + 10 else None


def _date_candidates(text):
    """Dates the PD mistyped: '0704/2021', '0811/24', '5/1//23', '09.020.22'.
    Returns candidate (mo, d, y) tuples; caller validates against the week."""
    t = text.strip()
    out = []
    m = re.match(r"^(\d{2})(\d{2})[/.-](\d{4}|\d{2})\b", t)
    if m:
        out.append(m.groups())
    m = re.match(r"^(\d{1,2})[/.-]+(\d{1,2})[/.-]+(\d{4}|\d{2})\b", t)
    if m:
        out.append(m.groups())
    m = re.match(r"^(\d{1,2})[/.-](\d{3})[/.-](\d{4}|\d{2})\b", t)
    if m:
        mo, d3, y = m.groups()
        out.append((mo, d3[:2], y))
        out.append((mo, d3[1:], y))
    return out


def parse_us_date_lenient(text, ref_year, week):
    """Repair a mistyped date, but only when exactly one reading lands inside
    the report's own week (+-3 days). Returns 'YYYY-MM-DD' or None."""
    if not week or not week[0] or not week[1]:
        return None
    from datetime import date, timedelta
    lo = date.fromisoformat(week[0]) - timedelta(days=3)
    hi = date.fromisoformat(week[1]) + timedelta(days=3)
    hits = set()
    for mo, d, y in _date_candidates(text):
        iso = parse_us_date("%s/%s/%s" % (mo, d, y), ref_year)
        if iso and lo <= date.fromisoformat(iso) <= hi:
            hits.add(iso)
    return hits.pop() if len(hits) == 1 else None


WEEK_RANGE_RE = re.compile(
    r"Weekly Crime Report\s*(\d{1,2}/\d{1,2}/\d{2,4})\s*-\s*(\d{1,2}/\d{1,2}/\d{2,4})",
    re.I)
WEEK_SINGLE_RE = re.compile(r"Weekly Crime Report\s*(\d{1,2}/\d{1,2}/\d{2,4})", re.I)


def parse_us_date(s, ref_year=None):
    """'12/03/2026', '5/1/25', or '1.27.22' -> 'YYYY-MM-DD' (None if unparseable).

    ref_year: the year of the report's own week. PD typos in date cells happen
    ('10/10/025', '11/30/29'); a parsed year more than 1 year off ref_year is
    snapped to it. The 1-year tolerance keeps year-boundary weeks honest.
    """
    m = DATE_RE.search(s)
    if not m:
        return None
    mo, d, y = m.groups()
    y = int(y)
    if y < 100:
        y += 2000
    if ref_year is not None and abs(y - ref_year) > 1:
        y = ref_year
    try:
        return "%04d-%02d-%02d" % (y, int(mo), int(d))
    except ValueError:
        return None


def parse_week_range(title):
    """Extract (week_start, week_end) ISO dates from an article title."""
    title = html_mod.unescape(title)
    m = WEEK_RANGE_RE.search(title)
    if m:
        return parse_us_date(m.group(1)), parse_us_date(m.group(2))
    m = WEEK_SINGLE_RE.search(title)
    if m:
        d = parse_us_date(m.group(1))
        return d, d
    return None, None


class _TableParser(HTMLParser):
    """Collects <tr> rows of cell texts from the OUTERMOST table only.

    Some articles (pasted from Word/Docs into the CMS) wrap individual cell
    contents in nested <table> elements. Naively tracking <tr>/<td> lets a
    nested <tr> reset row state mid-row, silently dropping the outer row's
    date/case/summary cells. We track table depth and process only depth-1
    tables; text inside nested tables still flows into the containing
    outermost-table cell via handle_data, so no text is lost.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []          # list of list-of-cell-text
        self._row = None
        self._cell = None
        self._in_cell = False
        self._depth = 0         # current table nesting depth

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._depth += 1
            return
        if self._depth != 1:
            return  # ignore structure inside nested tables
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
            self._in_cell = True

    def handle_endtag(self, tag):
        if tag == "table":
            self._depth = max(0, self._depth - 1)
            return
        if self._depth != 1:
            return  # ignore structure inside nested tables
        if tag in ("td", "th") and self._in_cell:
            # join fragments with a space: separate <p>/<span> nodes inside a cell
            # are semantic units ("12/19/24" + "09:48 AM"), not mid-word splits
            text = re.sub(r"\s+", " ", " ".join(self._cell)).strip()
            self._row.append(text)
            self._cell = None
            self._in_cell = False
        elif tag == "tr" and self._row is not None:
            if any(c for c in self._row):
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        # collect text for the innermost open depth-1 cell; nested-table
        # text lands in the outer cell that contains the nested table
        if self._in_cell and self._cell is not None:
            self._cell.append(data)


# Quiet-day rows the PD publishes when nothing happened. The wording varies
# ("No Reported Offense", "No crimes reported.", "No Offences/Offence",
# "No Report" plus a timestamp, ...). Match the whole remaining narrative,
# not a substring, and only when the row has no case number. A real incident
# with a blank offense cell is not one of these.
_QUIET_PHRASES = frozenset({
    "no reported offense",
    "no reported offences",
    "no reported offenses",
    "no offense reported",
    "no offence reported",
    "no offenses reported",
    "no offences reported",
    "no crime reported",
    "no crimes reported",
    "no reported response",
    "no reported responses",
    "no offence",
    "no offences",
    "no offense",
    "no offenses",
    "no report",
    "no reports",
    "no reported",
    "none",
    "n a",
    "na",
    # "No Offences/Offence" (and the American spellings) after the slash
    # is collapsed to two quiet words.
    "no offences offence",
    "no offence offences",
    "no offenses offense",
    "no offense offenses",
    "no offences offense",
    "no offense offence",
    "no offenses offence",
    "no offence offense",
})


def _quiet_day_text(text):
    """Lowercase narrative with dates, times, and punctuation removed.

    Timestamps have to go before the phrase check. A quiet day is often
    "12/19/24 3:01 PM" in one cell and "No Report" in the next, and the old
    filter compared that remainder to "no report" without stripping the time.
    """
    t = DATE_RE.sub(" ", text or "")
    t = TIME_RE.sub(" ", t)
    t = re.sub(r"[^a-z0-9]+", " ", t.lower())
    return re.sub(r"\s+", " ", t).strip()


def _is_quiet_phrase(text):
    """True when `text` is a quiet-day phrase, or several of them in a row."""
    t = _quiet_day_text(text)
    if not t:
        return False
    phrases = sorted(_QUIET_PHRASES, key=len, reverse=True)

    def peel(rest):
        if rest in _QUIET_PHRASES:
            return True
        for phrase in phrases:
            prefix = phrase + " "
            if rest.startswith(prefix):
                return peel(rest[len(prefix):])
        return False

    return peel(t)


def is_quiet_day_placeholder(case_number, *parts):
    """True for a quiet-day row: no case number, and no real narrative.

    Rows that carry a case number are real incidents even when the offense
    cell is blank. Callers pass every cell (offense, summary, and the raw
    row) so a phrase that shares a cell with the date is still recognized.
    """
    if case_number and str(case_number).strip():
        return False
    return _is_quiet_phrase(" ".join(p for p in parts if p))


def extract_inline_incidents(body_html, ref_year=None, week=None):
    """Parse inline HTML crime tables into incident dicts.

    Returns list of dicts: {incident_date, incident_time, case_number, offense, summary}.
    Rows are identified by containing a date; layout tables are ignored.
    Handles both column layouts seen in the wild:
      - "Date | Case # | Offense | Summary"        (2021-2022 era)
      - "Date & Time | Case # | Offense | Summary" (2024-2025 era)
    """
    if body_html is None:
        return []
    text = body_html.decode("utf-8", errors="replace") if isinstance(body_html, bytes) else body_html
    parser = _TableParser()
    try:
        parser.feed(text)
    except Exception:
        pass

    incidents = []
    for row in parser.rows:
        cells = [c for c in row if c]
        if not cells:
            continue

        # Locate the date cell: may be a bare date or "date time" combined
        date_idx = None
        date_cell = None
        for i, c in enumerate(cells):
            if DATE_RE.search(c):
                date_idx = i
                date_cell = c
                break
        incident_date = None
        if date_idx is None:
            # mistyped date ("0704/2021", "5/1//23"): only a full table row
            # (date, case, offense, summary) with one in-week reading qualifies
            if len(cells) >= 4:
                incident_date = parse_us_date_lenient(cells[0], ref_year, week)
                if incident_date is not None:
                    date_idx, date_cell = 0, cells[0]
            if incident_date is None:
                continue
        else:
            incident_date = parse_us_date(date_cell, ref_year)
            if incident_date is None:
                incident_date = parse_us_date_lenient(date_cell, ref_year, week)
            if incident_date is None:
                continue

        # Time may live in the date cell ("12/19/24 09:48 AM") or in the row text
        incident_time = None
        tm = TIME_RE.search(date_cell)
        if tm:
            incident_time = _norm_time(tm.group(1), tm.group(2))

        case_number = None
        case_idx = None
        for i, c in enumerate(cells):
            m = CASE_RE.search(c)
            if m:
                case_number = "%s-%s" % (m.group(1), m.group(2))
                case_idx = i
                break

        loose = None
        if case_number is None:
            for i, c in enumerate(cells):
                if i != date_idx and _loose_case(c):
                    loose, case_idx = _loose_case(c), i
                    break

        # Offense/summary: cells after the case cell, in order.
        split = case_idx if case_idx is not None else date_idx
        rest = [c for c in cells[split + 1:]]
        offense, summary = "", ""
        if len(rest) == 1:
            summary = rest[0]
        elif len(rest) > 1:
            offense = rest[0]
            summary = " ".join(rest[1:])

        # Skip quiet-day placeholders ("No Reported Offense", "No Report"
        # plus a timestamp, "No Offences/Offence", ...). Only when the row
        # has no case number — a loose or strict case number is a real
        # incident, even if the offense cell is blank.
        joined_all = " ".join(cells).strip()
        case_for_filter = case_number
        if not case_for_filter and loose:
            case_for_filter = "%s-%s" % loose
        if is_quiet_day_placeholder(case_for_filter, offense, summary, joined_all):
            continue

        if incident_time is None:
            # fall back: look for a time anywhere in the row
            tm = TIME_RE.search(joined_all)
            if tm:
                incident_time = _norm_time(tm.group(1), tm.group(2))

        incidents.append({
            "incident_date": incident_date,
            "incident_time": incident_time,
            "case_number": case_number,
            "_loose_case": loose,
            "offense": offense,
            "summary": summary,
        })
    _settle_loose_cases(incidents)
    return incidents


def _settle_loose_cases(incidents):
    known = [i["case_number"] for i in incidents if i["case_number"]]
    for inc in incidents:
        loose = inc.pop("_loose_case", None)
        if loose and not inc["case_number"]:
            inc["case_number"] = _resolve_loose_case(loose, known)


def _norm_time(t, ampm):
    if not ampm:
        return t
    return "%s %s" % (t, ampm.upper())


# ---------------------------------------------------------------------------
# PDF parsing
# ---------------------------------------------------------------------------

SKIP_LINE_RE = re.compile(
    r"^(week ending|weekly crime report|west university place police department|page \d+)",
    re.I)


def extract_pdf_incidents(pdf_bytes, ref_year=None):
    """Parse a weekly crime report PDF into incident dicts.

    The reports are table PDFs with columns: Date | Time | Case # | Offense |
    Summary (layout varies slightly by era). pypdf delivers text as small runs
    (even mid-token, e.g. "26" "-" "0699"), so we:

      1. group runs into visual lines by y,
      2. cluster runs within each line into cells by x-gap,
      3. classify cells by content (date / time / case#) and by column zone
         (leftmost = date-time, rightmost = summary, middle = offense).

    Falls back to a position-free line heuristic if no case numbers are found.
    """
    runs = []  # (page, y, x, text)
    page_no = [0]

    def visitor(text, cm, tm, fontdict, fontsize):
        if text and text.strip():
            t = text.strip()
            if fontsize <= 8.5 and t.lower() in ORDINAL_SUFFIXES:
                t = _Sup(t)
            runs.append((page_no[0], round(tm[5], 1), round(tm[4], 1), t))

    try:
        from pypdf import PdfReader
        import io
        reader = PdfReader(io.BytesIO(pdf_bytes))
        for page in reader.pages:
            page_no[0] += 1
            page.extract_text(visitor_text=visitor)
    except Exception as e:
        log.error("PDF text extraction failed: %s", e)
        return []

    if not runs:
        return []

    # A small ordinal-looking run is a superscript only when it rides ~1-6pt
    # above a run on the same page that ends in a digit ("3" + "rd"). Anything
    # else ("wi" + "th") is ordinary text split mid-word.
    def _is_superscript(pg, y, x):
        base = [r for r in runs if r[0] == pg and r[2] < x and 1.0 <= y - r[1] <= 6.0
                and not isinstance(r[3], _Sup)]
        if not base:
            return False
        nearest = max(base, key=lambda r: r[2])
        return nearest[3][-1:].isdigit() and x - nearest[2] <= 120
    runs = [(pg, y, x, t if not isinstance(t, _Sup) or _is_superscript(pg, y, x) else str(t))
            for pg, y, x, t in runs]

    # 1. group runs into visual lines by (page, y) — y coordinates restart on
    #    every page, so pages must never be interleaved
    # LINE_TOL must exceed a superscript's rise (~4pt) and stay well under the
    # line pitch (~14.6pt at 12pt type).
    LINE_TOL = 5.0
    runs.sort(key=lambda r: (r[0], -r[1], r[2]))
    lines = []  # list of [page, y, [(x, text), ...]]
    for pg, y, x, t in runs:
        if lines and lines[-1][0] == pg and abs(lines[-1][1] - y) <= LINE_TOL:
            lines[-1][2].append((x, t))
        else:
            lines.append([pg, y, [(x, t)]])
    for line in lines:
        line[2].sort(key=lambda p: p[0])

    # 1b. rejoin orphan year digits into truncated date runs. Without this the
    #     orphan ("6"@x84 between the date column @x32 and case column @x104)
    #     becomes a cell anchor that bridges the columns, splitting case numbers
    #     into unrecognizable fragments ("6 26" / "- 0034"). A run right after
    #     a truncated-date run is only treated as an orphan when the combined
    #     year is plausible (2000-2100): a legit 2-digit-year date like
    #     "01/15/26" followed by case "26" would concatenate to "2626" and is
    #     rejected, so real case numbers are never eaten.
    for line in lines:
        parts = line[2]
        fixed = []
        i, n = 0, len(parts)
        while i < n:
            x, t = parts[i]
            m = TRUNC_YEAR_RUN_RE.match(t)
            if m and len(m.group(3)) < 4:
                need = 4 - len(m.group(3))
                j, total = i + 1, 0
                while (j < n and total + len(parts[j][1]) <= need
                       and ORPHAN_RUN_RE.match(parts[j][1])):
                    total += len(parts[j][1])
                    j += 1
                if total == need:
                    orphan = "".join(parts[k][1] for k in range(i + 1, j))
                    if 2000 <= int(m.group(3) + orphan) <= 2100:
                        fixed.append((x, t + orphan))
                        i = j
                        continue
            fixed.append(parts[i])
            i += 1
        line[2] = fixed

    # 2. cluster each line's runs into cells: a new cell starts when the next
    #    run begins more than GAP points right of the previous run's start.
    #    Tokens split mid-word ("26" "-" "0699") sit a few points apart;
    #    table columns are ~35-90pt apart.
    GAP = 30.0
    PARTIAL_GAP = 60.0
    doc_cells = []  # (line_index, cell_x, cell_text)
    for li, line in enumerate(lines):
        parts = line[2]
        cur_x, prev_x, cur_text = parts[0][0], parts[0][0], [parts[0][1]]
        for x, t in parts[1:]:
            if isinstance(t, _Sup):
                # superscript ordinal: always glued to the run before it
                cur_text[-1] += str(t)
            elif x - cur_x <= GAP:
                cur_text.append(t)
            elif (x - cur_x <= PARTIAL_GAP and CONTINUATION_RE.fullmatch(t)
                  and _is_partial_token(_squash(" ".join(cur_text)))):
                # a date or case number still being assembled from split
                # runs ("08/31/" "2026", "12/" "03/202" "5", "26" "-" "062"
                # "1"): it may reach past GAP, but never into the next column
                # (the case column starts ~72pt right of the date column)
                cur_text.append(t)
            else:
                doc_cells.append((li, cur_x, " ".join(cur_text)))
                cur_x, cur_text = x, [t]
            prev_x = x
        doc_cells.append((li, cur_x, " ".join(cur_text)))

    # 3. mark header/footer lines to exclude, then compute column zones from
    #    content lines only (headers sit at odd x positions and would skew zones)
    skip_lines = set()
    for li, line in enumerate(lines):
        joined = " ".join(t for _, t in line[2])
        if SKIP_LINE_RE.match(joined.strip()):
            skip_lines.add(li)

    content_cells = [(li, x, t) for li, x, t in doc_cells if li not in skip_lines]
    # case cells must not also carry a date: if clustering ever merges a date
    # cell with a case cell, the merged cell's x belongs to the date column,
    # not the case column
    case_cells = [(li, x, t) for li, x, t in content_cells
                  if CASE_RE.search(_squash(t)) and not DATE_RE.search(_squash(t))]

    # Column roles, detected from content:
    #   - case column:  x of cells holding case numbers (content-matched)
    #   - summary column: the MODE of x positions of long text runs. The
    #     summaries are the only long narratives, and the mode is immune to
    #     stray/wrapped runs at odd x positions (1-2 each) that would create
    #     phantom columns under naive rightmost-zone detection.
    #   - date/time: left of the case column; offense: anything between.
    case_x_min = None
    summary_x_min = None
    if case_cells:
        # MODE of case-cell x positions, not the minimum: when an offense name
        # wraps onto a continuation line, the PD template repeats the case
        # number at the left margin (the date column's x). A minimum anchors
        # the column zone there, demoting every real date cell to "offense"
        # role and losing the entire report (e.g. newsflash 2001). Ties break
        # toward the larger x — the true case column sits right of the date
        # column, while margin artifacts sit at its x.
        case_x_hist = {}
        for _, x, _ in case_cells:
            xr = round(x)
            case_x_hist[xr] = case_x_hist.get(xr, 0) + 1
        case_x_min = max(sorted(case_x_hist),
                         key=lambda xr: (case_x_hist[xr], xr))
        long_x = {}
        for _, x, t in content_cells:
            if len(t) > 40:
                xr = round(x)
                long_x[xr] = long_x.get(xr, 0) + 1
        if long_x:
            summary_x_min = max(long_x.items(), key=lambda kv: kv[1])[0]
            if summary_x_min < case_x_min:
                summary_x_min = None  # implausible layout; use fallback roles

    def role_of(x):
        if case_x_min is None:
            return "text"
        if x < case_x_min - GAP:
            return "datetime"
        if summary_x_min is not None and x >= summary_x_min - GAP:
            return "summary"
        return "offense"

    incidents = []
    cur = None
    offense_parts = []

    def flush():
        nonlocal cur, offense_parts
        if cur is not None:
            cur["offense"] = " ".join(offense_parts).strip()
            # Quiet-day placeholders have no case number. A blank offense
            # cell on a numbered case is a real incident and stays.
            case_for_filter = cur["case_number"]
            loose = cur.get("_loose_case")
            if not case_for_filter and loose:
                case_for_filter = "%s-%s" % loose
            if is_quiet_day_placeholder(
                    case_for_filter, cur["offense"], cur["summary"],
                    cur.get("incident_time") or ""):
                cur = None
                offense_parts = []
                return
            incidents.append(cur)
        cur = None
        offense_parts = []

    for li, line in enumerate(lines):
        parts = line[2]
        line_cells = [(x, t) for l2, x, t in doc_cells if l2 == li]
        line_text = " ".join(t for _, t in line_cells)
        if SKIP_LINE_RE.match(line_text.strip()):
            continue

        # date cell(s) start a new incident
        for x, t in line_cells:
            m = DATE_RE.search(_squash(t))
            if m and role_of(x) in ("datetime", "text"):
                flush()
                cur = {"incident_date": parse_us_date(m.group(0), ref_year),
                       "incident_time": None, "case_number": None,
                       "offense": "", "summary": ""}
                tm = TIME_RE.search(_squash(t))
                if tm:
                    cur["incident_time"] = _norm_time(tm.group(1), tm.group(2))
                break
        if cur is None:
            continue

        # time-only cells (separate Time column, or left of the case column)
        for x, t in line_cells:
            sq = _squash(t)
            tm = TIME_RE.search(sq)
            is_pure_time = bool(re.fullmatch(r"\d{1,2}:\d{2}(?:[AaPp][Mm])?", sq))
            if tm and cur["incident_time"] is None and (is_pure_time or role_of(x) == "datetime"):
                cur["incident_time"] = _norm_time(tm.group(1), tm.group(2))

        # case number cell
        for x, t in line_cells:
            mc = CASE_RE.search(_squash(t))
            if mc:
                cur["case_number"] = "%s-%s" % (mc.group(1), mc.group(2))
                break

        # short/typo'd case number in the case column ("26-105")
        if cur["case_number"] is None and cur.get("_loose_case") is None:
            for x, t in line_cells:
                if (case_x_min is not None and abs(x - case_x_min) <= GAP
                        and not DATE_RE.search(_squash(t)) and _loose_case(t)):
                    cur["_loose_case"] = _loose_case(t)
                    cur["_loose_cell"] = t
                    break

        # offense & summary cells (case-number cells are already captured above)
        for x, t in line_cells:
            if CASE_RE.search(_squash(t)) or t == cur.get("_loose_cell"):
                continue
            role = role_of(x)
            if role == "offense":
                offense_parts.append(t)
            elif role == "summary":
                cur["summary"] = (cur["summary"] + " " + t).strip()
            elif role == "text":
                # position-free fallback: treat trailing text as summary
                mc = CASE_RE.search(_squash(t))
                if mc and cur["case_number"] is None:
                    cur["case_number"] = "%s-%s" % (mc.group(1), mc.group(2))
                else:
                    cur["summary"] = (cur["summary"] + " " + t).strip()

    flush()
    _settle_loose_cases(incidents)
    for inc in incidents:
        inc.pop("_loose_cell", None)
    return incidents


# ---------------------------------------------------------------------------
# Article fetching
# ---------------------------------------------------------------------------

TITLE_TAG_RE = re.compile(r"<title>(.*?)</title>", re.S)


def fetch_article(aid):
    """Fetch a newsflash article page. Returns dict or None (404)."""
    body = http_get("%s/m/newsflash/Home/Detail/%d" % (BASE, aid))
    if body is None:
        return None
    text = body.decode("utf-8", errors="replace")
    tm = TITLE_TAG_RE.search(text)
    title = html_mod.unescape(tm.group(1)).strip() if tm else ""
    title = re.sub(r"\s*•\s*West University Place, TX.*$", "", title)
    title = re.sub(r"^News Flash Archive\s*-\s*", "", title)
    if "Weekly Crime Report" not in title:
        return None
    week_start, week_end = parse_week_range(title)
    # year of this report's week — used to snap PD year typos in date cells
    ref_year = int(week_start[:4]) if week_start else None

    doc_ids = sorted(set(int(x) for x in re.findall(r"/DocumentCenter/View/(\d+)", text)))
    incidents_inline = extract_inline_incidents(text, ref_year, (week_start, week_end))

    incidents = []
    pdf_bytes = None
    pdf_sha = None
    if doc_ids:
        # download the PDF (first doc id)
        pdf_bytes = http_get("%s/DocumentCenter/View/%d" % (BASE, doc_ids[0]))
        if pdf_bytes:
            pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
            incidents = extract_pdf_incidents(pdf_bytes, ref_year)
            cache_pdf(aid, doc_ids[0], pdf_bytes)
    if not incidents and incidents_inline:
        incidents = incidents_inline

    return {
        "newsflash_id": aid,
        "title": title,
        "week_start": week_start,
        "week_end": week_end,
        "doc_id": doc_ids[0] if doc_ids else None,
        "pdf_sha256": pdf_sha,
        "content_kind": "pdf" if doc_ids else "inline",
        "incidents": incidents,
    }


# ---------------------------------------------------------------------------
# Enumeration
# ---------------------------------------------------------------------------

LINK_RE = re.compile(r'href="/m/newsflash/Home/Detail/(\d+)"[^>]*aria-label="Open Article ([^"]+)"')


def enumerate_main_listing():
    """Latest ~100 articles across all categories; keep Weekly Crime Reports."""
    body = http_get("%s/m/newsflash" % BASE)
    if body is None:
        return {}
    text = body.decode("utf-8", errors="replace")
    found = {}
    for aid, title in LINK_RE.findall(text):
        title = html_mod.unescape(title)
        if "Weekly Crime Report" in title:
            found[int(aid)] = title
    # some rows may not carry aria-label; fall back to link text
    for aid, title in re.findall(
            r'href="/m/newsflash/Home/Detail/(\d+)"[^>]*>\s*(Weekly Crime Report[^<]*)', text):
        found[int(aid)] = html_mod.unescape(title).strip()
    return found


def enumerate_category45(max_pages=60):
    """Legacy crime-report archive via the HTMX Items endpoint."""
    found = {}
    page = 1
    while page <= max_pages:
        url = "%s/m/newsflash/Home/Items?cat=45&page=%d&sortBy=MostRecent" % (BASE, page)
        body = http_get(url, headers={"HX-Request": "true"})
        if body is None:
            break
        text = body.decode("utf-8", errors="replace")
        ids = re.findall(r"list-articles-category-45-(\d+)", text)
        if not ids:
            break
        titles = dict()
        for aid, title in LINK_RE.findall(text):
            titles[int(aid)] = html_mod.unescape(title)
        for aid, title in re.findall(
                r'href="/m/newsflash/Home/Detail/(\d+)"[^>]*>\s*(Weekly Crime Report[^<]*)', text):
            titles[int(aid)] = html_mod.unescape(title).strip()
        page_ids = [int(a) for a in ids]
        for aid in page_ids:
            if aid not in found:
                found[aid] = titles.get(aid, "")
        log.info("category45 page %d: %d articles", page, len(page_ids))
        page += 1
        time_sleep_global()
    return found


def deep_scan(id_from, id_to):
    """Probe article IDs directly; keep Weekly Crime Reports."""
    found = {}
    for aid in range(id_from, id_to + 1):
        art = fetch_article(aid)
        if art:
            found[aid] = art["title"]
            log.info("deep-scan found %d: %s", aid, art["title"][:60])
        time_sleep_global()
    return found


_sleep_state = {"delay": 0.4}


def time_sleep_global():
    time.sleep(_sleep_state["delay"])


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    newsflash_id     INTEGER PRIMARY KEY,
    title            TEXT,
    week_start       TEXT,
    week_end         TEXT,
    content_kind     TEXT,
    doc_id           INTEGER,
    pdf_sha256       TEXT,
    incident_count   INTEGER,
    fetched_at       TEXT
);
CREATE TABLE IF NOT EXISTS incidents (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    newsflash_id      INTEGER NOT NULL REFERENCES reports(newsflash_id),
    incident_date     TEXT,
    incident_time     TEXT,
    case_number       TEXT,
    offense           TEXT,
    summary           TEXT
);
CREATE INDEX IF NOT EXISTS idx_incidents_date ON incidents(incident_date);
CREATE INDEX IF NOT EXISTS idx_incidents_case ON incidents(case_number);
CREATE INDEX IF NOT EXISTS idx_incidents_report ON incidents(newsflash_id);
CREATE TABLE IF NOT EXISTS fetch_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at     TEXT,
    mode       TEXT,
    detail     TEXT
);
"""


def open_db(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def store_article(conn, art):
    """Upsert a report + its incidents. Returns True if (re)stored."""
    cur = conn.cursor()
    cur.execute("SELECT pdf_sha256, content_kind FROM reports WHERE newsflash_id=?",
                (art["newsflash_id"],))
    row = cur.fetchone()
    if row is not None:
        old_kind = row["content_kind"]
        old_sha = row["pdf_sha256"]
        # skip re-download/re-parse when nothing changed
        if old_kind == "pdf" and art["content_kind"] == "pdf" and old_sha and old_sha == art["pdf_sha256"]:
            return False
    cur.execute("""
        INSERT INTO reports (newsflash_id, title, week_start, week_end, content_kind,
                            doc_id, pdf_sha256, incident_count, fetched_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(newsflash_id) DO UPDATE SET
            title=excluded.title, week_start=excluded.week_start, week_end=excluded.week_end,
            content_kind=excluded.content_kind, doc_id=excluded.doc_id,
            pdf_sha256=excluded.pdf_sha256, incident_count=excluded.incident_count,
            fetched_at=excluded.fetched_at
    """, (art["newsflash_id"], art["title"], art["week_start"], art["week_end"],
          art["content_kind"], art["doc_id"], art["pdf_sha256"],
          len(art["incidents"]), datetime.now().isoformat(timespec="seconds")))
    cur.execute("DELETE FROM incidents WHERE newsflash_id=?", (art["newsflash_id"],))
    cur.executemany("""
        INSERT INTO incidents (newsflash_id, incident_date, incident_time, case_number, offense, summary)
        VALUES (?, ?, ?, ?, ?, ?)
    """, [(art["newsflash_id"], i["incident_date"], i["incident_time"],
           i["case_number"], i["offense"], i["summary"]) for i in art["incidents"]])
    conn.commit()
    return True


def known_ids(conn):
    return set(r[0] for r in conn.execute("SELECT newsflash_id FROM reports"))


def cache_pdf(newsflash_id, doc_id, pdf_bytes, dest_dir=None):
    """Write a fetched report PDF, creating the cache directory if needed.

    The cache (data/pdfs/) is local scratch. It is not committed and not
    served with the static site. `dest_dir` overrides PDF_DIR in tests.
    """
    directory = dest_dir or PDF_DIR
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, "%d_%d.pdf" % (newsflash_id, doc_id))
    with open(path, "wb") as f:
        f.write(pdf_bytes)
    return path


def delete_quiet_day_placeholders(conn):
    """Delete quiet-day placeholder incidents. Returns how many were removed.

    Refreshes reports.incident_count from the incidents table. Real incidents
    stay, including a blank offense cell on a case number.
    """
    rows = list(conn.execute(
        "SELECT id, case_number, offense, summary FROM incidents"))
    doomed = [
        row[0] for row in rows
        if is_quiet_day_placeholder(row[1], row[2] or "", row[3] or "")
    ]
    if doomed:
        conn.executemany(
            "DELETE FROM incidents WHERE id=?", [(i,) for i in doomed])
    conn.execute("""
        UPDATE reports SET incident_count = (
            SELECT COUNT(*) FROM incidents i
            WHERE i.newsflash_id = reports.newsflash_id
        )
    """)
    conn.commit()
    return len(doomed)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_run(conn, args):
    """Enumerate from listing + category archive, fetch anything new/changed."""
    listing = enumerate_main_listing()
    log.info("main listing: %d crime articles", len(listing))
    category = enumerate_category45()
    log.info("category45 archive: %d crime articles", len(category))

    all_ids = sorted(set(listing) | set(category))
    if args.deep_from is not None and args.deep_to is not None:
        deep = deep_scan(args.deep_from, args.deep_to)
        all_ids = sorted(set(all_ids) | set(deep))
    seen = known_ids(conn)
    new_ids = [i for i in all_ids if i not in seen]
    log.info("total crime articles enumerated: %d (%d new)", len(all_ids), len(new_ids))

    # default: only fetch IDs not already in the DB (cheap weekly runs);
    # --refetch-all re-fetches everything (full resync / parser-fix recovery)
    fetch_ids = all_ids if args.refetch_all else new_ids
    stored = 0
    for n, aid in enumerate(fetch_ids, 1):
        try:
            art = fetch_article(aid)
        except Exception as e:
            log.error("article %d failed: %s", aid, e)
            continue
        if art is None:
            log.warning("article %d no longer available (404)", aid)
            continue
        if store_article(conn, art):
            stored += 1
            log.info("stored %d: %s (%d incidents)", aid, art["title"][:60], len(art["incidents"]))
        time_sleep_global()
        if n % 25 == 0:
            log.info("...processed %d/%d", n, len(fetch_ids))
    conn.execute("INSERT INTO fetch_log (run_at, mode, detail) VALUES (?, ?, ?)",
                 (datetime.now().isoformat(timespec="seconds"), "run",
                  "enumerated=%d new=%d fetched=%d" % (len(all_ids), len(new_ids), len(fetch_ids))))
    conn.commit()
    log.info("done: %d reports (re)stored this run", stored)


def cmd_deep_scan(conn, args):
    found = deep_scan(args.deep_from, args.deep_to)
    log.info("deep-scan %d-%d found %d crime articles", args.deep_from, args.deep_to, len(found))
    stored = 0
    for aid in sorted(found):
        try:
            art = fetch_article(aid)
        except Exception as e:
            log.error("article %d failed: %s", aid, e)
            continue
        if art and store_article(conn, art):
            stored += 1
            log.info("stored %d: %s (%d incidents)", aid, art["title"][:60], len(art["incidents"]))
        time_sleep_global()
    conn.execute("INSERT INTO fetch_log (run_at, mode, detail) VALUES (?, ?, ?)",
                 (datetime.now().isoformat(timespec="seconds"), "deep-scan",
                  "range=%d-%d found=%d" % (args.deep_from, args.deep_to, len(found))))
    conn.commit()
    log.info("deep-scan done: %d reports stored", stored)


def cmd_status(conn, args):
    r = conn.execute("SELECT COUNT(*) c, MIN(week_start) lo, MAX(week_end) hi FROM reports").fetchone()
    print("reports: %d  |  week range: %s -> %s" % (r["c"], r["lo"], r["hi"]))
    rows = conn.execute("""
        SELECT substr(incident_date,1,4) yr, COUNT(*) c,
               SUM(CASE WHEN case_number IS NULL THEN 1 ELSE 0 END) no_case
        FROM incidents GROUP BY yr ORDER BY yr
    """).fetchall()
    print("incidents by year:")
    for row in rows:
        print("  %s: %6d incidents (%d missing case#)" % (row["yr"], row["c"], row["no_case"]))
    empty = conn.execute("SELECT COUNT(*) c FROM reports WHERE incident_count=0").fetchone()
    print("reports with 0 parsed incidents: %d" % empty["c"])
    if empty["c"]:
        for row in conn.execute("SELECT newsflash_id, title FROM reports WHERE incident_count=0 LIMIT 20"):
            print("   empty:", row["newsflash_id"], row["title"][:70])


def cmd_export(conn, args):
    import csv
    with open(args.csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["newsflash_id", "week_start", "week_end", "incident_date",
                    "incident_time", "case_number", "offense", "summary"])
        q = conn.execute("""
            SELECT r.newsflash_id, r.week_start, r.week_end,
                   i.incident_date, i.incident_time, i.case_number, i.offense, i.summary
            FROM incidents i JOIN reports r ON r.newsflash_id = i.newsflash_id
            ORDER BY i.incident_date, i.incident_time
        """)
        for row in q:
            w.writerow(list(row))
    print("exported to", args.csv)


def cmd_purge_placeholders(conn, args):
    removed = delete_quiet_day_placeholders(conn)
    log.info("removed %d quiet-day placeholder row(s)", removed)


def cmd_repair(conn, args):
    """Re-fetch reports that look wrong: parsed-empty, or containing
    year-typo incidents (|incident year - report week year| > 1)."""
    empty = [r[0] for r in conn.execute(
        "SELECT newsflash_id FROM reports WHERE incident_count=0")]
    bad_year = [r[0] for r in conn.execute("""
        SELECT DISTINCT i.newsflash_id
        FROM incidents i JOIN reports r ON r.newsflash_id = i.newsflash_id
        WHERE r.week_start IS NOT NULL AND i.incident_date IS NOT NULL
          AND ABS(CAST(substr(i.incident_date,1,4) AS INTEGER)
                - CAST(substr(r.week_start,1,4) AS INTEGER)) > 1
    """)]
    ids = sorted(set(empty) | set(bad_year))
    if not ids:
        log.info("nothing to repair")
        return
    log.info("repairing %d reports: %s", len(ids),
             ids if len(ids) <= 60 else "%d..%d" % (ids[0], ids[-1]))
    fixed = 0
    still_empty = 0
    for n, aid in enumerate(ids, 1):
        try:
            art = fetch_article(aid)
        except Exception as e:
            log.error("article %d failed: %s", aid, e)
            continue
        if art is None:
            log.warning("article %d no longer available (404)", aid)
            continue
        # force a fresh store even when the PDF sha is unchanged
        conn.execute("DELETE FROM reports WHERE newsflash_id=?", (aid,))
        if store_article(conn, art):
            fixed += 1
            if art["incidents"]:
                log.info("repaired %d: %s (%d incidents)",
                         aid, art["title"][:60], len(art["incidents"]))
            else:
                still_empty += 1
        time_sleep_global()
        if n % 20 == 0:
            log.info("...repaired %d/%d", n, len(ids))
    conn.execute("INSERT INTO fetch_log (run_at, mode, detail) VALUES (?, ?, ?)",
                 (datetime.now().isoformat(timespec="seconds"), "repair",
                  "targets=%d fixed=%d still_empty=%d" % (len(ids), fixed, still_empty)))
    conn.commit()
    log.info("repair done: %d refreshed, %d genuinely empty", fixed, still_empty)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--delay", type=float, default=0.4, help="seconds between requests")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="sync listing + category archive (+optional deep range)")
    p_run.add_argument("--deep-from", type=int, default=None)
    p_run.add_argument("--deep-to", type=int, default=None)
    p_run.add_argument("--refetch-all", action="store_true",
                       help="re-fetch every enumerated article, not just new ones")
    p_run.set_defaults(func=cmd_run)

    p_ds = sub.add_parser("deep-scan", help="probe an article ID range")
    p_ds.add_argument("--from", dest="deep_from", type=int, required=True)
    p_ds.add_argument("--to", dest="deep_to", type=int, required=True)
    p_ds.set_defaults(func=cmd_deep_scan)

    p_st = sub.add_parser("status", help="DB summary")
    p_st.set_defaults(func=cmd_status)

    p_ex = sub.add_parser("export", help="export incidents to CSV")
    p_ex.add_argument("--csv", default=os.path.join(ROOT, "data", "incidents.csv"))
    p_ex.set_defaults(func=cmd_export)

    p_pg = sub.add_parser(
        "purge-placeholders",
        help="delete quiet-day placeholder incidents (no case number)")
    p_pg.set_defaults(func=cmd_purge_placeholders)

    p_rp = sub.add_parser("repair", help="re-fetch empty / year-typo reports")
    p_rp.set_defaults(func=cmd_repair)

    args = ap.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S")
    _sleep_state["delay"] = args.delay
    conn = open_db(args.db)
    args.func(conn, args)


if __name__ == "__main__":
    main()
