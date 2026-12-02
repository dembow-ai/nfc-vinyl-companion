#!/usr/bin/env python3
"""Score BPM estimators on real files whose tempo we already know.

Ground truth is Rekordbox, restricted to records where the audio is on this Mac —
that is the only place an estimator can be checked against a number a DJ already
trusts. Cuts are matched to files by title tokens, so a mislabelled folder shows
up as a miss rather than as a silent wrong answer.

    python3 sandbox/bench_bpm.py                 # every resolvable cut
    python3 sandbox/bench_bpm.py --max-seconds 120
    python3 sandbox/bench_bpm.py --detectors beatthis,multifeature
"""
import argparse
import json
import os
import re
import statistics
import sys
import time
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

LIB = os.path.expanduser("~/Music/Music Library - Organized")
AUDIO = (".aiff", ".aif", ".flac", ".wav", ".mp3", ".m4a")


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"^\s*\d{1,2}[\s._-]+", " ", s)        # leading track number
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def toks(s):
    return [t for t in norm(s).split() if len(t) > 1]


def score(a, b):
    ta = toks(a)
    return sum(1 for t in ta if t in set(toks(b))) / len(ta) if ta else 0.0


def corpus():
    data = json.load(open(os.path.join(ROOT, "records.json")))
    out = []
    for rec in data["records"]:
        cuts = [c for cs in rec["sides"].values() for c in cs]
        if not any(c.get("bpm_source") == "rekordbox" and c.get("bpm") for c in cuts):
            continue
        artist_dir = os.path.join(LIB, (rec.get("artist") or "").split("&")[0].strip())
        if not os.path.isdir(artist_dir):
            continue
        subs = [s for s in os.listdir(artist_dir) if os.path.isdir(os.path.join(artist_dir, s))]
        if not subs:
            continue
        best = max(subs, key=lambda s: score(rec["title"], s))
        if score(rec["title"], best) < 0.4:
            continue
        adir = os.path.join(artist_dir, best)
        files = [f for f in os.listdir(adir) if f.lower().endswith(AUDIO)]
        for c in cuts:
            if c.get("bpm_source") != "rekordbox" or not c.get("bpm"):
                continue
            if not files:
                continue
            f = max(files, key=lambda x: score(c["title"], x))
            if score(c["title"], f) < 0.5:
                continue
            out.append({"path": os.path.join(adir, f), "record": f"{rec['artist']} — {rec['title']}",
                        "cut": c["n"], "title": c["title"], "truth": float(c["bpm"])})
    return out


# ------------------------------------------------------------------ detectors
def d_essentia_multifeature(path, max_seconds):
    import essentia.standard as es
    # MonoLoader, not AudioLoader: the loader returns a [samples, channels]
    # matrix for stereo files and the rhythm algorithms reject it outright.
    audio = es.MonoLoader(filename=path, sampleRate=44100)()
    if max_seconds:
        audio = audio[: int(max_seconds * 44100)]
    bpm, beats, conf, _b, _i = es.RhythmExtractor2013(method="multifeature")(audio)
    return {"bpm": round(float(bpm), 2), "confidence": round(float(conf), 2)}


def d_essentia_degara(path, max_seconds):
    import essentia.standard as es
    # MonoLoader, not AudioLoader: the loader returns a [samples, channels]
    # matrix for stereo files and the rhythm algorithms reject it outright.
    audio = es.MonoLoader(filename=path, sampleRate=44100)()
    if max_seconds:
        audio = audio[: int(max_seconds * 44100)]
    bpm, beats, conf, _b, _i = es.RhythmExtractor2013(method="degara")(audio)
    return {"bpm": round(float(bpm), 2), "confidence": round(float(conf), 2)}


def d_essentia_beatmultifeature(path, max_seconds):
    """Beat times -> BPM. Same derivation the beat-grid model uses, so the
    comparison is about the beat tracker, not about post-processing."""
    import essentia.standard as es
    # MonoLoader, not AudioLoader: the loader returns a [samples, channels]
    # matrix for stereo files and the rhythm algorithms reject it outright.
    audio = es.MonoLoader(filename=path, sampleRate=44100)()
    if max_seconds:
        audio = audio[: int(max_seconds * 44100)]
    # returns exactly (beats, confidence) in this build; unpacking four values
    # raised, and the exception was being scored as a miss instead of a failure
    beats, conf = es.BeatTrackerMultiFeature()(audio)
    import numpy as np
    if len(beats) < 8:
        return {"bpm": None, "confidence": round(float(conf), 2)}
    ibis = np.diff(beats)
    med = float(np.median(ibis))
    good = ibis[np.abs(ibis - med) / med < 0.1]
    return {"bpm": round(60.0 / float(good.mean()), 2) if len(good) else None,
            "confidence": round(float(conf), 2)}


