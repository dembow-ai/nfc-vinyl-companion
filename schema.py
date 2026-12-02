"""One shape for a crate cut, and a checker for it.

The crate grew six writers and three meanings for the word "key": a Camelot
number plus a mode field, an Open Key string, and a note name like 'F Minor'.
That is how a sleeve page printed 11A as "11m" for months — every stage was
individually consistent and the field meant something different at each hop.

Canonical cut fields (everything else is tolerated and passed through):

    n            "A1" | "B2" | "1"
    title        str
    bpm          float, one decimal, or None
    bpm_source   "rekordbox" | "beatthis" | "beatthis+essentia" | "beatport" | ...
    key          Open Key string ("4m", "1d") or None   <- what a CDJ shows
    camelot      "11A" | "6B" or None                   <- what the sources speak
    key_source   same vocabulary as bpm_source

`camelot` is kept alongside `key` because every detector and catalogue speaks
Camelot and only the last step needs Open Key; storing both means the conversion
is never guessed at again, and `openkey.camelot_to_open` stays the single
implementation.
"""
import re

try:
    from openkey import camelot_to_open, note_to_open
except Exception:                                    # pragma: no cover
    camelot_to_open = note_to_open = None

CAMELOT_RE = re.compile(r"^\s*(\d{1,2})\s*([AB])\s*$")
OPENKEY_RE = re.compile(r"^\s*(\d{1,2})\s*([dmDM])\s*$")
NOTE_RE = re.compile(r"^\s*([A-Ga-g][#b♯♭]?)\s*(maj|min|major|minor)?\s*$", re.I)

SOURCES = {"rekordbox", "beatthis", "beatthis+essentia", "essentia", "beatport",
           "yoyaku", "tunebat", "songbpm", "traxsource", "deezer", "manual"}


def _clean_source(src):
    """'beatport+tunebat' is fine; anything else unknown is kept but flagged."""
    if not src:
        return None, []
    parts = [p.strip().lower() for p in str(src).split("+") if p.strip()]
    unknown = [p for p in parts if p not in SOURCES]
    return "+".join(parts), unknown


def normalize_cut(cut):
    """Return (canonical cut, warnings). Never raises: bad data becomes None."""
    out = dict(cut)
    warn = []

    bpm = out.get("bpm")
    if bpm is not None:
        try:
            out["bpm"] = round(float(bpm), 1)
        except (TypeError, ValueError):
            warn.append(f"bpm {bpm!r} is not a number; dropped")
            out["bpm"] = None

    for field in ("bpm_source", "key_source"):
        val, unknown = _clean_source(out.get(field))
        out[field] = val
        if unknown:
            warn.append(f"{field} has unknown source {unknown}")

    camelot = None
    m = CAMELOT_RE.match(str(out.get("camelot") or ""))
    if m:
        camelot = f"{int(m.group(1))}{m.group(2).upper()}"
    else:
        # legacy: key=<int> + mode=A|B  (Rekordbox rows)
        k, mode = out.get("key"), out.get("mode")
        if isinstance(k, int) and mode in ("A", "B"):
            camelot = f"{k}{mode}"
        elif isinstance(k, str):
            m2 = CAMELOT_RE.match(k)
            if m2:
                camelot = f"{int(m2.group(1))}{m2.group(2).upper()}"
    out["camelot"] = camelot

    key = out.get("key")
    open_key = None
    if camelot and camelot_to_open:
        open_key = camelot_to_open(camelot)
    elif isinstance(key, str):
        m3 = OPENKEY_RE.match(key)
        if m3:
            open_key = f"{int(m3.group(1))}{m3.group(2).lower()}"
        elif NOTE_RE.match(key) and note_to_open:
            m4 = NOTE_RE.match(key)
            note, mode = m4.group(1), (m4.group(2) or "")
            if mode:
                open_key = note_to_open(note, mode)
            else:
                warn.append(f"key {key!r} is a bare note; mode unknown")
    out["key"] = open_key

    # mode only ever meant "the letter half of Camelot"; once camelot exists it is
    # a second source of truth for the same fact, so it goes.
    if camelot:
        out.pop("mode", None)

    if out.get("bpm") and not out.get("bpm_source"):
        warn.append("bpm without a source")
    if out.get("key") and not out.get("key_source"):
        warn.append("key without a source")
    return out, warn


def normalize_doc(doc):
    """Normalise every cut in a records.json document."""
    warnings = []
    out = dict(doc)
    records = []
    for rec in doc.get("records", []):
        rec2 = dict(rec)
        sides = {}
        for side, cuts in (rec.get("sides") or {}).items():
            new_cuts = []
            for c in cuts:
                nc, w = normalize_cut(c)
                warnings.extend(f"{rec.get('artist')} — {rec.get('title')} {c.get('n')}: {x}"
                                for x in w)
                new_cuts.append(nc)
            sides[side] = new_cuts
        rec2["sides"] = sides
        records.append(rec2)
    out["records"] = records
    return out, warnings


def validate(doc):
    """Structural checks that must hold before anything is written to disk."""
    problems = []
    seen = set()
    for rec in doc.get("records", []):
        rid = rec.get("id")
        if rid in seen:
            problems.append(f"duplicate record id {rid}")
        seen.add(rid)
        if not rec.get("artist") or not rec.get("title"):
            problems.append(f"record {rid} missing artist or title")
        for side, cuts in (rec.get("sides") or {}).items():
            if not cuts:
                problems.append(f"record {rid} side {side} is empty")
            for c in cuts:
                if not c.get("n"):
                    problems.append(f"record {rid} has a cut with no position")
                if not c.get("title"):
                    problems.append(f"record {rid} {c.get('n')} has no title")
                bpm = c.get("bpm")
                if bpm is not None and not (40 <= float(bpm) <= 220):
                    problems.append(f"record {rid} {c.get('n')} bpm {bpm} out of range")
                k = c.get("key")
                if k is not None and not OPENKEY_RE.match(str(k)):
                    problems.append(f"record {rid} {c.get('n')} key {k!r} is not Open Key")
    return problems
