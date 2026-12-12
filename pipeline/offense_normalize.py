#!/usr/bin/env python3
"""Offense-text normalization for the public West U crime site.

Raw offense text from the PD weekly reports is free-form: 400+ distinct
strings covering ~30 offense families, with typos ("B MV", "Drug Paraphilia"),
compound cells ("Virtual Gate Hit/ Warrant Arrest"), and case numbers that
leaked into the offense column ("26 - 105 Theft").

This module maps raw text to a small set of neighbor-friendly canonical
categories. It is applied at PUBLISH time only — the SQLite database always
keeps the raw source text, so nothing here is destructive.

Pipeline: clean_raw -> split compounds -> canonicalize each part.
"""

import re

# Display order for the public UI (roughly by expected volume).
CATEGORIES = [
    "Theft",
    "Motor Vehicle (BMV)",
    "Fraud / Identity Theft",
    "Drugs",
    "Warrants",
    "Minor Accident / FSGI",
    "DWI",
    "Traffic Violations",
    "Evading / Pursuit",
    "Burglary",
    "Assault",
    "Robbery",
    "Criminal Mischief",
    "Trespass",
    "Weapons",
    "Public Intoxication / Alcohol",
    "Disturbance / Disorderly",
    "Threats / Harassment",
    "Suspicious Activity",
    "Welfare / Missing",
    "Found / Lost Property",
    "Virtual Gate / ALPR",
    "Animals",
    "Offense Not Listed",
    "Obstruction / False Reports",
    "Other",
]

