#!/usr/bin/env python3
"""Merge all three sources into one crate table.

Authority order: Rekordbox > Essentia > Beatport-online.
Rekordbox wins because it is the system the records get mixed in, its notation is
already Camelot, and it covers everything that has been analyzed.

Key comparison distinguishes three states, because lumping them together
overstated the disagreement badly:
  same      identical
  relative  same tonic, opposite mode (8A vs 8B) - harmonically adjacent, not an error
  different anything else

    python3 merge_crate.py /Users/suhaas/Documents/rkb.xml
"""
import csv, collections, html, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rekordbox_diff as rbd

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "results")
POS_RE = re.compile(r"(?:^|[\s_\-])([AB]\d{1,2})(?:[\s_\-.]|$)")
NUM_RE = re.compile(r"^(\d{1,2})[\s._\-]+")


def pos_of(name):
    stem = os.path.splitext(name)[0].upper()
    m = POS_RE.search(stem)
    if m:
        return m.group(1)
    m = NUM_RE.match(stem)
    if m:
        return f"#{int(m.group(1))}"
    return ""


def key_state(a, b):
    if not a or not b:
        return "missing"
    if a == b:
        return "same"
    if a[:-1] == b[:-1] and a[-1] != b[-1]:
        return "relative"
    return "different"


def main():
    xml = sys.argv[1] if len(sys.argv) > 1 else None
    rb = rbd.load_rekordbox(xml or rbd.find_xml())

    # join Essentia on exact file path - no fuzzy title matching, which paired
    # "Fourier Dust" with Chasm's analysis and invented disagreements
    ess_path = {}
    for line in open(os.path.join(ROOT, "analysis.jsonl")):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("path"):
            ess_path[os.path.normpath(d["path"])] = d
    ess = rbd.load_essentia()
    online = rbd.load_beatport()

    # file path -> record id
    rec_of = {}
    for rid, paths in json.load(open("/tmp/rip_hits.json")).items():
        for p in paths:
            rec_of[p] = str(rid)

    records = {str(r["id"]): r for r in json.load(open(os.path.join(ROOT, "records.json")))["records"]}

    # collapse rekordbox duplicates by path, noting disagreements between copies
    by_path = collections.OrderedDict()
    for t in rb:
        by_path.setdefault(t["path"], []).append(t)

    online_by_title = {}
    for o in online:
        online_by_title[rbd.nz(o.get("title", ""))] = o

    rows = []
    for path, copies in by_path.items():
        rid = rec_of.get(path)
        if not rid:
            continue
        t = copies[0]
        e = ess_path.get(os.path.normpath(path))
        base = rbd.nz(t["name"])
        on = online_by_title.get(base)

        keys_seen = {c["openkey"] for c in copies if c["openkey"]}
        rb_key = t["openkey"]
        e_key = e["openkey"] if e else None
        on_key = on.get("openkey") if on else None

        chosen, src = None, None
        if t["bpm"] and rb_key:
            chosen, src = (t["bpm"], rb_key), "rekordbox"
        elif on_key:
            chosen, src = (on.get("bpm"), on_key), "beatport"
        elif e_key:
            chosen, src = (e["bpm"], e_key), "essentia"

        rows.append({
            "record": records[rid].get("artist", "") + " — " + records[rid].get("title", ""),
            "rid": rid, "pos": pos_of(t["name"]) or pos_of(path),
            "title": t["name"], "file": os.path.basename(path),
            "rb_bpm": t["bpm"], "rb_key": rb_key, "rb_camelot": t["camelot"],
            "ess_bpm": e["bpm"] if e else None, "ess_key": e_key,
            "ess_conf": e.get("bpm_conf") if e else None,
            "bp_bpm": on.get("bpm") if on else None, "bp_key": on_key,
            "tempo": rbd.tempo_state(t["bpm"], e["bpm"] if e else None) if e else "missing",
            "key": key_state(rb_key, e_key) if e else "missing",
            "copies": len(copies), "copies_disagree": len(keys_seen) > 1,
            "chosen_bpm": chosen[0] if chosen else None,
            "chosen_key": chosen[1] if chosen else None,
            "source": src,
        })

    rows.sort(key=lambda r: (r["record"].lower(), r["pos"]))
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "crate_final.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    t = collections.Counter(r["tempo"] for r in rows)
    k = collections.Counter(r["key"] for r in rows)
    src = collections.Counter(r["source"] for r in rows)
    print(f"{len(rows)} crate cuts")
    print(f"  tempo : same {t['same']}  octave {t['octave']}  different {t['different']}  unanalysed {t['missing']}")
    print(f"  key   : same {k['same']}  relative {k['relative']}  different {k['different']}  unanalysed {k['missing']}")
    print(f"  source: " + "  ".join(f"{a} {b}" for a, b in src.items()))
    dup = [r for r in rows if r["copies_disagree"]]
    print(f"  copies disagreeing on key: {len(dup)}")
    missing = [r for r in rows if not r["rb_bpm"]]
    print(f"\nunanalysed in rekordbox ({len(missing)}):")
    for r in missing[:20]:
        print(f"   {r['title'][:34]:34} {r['record'][:30]}")
    print(f"\n-> {os.path.join(OUT,'crate_final.csv')}")


if __name__ == "__main__":
    main()
