#!/usr/bin/env python3
"""Fill missing BPM/key by committee, and refuse to guess when there is no committee.

Measured in sandbox/bench_methods.py against 40 cuts whose Rekordbox tempo is
already known — this is why the rules below are what they are:

    source        hits/40   precision   median latency
    yoyaku          17        76.5%       ~1.3 s   (free; only for stocked records)
    beatport        19        68.4%       ~1.5 s   (one Exa search)
    tunebat         16        62.5%       ~2.7 s   (one Exa search, Spotify-derived)
    deezer           3        66.7%       ~0.7 s   (free, thin catalog)
    traxsource       0          —         ~2.7 s   (Exa does not index track pages: dropped)

    one source alone              7/17 correct    41%
    two or more sources agreeing 12/12 correct   100%

So: agreement is the product, not the answer. A lone hit is not written, however
plausible it looks — 41% is worse than the coin flip it pretends to replace.
Octave pairs (69 vs 138) count as agreement, because that is the same pulse seen
at half tempo, and it is the single most common disagreement between sources.

Cost control: sources are asked cheapest-first and the chain stops as soon as two
agree, so most cuts never reach a paid search.

    python3 enrich.py                  # dry run, whole crate
    python3 enrich.py --apply
    python3 enrich.py --only 38978342 --apply
    python3 enrich.py --limit 10 --workers 6
"""
import argparse
import json
import os
import statistics
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from sandbox.bench_methods import (             # noqa: E402
    m_yoyaku, m_deezer, m_beatport, m_tunebat,
)

CACHE_PATH = os.path.join(ROOT, "results", "enrich_cache.json")
REPORT = os.path.join(ROOT, "results", "enrich_report.json")

# Ordered by (cost, measured precision). yoyaku and deezer are free; the Exa
# sources are only reached when the free pair has not already agreed.
CHAIN = [
    ("yoyaku", m_yoyaku, 0.00),
    ("deezer", m_deezer, 0.00),
    ("beatport", m_beatport, 0.02),
    ("tunebat", m_tunebat, 0.02),
]
STRONG = {"yoyaku", "beatport", "deezer"}     # tunebat alone never settles anything

_lock = threading.Lock()


# --------------------------------------------------------------- helpers
def same_pulse(a, b, tol=1.0):
    """True when two tempos are the same pulse at different metrical levels."""
    return any(abs(a - b * f) <= tol for f in (1.0, 2.0, 0.5, 3.0, 1 / 3))


def cluster(candidates, tol=1.5):
    groups = []
    for src, bpm in candidates:
        for g in groups:
            if any(same_pulse(bpm, other, tol) for _s, other in g):
                g.append((src, bpm))
                break
        else:
            groups.append([(src, bpm)])
    return groups


def agreeing_sources(candidates):
    """The largest set of distinct sources that hear the same pulse."""
    if not candidates:
        return [], []
    groups = cluster(candidates)
    groups.sort(key=len, reverse=True)
    best = groups[0]
    return best, groups[1:]


def pick_value(group, neighbours):
    """One number from a group of octave-equivalent opinions.

    Prefer the value near what the rest of the record does — a 12" is usually
    internally consistent, and that settles 69 vs 138 better than any ranking
    between sources. Otherwise prefer the normal dance range.
    """
    values = [bpm for _s, bpm in group]
    if neighbours:
        med = statistics.median(neighbours)
        return min(values, key=lambda v: abs(v - med))
    in_range = [v for v in values if 85 <= v <= 180]
    return max(in_range) if in_range else values[0]


def ask(cut, rec, cache):
    """Query sources cheapest-first, stopping the moment two agree.

    Returns (cache_key, answers dict, stopped_early flag).
    """
    rid = str(rec["id"])
    key = f"{rid}|{cut['_side']}|{cut['n']}"
    with _lock:
        cached = cache.get(key)
    if cached:
        stale = [n for n, a in cached.items() if str(a.get("note", "")).startswith("error")]
        if not stale:
            return key, cached, True
    answers = dict(cached or {})
    for name, fn, _cost in CHAIN:
        if name in answers and name not in stale:
            continue
        try:
            answers[name] = fn(rec.get("artist") or "", cut["title"],
                               rec.get("title") or "", cut)
        except Exception as exc:
            answers[name] = {"bpm": None, "key": None, "note": f"error {str(exc)[:50]}"}
        cands = [(s, a["bpm"]) for s, a in answers.items() if a.get("bpm")]
        group, _others = agreeing_sources(cands)
        if len({s for s, _b in group}) >= 2:
            break                      # confirmed — no need to spend more

    with _lock:
        cache[key] = answers
    return key, answers, False