# Exact-match overrides, keyed by the squashed form (lowercase, alnum only).
# These win over keyword rules.
# A blank offense cell is not a quiet day. Those placeholders are dropped
# before publish. A real incident whose offense cell the PD left empty is
# "Offense Not Listed". Do not invent an offense from the narrative.
SYNONYMS = {
    "": "Offense Not Listed",
    "bmv": "Motor Vehicle (BMV)",
    "bvm": "Motor Vehicle (BMV)",
    "bmvrd": "Motor Vehicle (BMV)",
    "autheft": "Theft",                       # "Auto theft" w/ typo'd space
    "thedft": "Theft",                          # "T heft"
    "mmdp": "Drugs",
    "edo": "Welfare / Missing",
    "emergencydetentionorder": "Welfare / Missing",
    "emotionaldistressedperson": "Welfare / Missing",
    "foundperson": "Welfare / Missing",
    "missingperson": "Welfare / Missing",
    "welfarecheck": "Welfare / Missing",
    "welfare": "Welfare / Missing",
    "alprhit": "Virtual Gate / ALPR",
    "virtualgate": "Virtual Gate / ALPR",
    "virtualgateh": "Virtual Gate / ALPR",
    "virtualgatehit": "Virtual Gate / ALPR",
    "fsgi": "Minor Accident / FSGI",
    "minoraccident": "Minor Accident / FSGI",
    "dwli": "Traffic Violations",
    "dwi": "DWI",
    "drivingwhileintoxicated": "DWI",
    "ucw": "Weapons",
    "weaponviolation": "Weapons",
    "idtheft": "Fraud / Identity Theft",
    "idtheft": "Fraud / Identity Theft",
    "fraud": "Fraud / Identity Theft",
    "forgery": "Fraud / Identity Theft",
    "forger": "Fraud / Identity Theft",
    "theft": "Theft",
    "theftofservice": "Theft",
    "mailtheft": "Theft",
    "felonytheft": "Theft",
    "arrestwarrant": "Warrants",
    "warrants": "Warrants",
    "warrantservice": "Warrants",
    "warrantservice s": "Warrants",
    "warrantarrest": "Warrants",
    "warrantpickup": "Warrants",
    "warrantpickup ": "Warrants",
    "warrantd": "Warrants",
    "burglaryofresidence": "Burglary",
    "burglaryresidence": "Burglary",
    "burglaryofahabitation": "Burglary",
    "burglaryofhabitation": "Burglary",
    "burglaryofabuilding": "Burglary",
    "burglaryofbuilding": "Burglary",
    "burglaryofbusiness": "Burglary",
    "burglaryofabusiness": "Burglary",
    "burglaryofabuildingorbusiness": "Burglary",
    "burglaryinprogress": "Burglary",
    "burglaryofamotorvehicle": "Motor Vehicle (BMV)",
    "attemptedburglaryofabuilding": "Burglary",
    "attemptedburglaryofhabitation": "Burglary",
    "attemptedburglaryofamotorvehicle": "Motor Vehicle (BMV)",
    "attemptedautheft": "Motor Vehicle (BMV)",
    "attemptedbmv": "Motor Vehicle (BMV)",
    "robbery": "Robbery",
    "assault": "Assault",
    "simpleassault": "Assault",
    "aggravatedassault": "Assault",
    "aggravatedassaultbythreat": "Assault",
    "aggravatedassaultwithadeadlyweapon": "Assault",
    "assaultbythreat": "Assault",
    "assaultcriminalmischief": "Assault",
    "sexualassault": "Assault",
    "indecentassault": "Assault",
    "criminalmischief": "Criminal Mischief",
    "cm": "Criminal Mischief",                    # not used; placeholder-safe
    "criminaltrespass": "Trespass",
    "trespass": "Trespass",
    "criminaltresspass": "Trespass",
    "publicintoxication": "Public Intoxication / Alcohol",
    "opencontainer": "Public Intoxication / Alcohol",
    "possessionofopenalcoholicbeverageinmotorvehicle": "Public Intoxication / Alcohol",
    "minorinpossessionofalcohol": "Public Intoxication / Alcohol",
    "disturbance": "Disturbance / Disorderly",
    "loudnoisedisturbance": "Disturbance / Disorderly",
    "noisedisturbance": "Disturbance / Disorderly",
    "disorderlyconduct": "Disturbance / Disorderly",
    "changedlanewhenunsafe disorderlyconduct": "Disturbance / Disorderly",
    "terroristicthreat": "Threats / Harassment",
    "terroristicthreats": "Threats / Harassment",
    "threats": "Threats / Harassment",
    "harassment": "Threats / Harassment",
    "telephoneharassment": "Threats / Harassment",
    "suspiciousperson": "Suspicious Activity",
    "suspiciousvehicle": "Suspicious Activity",
    "suspiciousactivity": "Suspicious Activity",
    "suspiciouscircumstance": "Suspicious Activity",
    "suspiciouscircumstances": "Suspicious Activity",
    "foundproperty": "Found / Lost Property",
    "founditem": "Found / Lost Property",
    "lostproperty": "Found / Lost Property",
    "recoveryofproperty": "Found / Lost Property",
    "recoveryofavehicle": "Found / Lost Property",
    "abandonedfoundproperty": "Found / Lost Property",
    "animalbite": "Animals",
    "dogbite": "Animals",
    "animalcruelty": "Animals",
    "animalatlarge": "Animals",
    "crueltytoanimals": "Animals",
    "trafficstop": "Traffic Violations",
    "trafficstopinvestigation": "Traffic Violations",
    "trafficarrest": "Traffic Violations",
    "trafficviolations": "Traffic Violations",
    "traffic": "Traffic Violations",
    "classctrafficviolations": "Traffic Violations",
    "evading": "Evading / Pursuit",
    "eluding": "Evading / Pursuit",
    "pursuit": "Evading / Pursuit",
    "purs uit": "Evading / Pursuit",
    "fleeingpoliceofficer": "Evading / Pursuit",
    "illegalracing": "Evading / Pursuit",
    "racinghighway": "Evading / Pursuit",
    "streetracing": "Evading / Pursuit",
    "recklessdriving": "Evading / Pursuit",
}
# NOTE: keys must already be squashed (no spaces); a few above keep spaces
# only where the typo'd space is meaningful — _squash_key() removes them all,
# so normalize keys through the same function before lookup.


