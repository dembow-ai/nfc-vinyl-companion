#!/usr/bin/env python3
"""Write Rekordbox BPM/key into records.json.

Rekordbox is the authority: same engine the CDJs use, and its notation is
already Camelot, which converts 1:1 to the Open Key printed on the sleeves.

Keys are tagged key_source="rekordbox" so a wrong one is traceable rather than
silent - the three engines only agreed on 1 track in 10.

    python3 update_records.py --dry
    python3 update_records.py
"""
import csv, json, os, re, shutil, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CSV = os.path.join(ROOT, "results", "crate_final.csv")
REC = os.path.join(ROOT, "records.json")


def nz(s):
    # keep parentheticals: "Chasm (Pugilist Remix)" must not collapse to "Chasm"
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def main():
    dry = "--dry" in sys.argv
    rows = list(csv.DictReader(open(CSV)))
    by_rec = {}
    for r in rows:
        by_rec.setdefault(str(r["rid"]), []).append(r)

    doc = json.load(open(REC))
    records = doc["records"]

    filled = skipped = 0
    for rec in records:
        rid = str(rec["id"])
        cands = by_rec.get(rid, [])
        if not cands:
            continue
        for side, cuts in (rec.get("sides") or {}).items():
            for cut in cuts:
                ct = nz(cut.get("title", ""))
                best = None
                # 1) exact title, 2) shortest title that contains it
                for r in cands:
                    if nz(r["title"]) == ct:
                        best = r
                        break
                if best is None and ct:
                    fits = [r for r in cands if ct in nz(r["title"])]
                    if fits:
                        best = min(fits, key=lambda r: len(nz(r["title"])))
                if best is None:
                    for r in cands:
                        if r["pos"] and r["pos"].upper() == str(cut.get("n", "")).upper():
                            best = r
                            break
                if best is None or not best["chosen_bpm"]:
                    skipped += 1
                    continue

                cut["bpm"] = round(float(best["chosen_bpm"]), 2)
                ok = (best["chosen_key"] or "").strip()
                m = re.match(r"^(\d{1,2})\s*([dm])$", ok)
                if m:
                    cut["key"] = int(m.group(1))
                    cut["mode"] = "B" if m.group(2) == "d" else "A"
                    cut["openkey"] = ok          # what goes on the sleeve
                cut["bpm_source"] = best["source"]
                cut["key_source"] = best["source"]
                filled += 1

    print(f"filled {filled} cuts · {skipped} left unmatched")

    if dry:
        for rec in records[:3]:
            print(f"\n{rec['artist']} — {rec['title']}")
            for side, cuts in (rec.get("sides") or {}).items():
                for c in cuts:
                    print(f"  {c.get('n','')} {c.get('title','')[:34]:34} {c.get('bpm','—'):>7} {c.get('key') or '—'}")
        return

    shutil.copy(REC, REC + ".bak")
    with open(REC, "w") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
    print(f"wrote {REC} (backup at records.json.bak)")


if __name__ == "__main__":
    main()
