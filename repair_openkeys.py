#!/usr/bin/env python3
"""Rewrite every stored Open Key from the authoritative form of the same key.

Why this exists: four different scripts each converted keys their own way, and
three of them were wrong. Rekordbox rows held true Camelot, Beatport rows held
note names, Essentia rows held 'A minor', Yoyaku rows held a fifths index — so
the same key could be spelled three different ways in one file, and the printed
number was often the Camelot number with a different letter glued on.

Each source is now converted from the field that actually means something:

    rekordbox  key=11 mode=A       -> Camelot 11A  -> 4m
    beatport   key='F Minor'       -> note + scale -> 9m
    essentia   key_raw='A minor'   -> note + scale -> 1m
    yoyaku     cached camelot       -> 6A          -> 11m

    python3 repair_openkeys.py          # report only
    python3 repair_openkeys.py --apply
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from openkey import camelot_to_open, note_to_open   # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
REC = os.path.join(ROOT, "records.json")
CACHE = os.path.join(ROOT, "results", "yoyaku_by_record.json")
OUT = os.path.join(ROOT, "results", "openkey_repair.json")


def from_rekordbox(cut):
    k, m = cut.get("key"), cut.get("mode")
    if isinstance(k, int) and m in ("A", "B"):
        return camelot_to_open(f"{k}{m}"), f"camelot {k}{m}"
    return None, None


def from_beatport(cut):
    raw = cut.get("key")
    if not isinstance(raw, str):
        return None, None
    m = re.match(r"^\s*([A-Ga-g][#b♯♭]?)\s*(maj|min|major|minor)?\s*$", raw, re.I)
    if not m:
        return None, None
    return note_to_open(m.group(1), m.group(2) or ("minor" if "min" in raw.lower() else "major")), raw


def from_essentia(cut):
    raw = cut.get("key_raw") or ""
    parts = raw.split()
    if len(parts) >= 2:
        return note_to_open(parts[0], parts[1]), raw
    # Older rows predate key_raw. Their minor numbers came from the fifths table
    # without the A-relative shift, so the original note is recoverable exactly:
    # a stored 'Xm' means true = ((X - 4) mod 12) + 1. Majors were never wrong.
    legacy = cut.get("key")
    m = re.match(r"^(\d{1,2})m$", legacy or "")
    if m:
        n = int(m.group(1))
        return f"{((n - 4) % 12) + 1}m", f"legacy {legacy}"
    if re.match(r"^\d{1,2}d$", legacy or ""):
        return legacy, f"legacy {legacy}"
    return None, None


def from_yoyaku(cut, camelot_by_pos, tracks):
    """Position first; a one-sided 12" numbers its only cut 'A' where the shop
    says 'A1', so fall back to the title before giving up."""
    cam = camelot_by_pos.get(str(cut.get("n")).upper())
    if cam:
        return camelot_to_open(cam), f"camelot {cam}"
    want = re.sub(r"[^a-z0-9]+", " ", (cut.get("title") or "").lower()).strip()
    for t in tracks:
        have = re.sub(r"[^a-z0-9]+", " ", (t.get("title") or "").lower()).strip()
        if want and (want == have or want in have or have in want) and t.get("camelot"):
            return camelot_to_open(t["camelot"]), f"camelot {t['camelot']} (by title)"
    return None, None


def main():
    apply = "--apply" in sys.argv
    data = json.load(open(REC))
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}

    changed, same, unresolvable = [], 0, []
    for rec in data["records"]:
        rid = str(rec["id"])
        camelot_by_pos = {str(t.get("position")).upper(): t.get("camelot")
                          for t in (cache.get(rid, {}).get("tracks") or [])}
        for side, cuts in rec["sides"].items():
            for c in cuts:
                src = c.get("key_source")
                if not src:
                    continue
                if src == "rekordbox":
                    new, how = from_rekordbox(c)
                elif src == "beatport":
                    new, how = from_beatport(c)
                elif src == "essentia":
                    new, how = from_essentia(c)
                elif src == "yoyaku":
                    new, how = from_yoyaku(c, camelot_by_pos,
                                           cache.get(rid, {}).get("tracks") or [])
                else:
                    new, how = None, None

                if not new:
                    unresolvable.append({"record": f"{rec.get('artist')} — {rec.get('title')}",
                                         "cut": c["n"], "title": c["title"], "source": src,
                                         "key": c.get("key"), "key_raw": c.get("key_raw")})
                    continue
                old = c.get("openkey")
                if old == new:
                    same += 1
                    continue
                changed.append({"record": f"{rec.get('artist')} — {rec.get('title')}",
                                "cut": c["n"], "title": c["title"], "source": src,
                                "from": old, "to": new, "via": how})
                if apply:
                    c["openkey"] = new

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"changed": changed, "unresolvable": unresolvable},
              open(OUT, "w"), indent=1, ensure_ascii=False)
    if apply:
        json.dump(data, open(REC, "w"), indent=1, ensure_ascii=False)

    verb = "rewrote" if apply else "would rewrite"
    print(f"{verb} {len(changed)} keys · {same} already correct · "
          f"{len(unresolvable)} unresolvable")
    for row in changed[:24]:
        print(f"  {row['record'][:28]:28s} {row['cut']:3s} {str(row['title'])[:18]:18s} "
              f"{str(row['from']):>4s} -> {row['to']:<4s} ({row['source']}, via {row['via']})")
    if len(changed) > 24:
        print(f"  … {len(changed) - 24} more")
    if unresolvable:
        print("\nunresolvable:")
        for row in unresolvable[:10]:
            print(f"  {row['record'][:28]:28s} {row['cut']:3s} {row['source']:9s} key={row['key']!r} raw={row['key_raw']!r}")
    print(f"\n-> {OUT}")
    if not apply:
        print("dry run — re-run with --apply to write records.json")


if __name__ == "__main__":
    main()
