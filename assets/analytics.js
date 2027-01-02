/* Shared analytics helpers for the static West U Crime Watch pages.
   Dates are YYYY-MM-DD. Coverage comes from published report week ranges. */
(function (root) {
  "use strict";

  function pad2(n) {
    return (n < 10 ? "0" : "") + n;
  }

  function parseISO(iso) {
    if (!iso || iso.length < 10) return null;
    var y = +iso.slice(0, 4);
    var m = +iso.slice(5, 7);
    var d = +iso.slice(8, 10);
    if (!(y >= 1 && m >= 1 && m <= 12 && d >= 1 && d <= 31)) return null;
    return { y: y, m: m, d: d, iso: iso.slice(0, 10) };
  }

  function toISO(y, m, d) {
    return y + "-" + pad2(m) + "-" + pad2(d);
  }

  function isLeap(year) {
    return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
  }

  function daysInMonth(year, month) {
    if (month === 2) return isLeap(year) ? 29 : 28;
    return [31, 0, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1];
  }

  function addDays(iso, n) {
    var p = parseISO(iso);
    if (!p) return "";
    var dt = new Date(Date.UTC(p.y, p.m - 1, p.d + n));
    return toISO(dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
  }

  function cmpISO(a, b) {
    if (a === b) return 0;
    return a < b ? -1 : 1;
  }

  function eachDay(start, end, fn) {
    var cur = start;
    var guard = 0;
    while (cur && end && cur <= end && guard < 8000) {
      fn(cur);
      cur = addDays(cur, 1);
      guard++;
    }
  }

  function daysInclusive(start, end) {
    if (!start || !end || start > end) return 0;
    var n = 0;
    eachDay(start, end, function () { n++; });
    return n;
  }

  function sameMonthDay(iso, year) {
    var p = parseISO(iso);
    if (!p) return "";
    var d = p.d;
    if (p.m === 2 && p.d === 29 && !isLeap(year)) d = 28;
    var dim = daysInMonth(year, p.m);
    if (d > dim) d = dim;
    return toISO(year, p.m, d);
  }

  function monthStart(ym) {
    return ym && ym.length >= 7 ? ym.slice(0, 7) + "-01" : "";
  }

  function monthEnd(ym) {
    if (!ym || ym.length < 7) return "";
    var y = +ym.slice(0, 4);
    var m = +ym.slice(5, 7);
    return toISO(y, m, daysInMonth(y, m));
  }

  function buildCoverage(reports) {
    var spans = [];
    var i;
    if (!Array.isArray(reports)) return { spans: [], covered: {}, first: "", last: "" };
    for (i = 0; i < reports.length; i++) {
      var row = reports[i];
      if (!row || !row[0] || !row[1]) continue;
      spans.push({ start: row[0], end: row[1], id: row[2] });
    }
    spans.sort(function (a, b) { return cmpISO(a.start, b.start) || cmpISO(a.end, b.end); });
    var covered = {};
    var first = spans.length ? spans[0].start : "";
    var last = "";
    for (i = 0; i < spans.length; i++) {
      if (!last || spans[i].end > last) last = spans[i].end;
      eachDay(spans[i].start, spans[i].end, function (day) { covered[day] = 1; });
    }
    return { spans: spans, covered: covered, first: first, last: last };
  }

  function coveredCount(coverage, start, end) {
    var n = 0;
    if (!coverage || !start || !end) return 0;
    eachDay(start, end, function (day) {
      if (coverage.covered[day]) n++;
    });
    return n;
  }

  function uncoveredDays(coverage, start, end) {
    var n = 0;
    if (!start || !end) return 0;
    eachDay(start, end, function (day) {
      if (!coverage || !coverage.covered[day]) n++;
    });
    return n;
  }

  function periodHasGap(coverage, start, end) {
    return uncoveredDays(coverage, start, end) > 0;
  }

  function coverageGaps(coverage) {
    var gaps = [];
    if (!coverage || !coverage.first || !coverage.last) return gaps;
    var gapStart = "";
    eachDay(coverage.first, coverage.last, function (day) {
      if (!coverage.covered[day]) {
        if (!gapStart) gapStart = day;
      } else if (gapStart) {
        gaps.push({ start: gapStart, end: addDays(day, -1) });
        gapStart = "";
      }
    });
    if (gapStart) gaps.push({ start: gapStart, end: coverage.last });
    return gaps;
  }

  function bucketRange(key, period) {
    if (!key) return null;
    if (period === "week") return { start: key, end: addDays(key, 6) };
    if (period === "month") return { start: monthStart(key), end: monthEnd(key) };
    if (period === "year") return { start: key + "-01-01", end: key + "-12-31" };
    if (period === "quarter") {
      var y = +key.slice(0, 4);
      var q = +key.slice(6);
      var m0 = (q - 1) * 3 + 1;
      return { start: toISO(y, m0, 1), end: monthEnd(toISO(y, m0 + 2, 1).slice(0, 7)) };
    }
    return null;
  }

  function bucketCoverage(coverage, key, period, archiveStart, archiveEnd) {
    var range = bucketRange(key, period);
    if (!range) return { covered: 0, total: 0, incomplete: false, outside: false };
    var start = range.start;
    var end = range.end;
    if (archiveStart && start < archiveStart) start = archiveStart;
    if (archiveEnd && end > archiveEnd) end = archiveEnd;
    if (!start || !end || start > end) {
      return { covered: 0, total: 0, incomplete: true, outside: true };
    }
    var total = daysInclusive(start, end);
    var covered = coveredCount(coverage, start, end);
    return {
      covered: covered,
      total: total,
      incomplete: covered < total,
      outside: false
    };
  }

  function countInRange(rows, start, end) {
    var n = 0;
    var i;
    for (i = 0; i < rows.length; i++) {
      var d = rows[i].date || "";
      if (d && d >= start && d <= end) n++;
    }
    return n;
  }

  function changeText(current, previous, hidePercent) {
    var delta = current - previous;
    var abs = (delta > 0 ? "+" : "") + delta.toLocaleString();
    if (hidePercent || previous === 0) {
      return { delta: delta, text: abs, percent: null };
    }
    var pct = (delta / previous) * 100;
    var pctText = (pct > 0 ? "+" : "") + pct.toFixed(1) + "%";
    return { delta: delta, text: abs + " (" + pctText + ")", percent: pct };
  }

  function latestReport(reports) {
    if (!Array.isArray(reports) || !reports.length) return null;
    var last = reports[reports.length - 1];
    return { start: last[0], end: last[1], id: last[2] };
  }

  function yoyWindows(opts) {
    var reports = opts.reports || [];
    var latest = latestReport(reports);
    var selectedYear = opts.year || "";
    var archiveEnd = (opts.meta && opts.meta.last_week_end) || (latest && latest.end) || "";
    if (!archiveEnd) return null;
    var latestYear = archiveEnd.slice(0, 4);
    var year = selectedYear ? +selectedYear : +latestYear;
    if (!(year >= 1)) return null;
    var currentStart = year + "-01-01";
    var currentEnd = String(year) === latestYear ? archiveEnd : year + "-12-31";
    var prevYear = year - 1;
    var prevStart = prevYear + "-01-01";
    var prevEnd = sameMonthDay(currentEnd, prevYear);
    return {
      year: year,
      prevYear: prevYear,
      currentStart: currentStart,
      currentEnd: currentEnd,
      prevStart: prevStart,
      prevEnd: prevEnd,
      leapNote: isLeap(year) !== isLeap(prevYear) &&
        (currentEnd.slice(5) >= "02-28" || prevEnd.slice(5) >= "02-28")
    };
  }

  function formatLong(iso) {
    var p = parseISO(iso);
    if (!p) return iso || "";
    var months = ["January", "February", "March", "April", "May", "June",
      "July", "August", "September", "October", "November", "December"];
    return months[p.m - 1] + " " + p.d + ", " + p.y;
  }

  function formatRange(start, end) {
    if (start === end) return formatLong(start);
    return formatLong(start) + " – " + formatLong(end);
  }

  root.WESTU_ANALYTICS = {
    pad2: pad2,
    parseISO: parseISO,
    toISO: toISO,
    isLeap: isLeap,
    daysInMonth: daysInMonth,
    addDays: addDays,
    daysInclusive: daysInclusive,
    sameMonthDay: sameMonthDay,
    monthStart: monthStart,
    monthEnd: monthEnd,
    buildCoverage: buildCoverage,
    coveredCount: coveredCount,
    uncoveredDays: uncoveredDays,
    periodHasGap: periodHasGap,
    coverageGaps: coverageGaps,
    bucketRange: bucketRange,
    bucketCoverage: bucketCoverage,
    countInRange: countInRange,
    changeText: changeText,
    latestReport: latestReport,
    yoyWindows: yoyWindows,
    formatLong: formatLong,
    formatRange: formatRange,
    yearWindow: yearWindow,
    inYearWindow: inYearWindow,
    parseRecordedTime: parseRecordedTime,
    weekdayIndex: weekdayIndex,
    offenseGroupKey: offenseGroupKey
  };

  function parseRecordedTime(value) {
    var text = String(value || "").trim();
    if (!text) return { status: "blank" };
    var match = text.match(/^(\d{1,2}):(\d{2})\s*([AaPp][Mm])$/);
    if (!match) return { status: "unclear" };
    var hour = +match[1];
    var minute = +match[2];
    var ap = match[3].toUpperCase();
    if (!(hour >= 1 && hour <= 12 && minute >= 0 && minute <= 59)) return { status: "unclear" };
    if (ap === "AM") hour = hour === 12 ? 0 : hour;
    else hour = hour === 12 ? 12 : hour + 12;
    return { status: "clear", hour: hour, minute: minute };
  }

  function weekdayIndex(iso) {
    var p = parseISO(iso);
    if (!p) return null;
    return new Date(Date.UTC(p.y, p.m - 1, p.d)).getUTCDay();
  }

  function offenseGroupKey(text) {
    return String(text || "").replace(/\s+/g, " ").trim().toLowerCase();
  }

  function yearWindow(year, fullYear, latestEnd) {
    var start = year + "-01-01";
    var end = fullYear ? year + "-12-31" : sameMonthDay(latestEnd, +year);
    return { start: start, end: end };
  }

  function inYearWindow(date, year, fullYear, latestEnd) {
    if (!date || date.slice(0, 4) !== String(year)) return false;
    var win = yearWindow(year, fullYear, latestEnd);
    return date >= win.start && date <= win.end;
  }
})(typeof window !== "undefined" ? window : global);
