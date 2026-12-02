#!/usr/bin/env python3
"""Sandbox: score every BPM source we have against answers we already trust.

The question is not "does source X return something" — every source returns
something. It is "when we have a known value, how often is X right, how far off
is it when it is wrong, how long does it take, and does it fail loudly".

Ground truth is Rekordbox: it is what the CDJ shows and what the collection was
built against. A method that cannot reproduce a known cut is not allowed near an
unknown one.

Tolerance is the one the crate already accepts: +/-0.5 is the same tempo,
+/-1.0 is the same tempo, and anything landing on 2x or 0.5x is an octave error
rather than a wrong tempo — a distinct failure worth counting separately, because
a half-tempo reading looks confident and is wrong by 2x.

    python3 sandbox/bench_methods.py             # 16 known cuts
    python3 sandbox/bench_methods.py --n 8
"""
import argparse
import json
import os
import random
import re
import statistics
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import verify_online as vo                     # noqa: E402
from openkey import camelot_to_open            # noqa: E402

UA = {"User-Agent": "vinyl-crate-verify/1.0 (personal collection tool)"}


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


# ---------------------------------------------------------------- methods
YOYAKU_CACHE = {}


def m_yoyaku(artist, title, album, cut):
    """Public shop API. Free, fast, and measured per pressing position."""
    cache = YOYAKU_CACHE
    rid = cut["_rid"]
    if rid not in cache:
        prod = vo.yoyaku_find(artist, album)
        cache[rid] = {"product": prod,
                      "tracks": vo.yoyaku_tracks(prod["id"]) if prod else []}
    tracks = cache[rid]["tracks"]
    if not tracks:
        return {"bpm": None, "key": None, "note": "not stocked"}
    t = vo.pick_yoyaku_track(tracks, title, cut["_side"], cut["n"])
    if not t:
        return {"bpm": None, "key": None, "note": "no matching position"}
    return {"bpm": t.get("bpm"), "key": camelot_to_open(t.get("camelot")),
            "note": f"{t.get('camelot')} conf {t.get('confidence')}"}


def m_deezer(artist, title, album, cut):
    """Deezer's public catalog carries a per-track `bpm` field. No auth, no browser.

    Search results do not include bpm, so a candidate has to be resolved to
    /track/<id>. Many underground IDs carry bpm 0 (never analysed), which is a
    miss rather than a zero-tempo track — hence walking a few candidates.
    """
    q = urllib.parse.quote(f"{artist} {title}")
    try:
        hits = _get(f"https://api.deezer.com/search?q={q}&limit=8").get("data") or []
    except Exception as exc:
        return {"bpm": None, "key": None, "note": f"search failed: {str(exc)[:40]}"}
    if not hits:
        return {"bpm": None, "key": None, "note": "no catalog match"}

    tried = 0
    for h in hits:
        hay = vo.norm(f"{h.get('title')} {(h.get('artist') or {}).get('name')}")
        if vo.title_score(title, hay) < 0.6:
            continue
        if not any(t in hay for t in vo._tokens(artist)):
            continue
        if tried >= 2:            # two lookups is enough; bpm 0 is not a tempo
            break
        tried += 1
        try:
            tr = _get(f"https://api.deezer.com/track/{h['id']}")
        except Exception:
            continue
        bpm = tr.get("bpm") or 0
        if bpm and 60 <= bpm <= 200:
            return {"bpm": round(float(bpm), 1), "key": None, "note": f"id {h['id']}"}
    return {"bpm": None, "key": None,
            "note": "matched but bpm 0" if tried else "no artist+title match"}


def m_beatport(artist, title, album, cut):
    """DJ-facing authority. Only reachable through Exa — the site is Cloudflared."""
    h = vo.exa_track_hit("beatport", ["beatport.com"], artist, title,
                         label=cut.get("_label"), catno=cut.get("_cat"))
    if not h:
        return {"bpm": None, "key": None, "note": "no indexed page"}
    return {"bpm": h.get("bpm"), "key": h.get("key"), "note": h.get("url", "")[-40:]}


def m_tunebat(artist, title, album, cut):
    """Spotify-derived aggregator. The source that produced 174 for an 87 BPM track."""
    # No label check here: tunebat and songbpm do not print a label or catalog
    # number, so demanding one would reject every hit instead of verifying it.
    h = vo.exa_track_hit("tunebat", ["tunebat.com", "songbpm.com"], artist, title)
    if not h:
        return {"bpm": None, "key": None, "note": "no indexed page"}
    return {"bpm": h.get("bpm"), "key": h.get("key"), "note": h.get("url", "")[-40:]}


def m_traxsource(artist, title, album, cut):
    """Indexed by Exa, unreachable by browser from a datacenter IP."""
    h = vo.exa_track_hit("traxsource", ["traxsource.com"], artist, title)
    if not h:
        return {"bpm": None, "key": None, "note": "no indexed page"}
    return {"bpm": h.get("bpm"), "key": h.get("key"), "note": h.get("url", "")[-40:]}


