#!/usr/bin/env python3
"""Compare the keys we already hold against Yoyaku's, per pressing position.

Deliberately read-only. Key disagreements are not the same kind of fact as BPM
disagreements: a half-tempo reading is obvious on a sleeve (86 vs 172), but 2m
versus 3m is two letters and nobody notices it while mixing — they notice the
train wreck. So this prints the pairs and writes results/key_check.json, and
nothing is written into records.json without a separate decision.

    python3 check_keys.py              # whole crate
    python3 check_keys.py --only 38582463
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fill_online import camelot_to_open, note_to_open   # noqa: E402
import verify_online as vo                              # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
REC = os.path.join(ROOT, "records.json")
OUT = os.path.join(ROOT, "results", "key_check.json")
CACHE = os.path.join(ROOT, "results", "yoyaku_by_record.json")


def our_openkey(cut):
    """Open Key as the sleeve pages render it, whichever way the row got filled."""
    if cut.get("openkey"):
        return str(cut["openkey"]).strip()
    n, mode = cut.get("key"), cut.get("mode")
    if isinstance(n, int) and mode in ("A", "B"):
        return f"{n}{'m' if mode == 'A' else 'd'}"
    return None


def yoyaku_key(track):
    """verify_online already flattens the API payload, so read its fields."""
    # Yoyaku's own "openkey" field is a fifths index from C, not Open Key
    # (it calls E minor 5m where Beatport says 2m), so always go via Camelot.
    if track.get("camelot"):
        return camelot_to_open(track["camelot"]), track["camelot"], "camelot"
    return None, None, None


def main():
    only = None
    if "--only" in sys.argv:
        only = str(sys.argv[sys.argv.index("--only") + 1])

    data = json.load(open(REC))
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}

    agree, disagree, filled_blank, no_source = [], [], [], []
    records_touched = 0

    for rec in data["records"]:
        rid = str(rec["id"])
        if only and rid != only:
            continue

        if rid not in cache:
            prod = vo.yoyaku_find(rec.get("artist") or "", rec.get("title") or "")
            cache[rid] = {"product": prod, "tracks": vo.yoyaku_tracks(prod["id"]) if prod else []}
            json.dump(cache, open(CACHE, "w"), indent=1, ensure_ascii=False)
        tracks = cache[rid]["tracks"]
        if not tracks:
            for side, cuts in rec["sides"].items():
                for c in cuts:
                    no_source.append({"record": f"{rec.get('artist')} — {rec.get('title')}",
                                      "id": rid, "cut": c["n"], "title": c["title"],
                                      "ours": our_openkey(c), "theirs": None})
            continue

        records_touched += 1
        for side, cuts in rec["sides"].items():
            for c in cuts:
                t = vo.pick_yoyaku_track(tracks, c["title"], side, c["n"])
                theirs, camelot, _how = yoyaku_key(t) if t else (None, None, None)
                ours = our_openkey(c)
                row = {"record": f"{rec.get('artist')} — {rec.get('title')}", "id": rid,
                       "cut": c["n"], "title": c["title"], "ours": ours,
                       "theirs": theirs, "camelot": camelot,
                       "source": c.get("key_source"),
                       "confidence": (t or {}).get("confidence")}
                if not theirs:
                    no_source.append(row)
                elif not ours:
                    filled_blank.append(row)
                elif ours.lower() == theirs.lower():
                    agree.append(row)
                else:
                    disagree.append(row)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"agree": agree, "disagree": disagree,
               "blank_ours": filled_blank, "no_yoyaku": no_source},
              open(OUT, "w"), indent=1, ensure_ascii=False)

    print(f"records with Yoyaku data: {records_touched}")
    print(f"  agree        {len(agree)}")
    print(f"  disagree     {len(disagree)}")
    print(f"  ours blank   {len(filled_blank)}   ← Yoyaku can fill these")
    print(f"  no Yoyaku    {len(no_source)}")

    if disagree:
        print("\ndisagreements:")
        for r in disagree:
            print(f"  {r['record'][:30]:30s} {r['cut']:3s} {str(r['title'])[:20]:20s} "
                  f"ours {r['ours']:3s} ({r['source']})  yoyaku {r['theirs']:3s} "
                  f"[{r['camelot']}]  conf {r['confidence']}")

    if filled_blank:
        print("\nours blank, Yoyaku has one:")
        for r in filled_blank[:15]:
            print(f"  {r['record'][:30]:30s} {r['cut']:3s} {str(r['title'])[:20]:20s} "
                  f"→ {r['theirs']:3s} [{r['camelot']}]  conf {r['confidence']}")

    print(f"\n-> {OUT}")


if __name__ == "__main__":
    main()
