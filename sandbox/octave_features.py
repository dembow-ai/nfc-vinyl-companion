#!/usr/bin/env python3
"""Why do we land an octave off, and what actually predicts the right one?

Every detector in the bench agrees with the others on the wrong octave for a
handful of cuts (Koreless 137 read as 68.5, Pugilist 162 as 80.7, Introspekt 70
as 140). Agreement cannot fix that: they are all measuring the same pulse and
disagreeing only about which metrical level to call the beat. The literature
calls this the unsolved part of tempo estimation ("Music Tempo Estimation: Are
We Done Yet?", TISMIR 2024) — networks are good at periodicity and poor at
choosing the level a human would write down.

So instead of another model, measure candidate disambiguators directly against
Rekordbox, which is what the crate must agree with:

  accent_ratio   mean onset strength on even beats vs odd beats of the grid.
                 A half-time feel makes alternate beats weak; a straight track
                 does not.
  low_acf        autocorrelation of the low-band (kick) envelope, at the beat
                 period vs twice the period. The true pulse shows the stronger
                 peak.
  record_median  the record's other cuts. A 12" is usually internally
                 consistent, and that is free information.

Writes results/octave_features.json; prints which signal matches Rekordbox.
"""
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import beatthis_bpm as bt      # noqa: E402

SR = 22050
HOP = 256
WIN = 1024


def low_band_envelope(pcm, lo=30, hi=160):
    """Frame-wise energy in the kick band, then its positive first difference.
    Cheap, deterministic, numpy only."""
    n = 1 + max(0, (len(pcm) - WIN) // HOP)
    freqs = np.fft.rfftfreq(WIN, 1 / SR)
    band = (freqs >= lo) & (freqs <= hi)
    window = np.hanning(WIN).astype(np.float32)
    env = np.empty(n, dtype=np.float32)
    for i in range(n):
        frame = pcm[i * HOP:i * HOP + WIN]
        if len(frame) < WIN:
            frame = np.pad(frame, (0, WIN - len(frame)))
        mag = np.abs(np.fft.rfft(frame * window))
        env[i] = float((mag[band] ** 2).sum())
    env = np.log1p(env)
    flux = np.diff(env, prepend=env[0])
    flux[flux < 0] = 0
    return flux


def full_band_envelope(pcm):
    n = 1 + max(0, (len(pcm) - WIN) // HOP)
    window = np.hanning(WIN).astype(np.float32)
    env = np.empty(n, dtype=np.float32)
    for i in range(n):
        frame = pcm[i * HOP:i * HOP + WIN]
        if len(frame) < WIN:
            frame = np.pad(frame, (0, WIN - len(frame)))
        env[i] = float(np.abs(np.fft.rfft(frame * window)).sum())
    env = np.log1p(env)
    flux = np.diff(env, prepend=env[0])
    flux[flux < 0] = 0
    return flux


def acf(x, max_lag):
    x = x - x.mean()
    denom = float((x * x).sum()) or 1.0
    full = np.correlate(x, x, mode="full")[len(x) - 1:]
    return full[:max_lag] / denom


def features(pcm, bpm, beats):
    """Everything we can cheaply say about the metrical level."""
    dur = len(pcm) / SR
    low = low_band_envelope(pcm)
    full = full_band_envelope(pcm)
    fps = SR / HOP

    beat_idx = [int(round(t * fps)) for t in beats if 0 <= t < dur]
    even = [i for k, i in enumerate(beat_idx) if k % 2 == 0 and i < len(full)]
    odd = [i for k, i in enumerate(beat_idx) if k % 2 == 1 and i < len(full)]

    def rms(x, idx, width=3):
        vals = []
        for i in idx:
            lo, hi = max(0, i - width), min(len(x), i + width + 1)
            if hi > lo:
                vals.append(float(x[lo:hi].max()))
        return float(np.mean(vals)) if vals else 0.0

    a_even, a_odd = rms(full, even), rms(full, odd)
    accent_ratio = (min(a_even, a_odd) / max(a_even, a_odd)) if max(a_even, a_odd) else 1.0

    period = 60.0 / bpm
    lag1 = int(round(period * fps))
    lag2 = int(round(2 * period * fps))
    a = acf(low, max(lag2 + 8, 64))
    peak = lambda L: float(a[max(0, L - 2):min(len(a), L + 3)].max()) if L < len(a) else 0.0
    p1, p2 = peak(lag1), peak(lag2)
    low_acf = (p2 / p1) if p1 > 1e-6 else 0.0

    return {"accent_ratio": round(accent_ratio, 3), "low_acf_2v1": round(low_acf, 3),
            "a_even": round(a_even, 3), "a_odd": round(a_odd, 3)}


def main():
    bench = json.load(open(os.path.join(ROOT, "results", "bench_bpm.json")))
    cache_path = os.path.join(ROOT, "results", "bt_grids.json")
    cache = json.load(open(cache_path)) if os.path.exists(cache_path) else {}

    rows = []
    for cut in bench["cuts"]:
        path = cut["path"]
        if path not in cache:
            mel, model = bt.sessions()
            pcm = bt.decode(path, max_seconds=120)
            spect, T = bt.log_mel(pcm, mel)
            beat_logits, _down = bt.logits(spect, model)
            beats = [f / bt.FPS for f in bt._peaks(beat_logits)]
            cache[path] = {"bpm": bt.bpm_from_beats(np.array(beats))[0], "beats": beats}
            json.dump(cache, open(cache_path, "w"))
        g = cache[path]
        if not g.get("bpm") or not g.get("beats"):
            continue
        pcm = bt.decode(path, max_seconds=120)
        f = features(pcm, g["bpm"], g["beats"])
        truth = cut["truth"]
        ratio = truth / g["bpm"]
        rows.append({"record": cut["record"], "title": cut["title"], "cut": cut["cut"],
                     "truth": truth, "grid_bpm": g["bpm"],
                     "level": "same" if abs(ratio - 1) < 0.03 else
                              ("half" if abs(ratio - 0.5) < 0.03 else
                               ("double" if abs(ratio - 2) < 0.06 else "other")),
                     **f})
        print(f"  {cut['record'][:24]:24s} {str(cut['title'])[:16]:16s} truth {truth:>6} "
              f"grid {g['bpm']:>7} {rows[-1]['level']:6s} "
              f"accent {f['accent_ratio']:.2f} acf {f['low_acf_2v1']:.2f}", flush=True)

    out = os.path.join(ROOT, "results", "octave_features.json")
    json.dump(rows, open(out, "w"), indent=1, ensure_ascii=False)

    same = [r for r in rows if r["level"] == "same"]
    off = [r for r in rows if r["level"] != "same"]
    print(f"\n{len(rows)} cuts: {len(same)} on the right level, {len(off)} an octave out")
    for key in ("accent_ratio", "low_acf_2v1"):
        s = [r[key] for r in same]
        o = [r[key] for r in off]
        print(f"  {key:14s} right-level median {np.median(s):.3f}   "
              f"wrong-level median {np.median(o):.3f}" if o else f"  {key}: {np.median(s):.3f}")
    print(f"\n-> {out}")


if __name__ == "__main__":
    main()