def d_beatthis(path, max_seconds):
    import beatthis_bpm
    r = beatthis_bpm.analyze(path, max_seconds=max_seconds)
    return {"bpm": r["bpm"], "confidence": r["confidence"]}


# Short labels for the per-cut line. Truncating the name to four characters
# printed "beat:" for both beatthis and beatmultifeature, so the two columns
# looked identical while holding different numbers.
SHORT = {"beatthis": "bthi", "multifeature": "mul", "degara": "deg",
         "beatmultifeature": "btmf"}

DETECTORS = {
    "beatthis": d_beatthis,
    "multifeature": d_essentia_multifeature,
    "degara": d_essentia_degara,
    "beatmultifeature": d_essentia_beatmultifeature,
}


def classify(hit, truth):
    if not hit:
        return "miss"
    d = abs(hit - truth)
    if d <= 0.5:
        return "same"
    if d <= 1.0:
        return "near"
    for f in (2.0, 0.5, 3.0, 1.0 / 3):
        if abs(hit - truth * f) <= 1.0:
            return "octave"
    return "wrong"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-seconds", type=float, default=180)
    ap.add_argument("--detectors", default=",".join(DETECTORS))
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()

    names = [n for n in args.detectors.split(",") if n in DETECTORS]
    rows = corpus()
    if args.limit:
        rows = rows[: args.limit]
    print(f"{len(rows)} cuts with audio and a known Rekordbox BPM "
          f"(window {args.max_seconds:.0f}s)\n")

    for r in rows:
        line = f"  {r['record'][:26]:26s} {r['cut']:3s} {str(r['title'])[:20]:20s} {r['truth']:>6}"
        for name in names:
            t0 = time.time()
            try:
                out = DETECTORS[name](r["path"], args.max_seconds)
            except Exception as exc:
                out = {"bpm": None, "confidence": None, "error": str(exc)[:60]}
            out["ms"] = int((time.time() - t0) * 1000)
            out["verdict"] = classify(out.get("bpm"), r["truth"])
            r.setdefault("results", {})[name] = out
            label = SHORT.get(name, name[:4])
            line += f"  {label}:{str(out.get('bpm') or '-'):>7s}{out['verdict'][:4]:>5s}"
        print(line, flush=True)

    print("\n" + "=" * 84)
    print(f"{'detector':18s} {'hit':>4s} {'same':>5s} {'near':>5s} {'oct':>4s} "
          f"{'wrong':>6s} {'miss':>5s} {'exact%':>7s} {'±1%':>6s} {'med ms':>7s}")
    summary = {}
    for name in names:
        verdicts = [r["results"][name]["verdict"] for r in rows]
        lat = [r["results"][name]["ms"] for r in rows]
        errs = [abs(r["results"][name]["bpm"] - r["truth"]) for r in rows
                if r["results"][name].get("bpm")]
        same = verdicts.count("same")
        ok = same + verdicts.count("near")
        summary[name] = {"same": same, "near": verdicts.count("near"),
                         "octave": verdicts.count("octave"), "wrong": verdicts.count("wrong"),
                         "miss": verdicts.count("miss"),
                         "exact_pct": round(100 * same / len(rows), 1),
                         "within1_pct": round(100 * ok / len(rows), 1),
                         "median_abs_err": round(statistics.median(errs), 2) if errs else None,
                         "median_ms": int(statistics.median(lat))}
        s = summary[name]
        print(f"{name:18s} {len(rows) - s['miss']:>4d} {s['same']:>5d} {s['near']:>5d} "
              f"{s['octave']:>4d} {s['wrong']:>6d} {s['miss']:>5d} {s['exact_pct']:>6.1f}% "
              f"{s['within1_pct']:>5.1f}% {s['median_ms']:>7d}")

    out = os.path.join(ROOT, "results", "bench_bpm.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump({"cuts": rows, "summary": summary}, open(out, "w"), indent=1, ensure_ascii=False)
    print(f"\n-> {out}")


if __name__ == "__main__":
    main()