METHODS = [
    ("yoyaku",   m_yoyaku,   0.00),   # free
    ("deezer",   m_deezer,   0.00),   # free
    ("beatport", m_beatport, 0.02),   # one Exa search
    ("traxsource", m_traxsource, 0.02),
    ("tunebat",  m_tunebat,  0.02),
]


# ---------------------------------------------------------------- scoring
def classify(hit, truth):
    """same / near / octave / wrong / miss — the five outcomes that matter."""
    if not hit:
        return "miss"
    d = abs(hit - truth)
    if d <= 0.5:
        return "same"
    if d <= 1.0:
        return "near"
    for f in (2.0, 0.5, 3.0, 1.5):
        if abs(hit - truth * f) <= 1.0:
            return "octave"
    return "wrong"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=16)
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()

    data = json.load(open(os.path.join(ROOT, "records.json")))
    pool = []
    for rec in data["records"]:
        for side, cuts in rec["sides"].items():
            for c in cuts:
                if c.get("bpm") and c.get("bpm_source") == "rekordbox":
                    c["_rid"] = rec["id"]
                    c["_side"] = side
                    c["_artist"] = rec["artist"]
                    c["_album"] = rec["title"]
                    c["_label"] = rec.get("label")
                    c["_cat"] = rec.get("cat")
                    pool.append(c)

    random.seed(args.seed)
    by_record = {}
    for c in pool:
        by_record.setdefault(c["_rid"], []).append(c)
    for cuts in by_record.values():
        random.shuffle(cuts)
    order = list(by_record.values())
    random.shuffle(order)
    sample = []
    while len(sample) < min(args.n, len(pool)) and any(order):
        for cuts in order:
            if cuts and len(sample) < args.n:
                sample.append(cuts.pop())
    print(f"sandbox: {len(sample)} cuts with a known Rekordbox BPM\n")

    rows = []
    for c in sample:
        row = {"cut": c["n"], "title": c["title"], "artist": c["_artist"],
               "truth": c["bpm"], "results": {}}
        for name, fn, cost in METHODS:
            t0 = time.time()
            try:
                r = fn(c["_artist"], c["title"], c["_album"], c)
            except Exception as exc:
                r = {"bpm": None, "key": None, "note": f"error {str(exc)[:40]}"}
            r["ms"] = int((time.time() - t0) * 1000)
            r["verdict"] = classify(r.get("bpm"), c["bpm"])
            row["results"][name] = r
        rows.append(row)
        line = f"  {c['_artist'][:14]:14s} {str(c['title'])[:20]:20s} {c['bpm']:>6}"
        for name, _fn, _cost in METHODS:
            r = row["results"][name]
            line += f"  {name[:4]}:{str(r.get('bpm') or '-'):>6s}{r['verdict'][:4]:>5s}"
        print(line, flush=True)

    # ------------------------------------------------------------ report
    print("\n" + "=" * 78)
    print(f"{'method':10s} {'hit':>5s} {'same':>6s} {'near':>6s} {'oct':>5s} {'wrong':>6s} "
          f"{'miss':>5s} {'precision':>10s} {'median ms':>10s}")
    summary = {}
    for name, _fn, _cost in METHODS:
        verdicts = [r["results"][name]["verdict"] for r in rows]
        hits = [v for v in verdicts if v != "miss"]
        lat = [r["results"][name]["ms"] for r in rows]
        same = verdicts.count("same")
        near = verdicts.count("near")
        # precision = of the answers it gave, how many were the right tempo
        prec = (same + near) / len(hits) if hits else 0.0
        summary[name] = {"same": same, "near": near, "octave": verdicts.count("octave"),
                         "wrong": verdicts.count("wrong"), "miss": verdicts.count("miss"),
                         "precision": round(prec, 3),
                         "median_ms": int(statistics.median(lat)) if lat else None}
        print(f"{name:10s} {len(hits):>5d} {same:>6d} {near:>6d} {verdicts.count('octave'):>5d} "
              f"{verdicts.count('wrong'):>6d} {verdicts.count('miss'):>5d} {prec:>10.2%} "
              f"{summary[name]['median_ms']:>10d}")

    # which pair, when it agrees, is always right
    print("\npairwise agreement (both returned a value):")
    names = [m[0] for m in METHODS]
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            both, agree, agree_right = 0, 0, 0
            for r in rows:
                a, b = r["results"][names[i]], r["results"][names[j]]
                if not a.get("bpm") or not b.get("bpm"):
                    continue
                both += 1
                if abs(a["bpm"] - b["bpm"]) <= 1.0:
                    agree += 1
                    if abs(a["bpm"] - r["truth"]) <= 1.0:
                        agree_right += 1
            if both:
                print(f"  {names[i]:9s} + {names[j]:9s} both={both:2d} agree={agree:2d} "
                      f"agree&right={agree_right:2d}"
                      f"{'   <-- every agreement was correct' if agree and agree == agree_right else ''}")

    out = os.path.join(ROOT, "results", "sandbox_bench.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump({"sample": rows, "summary": summary}, open(out, "w"), indent=1, ensure_ascii=False)
    print(f"\n-> {out}")


if __name__ == "__main__":
    main()
