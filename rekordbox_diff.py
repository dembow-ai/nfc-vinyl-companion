#!/usr/bin/env python3
"""Diff Rekordbox analysis against Essentia (and Beatport where we have it).

Input: a rekordbox collection XML (File > Export Collection in xml).
Duplicates are collapsed first - the same audio analysed twice is one cut, not
two, and one copy giving 7B while another gives 4A is a finding, not a row.

    python3 rekordbox_diff.py [path/to/export.xml]
"""
import collections, csv, html, json, os, re, sys
import xml.etree.ElementTree as ET
from urllib.parse import unquote

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "results")

CANDIDATES = [
    os.path.expanduser("~/Library/Pioneer/rekordbox/XML/rekordbox_export.xml"),
    os.path.expanduser("~/Downloads/rekordbox_export.xml"),
    os.path.expanduser("~/Desktop/rekordbox_export.xml"),
    os.path.expanduser("~/Documents/rekordbox_export.xml"),
]
BP_CAMELOT = {"1B": "1d", "2B": "2d", "3B": "3d", "4B": "4d", "5B": "5d", "6B": "6d",
              "7B": "7d", "8B": "8d", "9B": "9d", "10B": "10d", "11B": "11d", "12B": "12d",
              "1A": "1m", "2A": "2m", "3A": "3m", "4A": "4m", "5A": "5m", "6A": "6m",
              "7A": "7m", "8A": "8m", "9A": "9m", "10A": "10m", "11A": "11m", "12A": "12m"}


def find_xml():
    if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
        return sys.argv[1]
    for p in CANDIDATES:
        if os.path.exists(p):
            return p
    sys.exit("no rekordbox XML found - export one (File > Export Collection in xml)")


def nz(s):
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s or "")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def load_rekordbox(path):
    tree = ET.parse(path)
    tracks = []
    for t in tree.iter("TRACK"):
        loc = unquote(t.get("Location") or "")
        loc = loc.replace("file://localhost", "")
        try:
            bpm = float(t.get("AverageBpm") or 0) or None
        except ValueError:
            bpm = None
        ton = (t.get("Tonality") or "").strip().upper()
        tracks.append({"name": t.get("Name") or "", "artist": t.get("Artist") or "",
                       "path": loc, "bpm": bpm, "camelot": ton or None,
                       "openkey": BP_CAMELOT.get(ton), "size": t.get("Size")})
    return tracks


def load_essentia():
    """basename(normalized) -> row; keeps the highest-confidence copy."""
    m = {}
    for line in open(os.path.join(ROOT, "analysis.jsonl")):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if not d.get("ok"):
            continue
        base = nz(os.path.splitext(os.path.basename(d["file"]))[0])
        prev = m.get(base)
        if prev is None or (d.get("bpm_conf") or -9) > (prev.get("bpm_conf") or -9):
            m[base] = d
    return m


def load_beatport():
    """normalized disc title -> cut, keyed loosely; matched later by title."""
    out = []
    p = os.path.join(OUT, "online_values.json")
    if os.path.exists(p):
        for rid, cuts in json.load(open(p)).items():
            for pos, v in cuts.items():
                out.append(dict(v, record=rid, pos=pos))
    return out


def tempo_state(a, b, tol=0.015):
    if not a or not b:
        return "missing"
    if abs(a - b) / max(a, b) <= tol:
        return "same"
    if abs(a / b - 2) <= 0.03 or abs(b / a - 2) <= 0.03:
        return "octave"
    return "different"


def main():
    path = find_xml()
    print(f"xml: {path}", flush=True)
    rb = load_rekordbox(path)
    print(f"rekordbox rows: {len(rb)}", flush=True)

    # collapse exact duplicates (same path), then flag same-name different-key
    by_path = collections.OrderedDict()
    for t in rb:
        by_path.setdefault(t["path"], []).append(t)
    uniq = [v[0] for v in by_path.values()]
    name_groups = collections.defaultdict(set)
    for t in uniq:
        name_groups[nz(t["name"])].add(t["camelot"])
    conflicts = {k: v for k, v in name_groups.items() if len(v) > 1 and "" not in v}

    ess = load_essentia()
    bp = load_beatport()

    # the 109 files that are actually this crate
    crate = set()
    if os.path.exists("/tmp/rip_hits.json"):
        for paths in json.load(open("/tmp/rip_hits.json")).values():
            for p in paths:
                crate.add(unquote(p))

    rows = []
    for t in uniq:
        if not t["bpm"] and not t["camelot"]:
            continue
        base = nz(t["name"])
        e = ess.get(base)
        if not e and len(base) >= 8:   # filename often carries extra tokens
            cands = [k for k in ess if len(k) >= 8 and base and (base in k or k in base)]
            e = ess[cands[0]] if cands else None

        row = {"file": os.path.basename(t["path"]), "title": t["name"], "artist": t["artist"],
               "in_crate": t["path"] in crate,
               "rb_bpm": t["bpm"], "rb_key": t["openkey"], "rb_camelot": t["camelot"],
               "e_bpm": e["bpm"] if e else None, "e_key": e["openkey"] if e else None,
               "e_conf": e.get("bpm_conf") if e else None}
        row["tempo"] = tempo_state(row["rb_bpm"], row["e_bpm"])
        row["keymatch"] = ("same" if row["rb_key"] and row["rb_key"] == row["e_key"]
                           else "diff" if row["rb_key"] and row["e_key"] else "missing")
        rows.append(row)

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "rb_vs_essentia.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    c = collections.Counter(r["tempo"] for r in rows)
    k = collections.Counter(r["keymatch"] for r in rows)
    crate_rows = [r for r in rows if r["in_crate"]]
    cc = collections.Counter(r["tempo"] for r in crate_rows)
    ck = collections.Counter(r["keymatch"] for r in crate_rows)

    print(f"\nlibrary      : {len(rows)} analysed cuts ({len(rb)} rows, {len(rb)-len(uniq)} duplicates collapsed)")
    print(f"  tempo same {c['same']}  octave {c['octave']}  different {c['different']}  missing {c['missing']}")
    print(f"  key   same {k['same']}  different {k['diff']}  missing {k['missing']}")
    print(f"\nYOUR CRATE   : {len(crate_rows)} cuts")
    print(f"  tempo same {cc['same']}  octave {cc['octave']}  different {cc['different']}  missing {cc['missing']}")
    print(f"  key   same {ck['same']}  different {ck['diff']}  missing {ck['missing']}")

    if conflicts:
        print(f"\nsame title, different key across copies: {len(conflicts)}")
        for name, keys in list(conflicts.items())[:10]:
            print(f"   {name[:40]:40} {sorted(k for k in keys if k)}")
    bad = [r for r in crate_rows if r["tempo"] in ("different", "octave") or r["keymatch"] == "diff"]
    print(f"\n{len(bad)} crate cuts need attention:")
    for r in bad[:50]:
        print(f"   {r['title'][:24]:24} rb {str(r['rb_bpm']):>6} {str(r['rb_camelot']):>3} | "
              f"ess {str(r['e_bpm']):>6} {str(r['e_key']):>3} | tempo {r['tempo']}, key {r['keymatch']}")
    print(f"\n-> {os.path.join(OUT,'rb_vs_essentia.csv')}")


if __name__ == "__main__":
    main()