def _squash_key(text):
    """Lowercase + strip every non-alphanumeric char (typo-tolerant keys)."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


# Squashed-key view of SYNONYMS (built once).
_SYL = {}
for _k, _v in SYNONYMS.items():
    _SYL[_squash_key(_k)] = _v

# Ordered keyword rules: first substring match (on the squashed part) wins.
# More specific rules must come before generic ones (e.g. "autotheft" before
# bare "theft").
_KEYWORD_RULES = [
    # vehicle-specific before generic theft/fraud
    (r"bmv|bvm|uumv|autheft|autotheft|motorvehicle|unauthorizeduseof",
     "Motor Vehicle (BMV)"),
    (r"stolenvehicle|recoveredstolen", "Motor Vehicle (BMV)"),
    (r"burglaryofamotorvehicle", "Motor Vehicle (BMV)"),
    # identity/fraud before generic theft
    (r"identitytheft|idtheft|id theft|fraud|forgery|creditcard|forger|"
     r"identifyinginformation|fictitious", "Fraud / Identity Theft"),
    # drugs
    (r"drug|paraphernalia|paraphilia|paraphenalia|marijuana|controlledsubstance|"
     r"narcotics|prohibitedsubstance|mmdp|manufactory|manufacture", "Drugs"),
    # weapons
    (r"weapon|firearm|handgun|ucw|criminalinstrument", "Weapons"),
    # warrants
    (r"warrant", "Warrants"),
    # accidents / FSGI (failure to stop and give information)
    (r"fsgi|minoraccident|accident|failuretostop|failedtostop|renderaid",
     "Minor Accident / FSGI"),
    # DWI before generic traffic
    (r"dwi|drivingwhileintoxicated|intoxicateddriving", "DWI"),
    # evasion / pursuit
    (r"evading|eluding|pursuit|detention|fleeing|racing|recklessdriving|"
     r"failuretostopataran|ranstop|runningastop", "Evading / Pursuit"),
    # burglary
    (r"burglary|habitation|breakandenter|inprogress", "Burglary"),
    # assault-type
    (r"assault|indecentassault", "Assault"),
    (r"robbery", "Robbery"),
    (r"mischief", "Criminal Mischief"),
    (r"trespass|tresspass", "Trespass"),
    # alcohol
    (r"intoxication|opencontainer|openalcoholic|minorinpossession",
     "Public Intoxication / Alcohol"),
    # disturbance / disorderly / 911 abuse
    (r"disturbance|noise|disorderly|abusivecalls|calls911|silent|911",
     "Disturbance / Disorderly"),
    # threats / harassment
    (r"terroristic|threat|harassment|intimatevisual", "Threats / Harassment"),
    # suspicious
    (r"suspicious", "Suspicious Activity"),
    # welfare / missing / EDO / child & family
    (r"missingperson|welfare|emotionaldistressed|foundperson|emergencydetention|"
     r"childendangerment|violenceagainstthefamily", "Welfare / Missing"),
    # animals
    (r"animal|dogbite|cruelty", "Animals"),
    # found / lost property
    (r"foundproperty|founditem|lostproperty|recoveryof|abandoned",
     "Found / Lost Property"),
    # traffic-equipment / licensing / plates / registration
    (r"driver|licens|registration|unregistered|financialresponsibility|"
     r"seatbelt|headlamp|headlight|taillight|plate|insignia|dealer|stopsign|"
     r"sidewalk|roadway|pedestrian|parkingfacing|obscured|defective|"
     r"nolight|bicycle|speeding|signal|changedlane|fixedobject|traffic|"
     r"runredlight", "Traffic Violations"),
    # obstruction of official duties / false reports / records tampering
    (r"interfer|resist|escape|fail|false|tamper|breachofcomputer|"
     r"protectiveorder|impersonating|trackingdevice|unlawfulconduct|"
     r"unlawfuluse|unlawfulinstallation|failuretoprovide|governmentrecord|"
     r"governmentaldocument", "Obstruction / False Reports"),
]
_KEYWORD_RULES = [(re.compile(p), c) for p, c in _KEYWORD_RULES]

# Leading case-number artifacts that leaked into the offense column,
# e.g. "26 - 105 Theft", "5 2 5 - 0679 Warrant Service", "21/0765".
_CASE_ARTIFACT_RE = re.compile(r"^[\d\s\-/]+")

# Split compound offense cells on "/" only. "&" is part of the single
# offense name "Failure to Stop & Give Information" (FSGI), not a separator.
_SPLIT_RE = re.compile(r"\s*/\s*")

# Offense cells that contain nothing but a case number (source column-shift
# corruption: the offense text leaked into the summary instead).
_PURE_CASE_RE = re.compile(r"^[\d\s\-/]+$")

# Leading offense phrase in a summary of the shape
# "Theft At approximately 7:26 AM, ..." / "ID Theft An officer was ..."
_SUMMARY_OFFENSE_RE = re.compile(
    r"^([A-Za-z][A-Za-z0-9\s'’/()\-&]{1,80}?)\s+(?=(?:At|An|Officers?|Deputies?)\b)")


def clean_raw(text):
    """Strip a leading case-number artifact and collapse whitespace."""
    if text is None:
        return ""
    t = text.strip()
    if t and t[0].isdigit():
        t2 = _CASE_ARTIFACT_RE.sub("", t, count=1).strip()
        if t2:  # only trust the strip when letters remain
            t = t2
    return re.sub(r"\s+", " ", t)


def split_compounds(text):
    """Split a compound offense cell ("A / B", "A & B") into parts."""
    return [p.strip() for p in _SPLIT_RE.split(text) if p.strip()]


def canonicalize_part(part):
    """Map one (already cleaned) offense fragment to a canonical category."""
    key = _squash_key(part)
    if key in _SYL:
        return _SYL[key]
    for rx, canon in _KEYWORD_RULES:
        if rx.search(key):
            return canon
    return "Other"


def _offense_from_summary(summary):
    """Recover an offense phrase from a column-shifted summary.

    When the source table shifted columns, the offense cell holds a case
    number and the summary begins with the offense text
    ("Theft At approximately ..."). Returns None when the summary gives
    no clean leading phrase.
    """
    if not summary:
        return None
    s = re.sub(r"\s+", " ", summary.strip())
    m = _SUMMARY_OFFENSE_RE.match(s)
    if m:
        phrase = m.group(1).strip().rstrip(",")
        if phrase:
            return phrase
    return None


def normalize(text, summary=None):
    """Raw offense text -> list of canonical categories (deduped, ordered).

    Pass `summary` to recover offenses from column-shifted rows whose
    offense cell holds only a case number.
    """
    cleaned = clean_raw(text)
    if _PURE_CASE_RE.match(cleaned or ""):
        recovered = _offense_from_summary(summary)
        if recovered:
            cleaned = clean_raw(recovered)
    if not cleaned:
        # Blank offense text. Do not read the narrative for a category:
        # the site reports the alleged offense the PD posted, and a blank
        # cell stays blank. "Offense Not Listed" is only the display bucket.
        return ["Offense Not Listed"]
    cats = []
    seen = set()
    for part in split_compounds(cleaned):
        c = canonicalize_part(part)
        if c not in seen:
            seen.add(c)
            cats.append(c)
    return cats or ["Other"]


if __name__ == "__main__":
    # smoke test: run every incident's raw offense text through normalize(),
    # weighted by incident count (not distinct-text count)
    import sqlite3
    import sys
    from collections import Counter

    import os
    here = os.path.dirname(os.path.abspath(__file__))
    default_db = os.path.join(here, "..", "data", "crime.db")
    db = sys.argv[1] if len(sys.argv) > 1 else default_db
    conn = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    counter = Counter()
    unmapped = Counter()
    total = 0
    for (offense, summary) in conn.execute(
            "SELECT offense, summary FROM incidents"):
        total += 1
        cats = normalize(offense or "", summary)
        for c in cats:
            counter[c] += 1
        if "Other" in cats:
            unmapped[offense or "<empty>"] += 1
    print("canonical category coverage (weighted by incidents):")
    for cat in CATEGORIES:
        if cat != "Other" and counter.get(cat):
            print("  %-32s %d" % (cat, counter[cat]))
    print("  %-32s %d" % ("Other", counter.get("Other", 0)))
    other_total = sum(unmapped.values())
    print("\ntotal incidents: %d | offenses touching Other: %d" % (total, other_total))
    for off, n in unmapped.most_common(40):
        print("   %4d  %r" % (n, off))