def decide(answers, neighbours):
    cands = [(s, a["bpm"]) for s, a in answers.items() if a.get("bpm")]
    keys = {}
    for s, a in answers.items():
        if a.get("key"):
            keys.setdefault(a["key"], []).append(s)

    base = {"sources": {s: a.get("note") for s, a in answers.items()},
            "key": (max(keys, key=lambda k: len(keys[k])) if keys else None),
            "key_sources": keys}

    if not cands:
        return dict(base, decision="unknown", bpm=None, reason="no source returned a tempo")

    group, others = agreeing_sources(cands)
    srcs = {s for s, _b in group}
    strong = srcs & STRONG
    value = pick_value(group, neighbours)

    if len(srcs) >= 2 and strong:
        decision, reason = "confirmed", f"{'+'.join(sorted(srcs))} agree"
    elif len(srcs) >= 2:
        decision, reason = "held", "only weak sources agree"
    elif strong:
        decision, reason = "single", f"{next(iter(strong))} alone ({len(srcs)} source)"
    else:
        decision, reason = "held", "only a weak source returned a tempo"

    # A disagreement only blocks when both sides have a strong source; a weak
    # source arguing with a strong one is just the weak one being wrong (tunebat
    # called an 87 BPM track 174 and a 91 BPM track 120).
    if others and len(others[0]) == len(group):
        other_srcs = {src for src, _bpm in others[0]}
        if other_srcs & STRONG:
            decision, reason = "conflict", "two families with strong support"
        else:
            decision, reason = "single", f"weak source disagrees ({'+'.join(sorted(other_srcs))})"

    return dict(base, decision=decision, bpm=value, reason=reason,
                family=[{"source": s, "bpm": b} for s, b in sorted(group)],
                others=[[{"source": s, "bpm": b} for s, b in g] for g in others],
                source_label="+".join(sorted(srcs)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    data = json.load(open(os.path.join(ROOT, "records.json")))
    cache = json.load(open(CACHE_PATH)) if os.path.exists(CACHE_PATH) else {}

    work = []
    for rec in data["records"]:
        if args.only and str(rec["id"]) != args.only:
            continue
        known = [c["bpm"] for cs in rec["sides"].values() for c in cs if c.get("bpm")]
        for side, cuts in rec["sides"].items():
            for c in cuts:
                c["_rid"] = rec["id"]
                c["_label"] = rec.get("label")
                c["_cat"] = rec.get("cat")
                if c.get("bpm") and not args.apply:
                    continue
                if c.get("bpm"):
                    continue
                c["_side"] = side
                work.append((rec, c, known))
    if args.limit:
        work = work[: args.limit]

    print(f"{len(work)} cuts without a tempo · {args.workers} workers", flush=True)
    results, spent = {}, 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(ask, c, r, cache): (r, c, k) for r, c, k in work}
        for fut in as_completed(futs):
            rec, cut, neighbours = futs[fut]
            try:
                key, answers, cached = fut.result()
            except Exception as exc:
                print(f"  ! {str(cut['title'])[:24]} failed: {exc}", flush=True)
                continue
            if not cached:
                spent += sum(1 for _n, _f, c in CHAIN if c and answers.get(_n, {}).get("bpm") is not None)
            v = decide(answers, neighbours)
            v.update(record=f"{rec.get('artist')} — {rec.get('title')}", id=str(rec["id"]),
                     side=cut["_side"], cut=cut["n"], title=cut["title"])
            results[key] = v
            mark = {"confirmed": "✓", "single": "·", "held": "~", "conflict": "!", "unknown": " "}[v["decision"]]
            print(f"  {mark} {str(cut['title'])[:26]:26s} {str(v['bpm'] or '-'):>6s} "
                  f"{v['decision']:9s} {v['reason'][:46]}", flush=True)

    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    json.dump(results, open(REPORT, "w"), indent=1, ensure_ascii=False)
    json.dump(cache, open(CACHE_PATH, "w"), indent=1, ensure_ascii=False)

    counts = {}
    for v in results.values():
        counts[v["decision"]] = counts.get(v["decision"], 0) + 1
    print("\n" + " · ".join(f"{k} {v}" for k, v in sorted(counts.items())))

    if not args.apply:
        print(f"dry run -> {REPORT} (re-run with --apply)")
        return

    written = 0
    for rec in data["records"]:
        for side, cuts in rec["sides"].items():
            for c in cuts:
                v = results.get(f"{rec['id']}|{side}|{c['n']}")
                if not v or c.get("bpm"):
                    continue
                if v["decision"] == "confirmed":
                    c["bpm"] = round(float(v["bpm"]), 1)
                    c["bpm_source"] = v["source_label"]
                    written += 1
                # Keys cannot be cross-checked further, so one source is not
                # enough to print one: require two that agree.
                k = v.get("key")
                if k and not c.get("key") and len(v.get("key_sources", {}).get(k, [])) >= 2:
                    c["key"] = k
                    c["key_source"] = "+".join(sorted(v["key_sources"][k]))
    json.dump(data, open(os.path.join(ROOT, "records.json"), "w"), indent=1, ensure_ascii=False)
    cuts = [c for r in data["records"] for cs in r["sides"].values() for c in cs]
    print(f"wrote {written} · bpm {sum(1 for c in cuts if c.get('bpm'))}/{len(cuts)} · "
          f"key {sum(1 for c in cuts if c.get('key'))}/{len(cuts)}")


if __name__ == "__main__":
    main()
