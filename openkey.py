"""One place that knows how to spell a key.

The crate stores Rekordbox/Beatport keys as Camelot (`11A`, `6B`) because that
is what those tools emit, and renders Open Key on sleeve pages because that is
what a CDJ shows. Two conversions, one correct answer:

    Camelot 8B = C major = Open Key 1d
    Camelot 8A = A minor = Open Key 1m

so for **both** letters the number is ((camelot - 8) mod 12) + 1 and only the
suffix changes (B -> d, A -> m). An earlier version of this conversion used
(camelot - 5) for minor keys, which is off by three and turned 7A into 2m
instead of 11m — a wrong number printed with a confident label.
"""
import re

# Open Key numbering by note, in fifths from C.
FIFTHS = {"C": 1, "G": 2, "D": 3, "A": 4, "E": 5, "B": 6, "F#": 7,
          "C#": 8, "G#": 9, "D#": 10, "A#": 11, "F": 12}
ALIAS = {"DB": "C#", "EB": "D#", "GB": "F#", "AB": "G#", "BB": "A#",
         "CB": "B", "FB": "E"}

CAMELOT_RE = re.compile(r"^\s*(\d{1,2})\s*([AB])\s*$", re.I)


def camelot_to_open(camelot):
    """'11A' -> '4m', '6B' -> '11d'. None if it is not Camelot."""
    m = CAMELOT_RE.match(camelot or "")
    if not m:
        return None
    n, mode = int(m.group(1)), m.group(2).upper()
    if not 1 <= n <= 12:
        return None
    return f"{((n - 8) % 12) + 1}{'d' if mode == 'B' else 'm'}"


def note_to_open(note, mode):
    """'A' + 'minor' -> '1m'. Handles flats and maj/min spellings.

    Major keys count fifths from C (C=1d). Minor keys count from A (A=1m), which
    is three steps further round the circle — so C minor is 10m, not 1m. Using
    one table for both, as an earlier version did, silently shifts every minor
    key by three and lands on a key that mixes badly but looks plausible.
    """
    if not note:
        return None
    k = note.strip().upper().replace("♯", "#").replace("♭", "B")
    k = ALIAS.get(k, k)
    n = FIFTHS.get(k)
    if not n:
        return None
    minor = "maj" not in (mode or "").lower() and (mode or "").lower().startswith("m")
    if minor:
        return f"{((n - 4) % 12) + 1}m"
    return f"{n}d"


def display(cut):
    """Open Key for a cut, whatever shape the row is in.

    Canonical rows carry `key` as Open Key already. Legacy rows carried the
    Camelot number in `key` with the letter in `mode`, and catalogue rows carried
    a note name. One function so a page renderer cannot inherit the ambiguity.
    """
    if not isinstance(cut, dict):
        return ""
    cam = cut.get("camelot")
    if cam:
        v = camelot_to_open(cam)
        if v:
            return v
    k, m = cut.get("key"), cut.get("mode")
    if isinstance(k, int) and m in ("A", "B"):
        return camelot_to_open(f"{k}{m}") or ""
    if isinstance(k, str):
        if re.match(r"^\d{1,2}[dm]$", k.strip(), re.I):
            return k.strip().lower()
        v = camelot_to_open(k)
        if v:
            return v
        if m:
            return note_to_open(k, m) or ""
        # a catalogue row spells the mode inside the string: "F Minor", "C# maj"
        mm = re.match(r"^\s*([A-Ga-g][#b♯♭]?)\s*(maj|min|major|minor)?\s*$", k, re.I)
        if mm:
            v = note_to_open(mm.group(1), mm.group(2) or "major")
            if v:
                return v
    return ""


def to_open(value, mode=None):
    """Best-effort: accepts Camelot ('11A'), Open Key already ('4m'), or a note."""
    v = (value or "").strip()
    if CAMELOT_RE.match(v) and mode in (None, "", "A", "B"):
        return camelot_to_open(v)
    if re.match(r"^\d{1,2}[dm]$", v, re.I):
        return v.lower()
    if mode:
        return note_to_open(v, mode)
    return None
