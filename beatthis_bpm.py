#!/usr/bin/env python3
"""BPM from a beat grid, using Beat This! (CPJKU 2024) exported to ONNX.

Why this and not an onset autocorrelation: autocorrelation answers "what
periodicity dominates the onset envelope", which is why it lands on 86 for a 138
BPM track and on 69 for drum & bass that plays at 138. Beat This! predicts a
beat *grid* — a time for every beat — and the tempo falls out of the intervals
between beats, so a half-tempo answer is not one of the things it can easily
produce: it would have to place beats twice as far apart and still call them
beats.

Reference implementation ported 1:1 from src/main/helpers/beatThisBpm.js in
bonk-beta (itself a port of CPJKU/beat_this inference.py + postprocessor.py):

    beatthis_mel.onnx    audio [1, samples] @22.05 kHz -> spect [frames, 128] @50 fps
    beatthis_final0.onnx spect [1, frames, 128]        -> beat / downbeat logits

Models live in bonk-beta/models/. Code and weights are MIT (CPJKU/beat_this).
"""
import json
import os
import subprocess

import numpy as np

SAMPLE_RATE = 22050
FPS = 50
N_MELS = 128
CHUNK = 1500
BORDER = 6
HOP = SAMPLE_RATE / FPS

MODEL_DIRS = [
    os.environ.get("BEATTHIS_MODEL_DIR", ""),
    os.path.expanduser("~/Documents/GitHub/bonk-beta/models"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "models"),
]

_sessions = {}


def _model_path(name):
    for d in MODEL_DIRS:
        if d and os.path.exists(os.path.join(d, name)):
            return os.path.join(d, name)
    raise FileNotFoundError(f"{name} not found in {MODEL_DIRS}")


def sessions():
    """Load once; ORT sessions are the expensive part."""
    if not _sessions:
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2          # analysis, not a benchmark
        opts.enable_mem_pattern = False        # keeps RSS near 1.1 GB not 1.8
        for key, fname in (("mel", "beatthis_mel.onnx"), ("model", "beatthis_final0.onnx")):
            _sessions[key] = ort.InferenceSession(
                _model_path(fname), sess_options=opts,
                providers=["CPUExecutionProvider"])
    return _sessions["mel"], _sessions["model"]


def decode(path, max_seconds=None):
    """ffmpeg -> mono float32 @ 22050. Handles aiff/flac/wav/mp3/m4a alike."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error"]
    if max_seconds:
        cmd += ["-t", str(max_seconds)]
    cmd += ["-i", path, "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def log_mel(pcm, mel):
    """Run the mel graph over windows so a 10-minute side does not hold the
    whole STFT in memory (single run peaked ~2.5 GB on a full side)."""
    N = len(pcm)
    chunk_frames = 3000          # 60 s
    guard = 4
    if N <= (chunk_frames + 2 * guard) * HOP:
        out = mel.run(None, {"audio": pcm.reshape(1, N).astype(np.float32)})[0]
        return out, out.shape[0]

    parts, total = [], 0
    f0 = 0
    while True:
        start = max(0, int((f0 - guard) * HOP))
        end = int((f0 + chunk_frames + guard) * HOP)
        last = end >= N
        if last:
            end = N
        spect = mel.run(None, {"audio": pcm[start:end].reshape(1, -1).astype(np.float32)})[0]
        t = spect.shape[0]
        off = f0 - start / HOP
        count = int(t - off) if last else chunk_frames
        parts.append(spect[int(off):int(off) + count])
        total += count
        if last:
            break
        f0 += chunk_frames
    return np.concatenate(parts, axis=0), total


def _split_starts(T):
    starts = []
    s = -BORDER
    while s < T - BORDER:
        starts.append(s)
        s += CHUNK - 2 * BORDER
    if T > CHUNK - 2 * BORDER:
        starts[-1] = T - (CHUNK - BORDER)
    return starts


def logits(spect, model):
    T = spect.shape[0]
    beat = np.full(T, -1000.0, dtype=np.float32)
    down = np.full(T, -1000.0, dtype=np.float32)
    preds = []
    for start in _split_starts(T):
        src_from, src_to = max(start, 0), min(start + CHUNK, T)
        left = max(0, -start)
        right = max(0, min(BORDER, start + CHUNK - T))
        length = left + (src_to - src_from) + right
        data = np.zeros((length, N_MELS), dtype=np.float32)
        data[left:left + (src_to - src_from)] = spect[src_from:src_to]
        out = model.run(None, {"spect": data.reshape(1, length, N_MELS)})
        preds.append((start, out[0].reshape(-1), out[1].reshape(-1), length))
    for start, b, d, length in reversed(preds):      # keep_first: earlier wins
        for i in range(BORDER, length - BORDER):
            t = start + i
            if 0 <= t < T:
                beat[t] = b[i]
                down[t] = d[i]
    return beat, down


def _peaks(logits_array):
    out = []
    T = len(logits_array)
    for t in range(T):
        v = logits_array[t]
        if v <= 0:
            continue
        lo, hi = max(0, t - 3), min(T, t + 4)
        if v >= logits_array[lo:hi].max():
            out.append(t)
    dedup, p, c = [], None, 1
    for x in out:
        if p is None:
            p = x
            continue
        if x - p <= 1:
            c += 1
            p += (x - p) / c
        else:
            dedup.append(p)
            p, c = x, 1
    if p is not None:
        dedup.append(p)
    return dedup


def bpm_from_beats(beats):
    """Median inter-beat interval, refined over the intervals that agree with it —
    breaks and fills would otherwise drag a mean around."""
    if len(beats) < 8:
        return None, 0.0, {}
    ibis = np.diff(beats)
    med = float(np.median(ibis))
    good = ibis[np.abs(ibis - med) / med < 0.1]
    if not len(good):
        return None, 0.0, {}
    mean = float(good.mean())
    bpm = 60.0 / mean
    conf = float(len(good)) / len(ibis)

    # A grid can double or halve if the model locks onto subdivisions; catch it
    # from the interval spread rather than trusting the number alone.
    regular = float(np.std(good) / mean)
    return round(bpm, 2), round(conf, 3), {
        "beats": len(beats), "median_ibi": round(med, 4),
        "interval_cv": round(regular, 4), "ibis_used": int(len(good)),
    }


# --- octave resolution -----------------------------------------------------------------
# Tested on 37 vinyl rips with known Rekordbox tempos: the beat grid itself is right
# 84% of the time and nearly all remaining errors are one metrical level out. A
# half-time track puts kicks every other grid beat, which shows up as a much stronger
# autocorrelation at twice the grid period in the kick band. Threshold 4.0 fixed two
# cases and broke none; leave-one-out over the same 37 gives 86.5% vs 83.8% raw.
OCTAVE_LO, OCTAVE_HI, OCTAVE_ACF = 140.0, 200.0, 4.0


def kick_acf_ratio(pcm, bpm, lo=30, hi=160, hop=256, win=1024):
    """ACF of the kick-band onset envelope at 2 periods vs 1 period of the grid."""
    sr = SAMPLE_RATE
    freqs = np.fft.rfftfreq(win, 1 / sr)
    band = (freqs >= lo) & (freqs <= hi)
    n = 1 + max(0, (len(pcm) - win) // hop)
    if n < 8:
        return 0.0
    window = np.hanning(win).astype(np.float32)
    env = np.empty(n, dtype=np.float32)
    for i in range(n):
        frame = pcm[i * hop:i * hop + win]
        if len(frame) < win:
            frame = np.pad(frame, (0, win - len(frame)))
        mag = np.abs(np.fft.rfft(frame * window))
        env[i] = float((mag[band] ** 2).sum())
    env = np.log1p(env)
    flux = np.diff(env, prepend=env[0])
    flux[flux < 0] = 0
    x = flux - flux.mean()
    denom = float((x * x).sum()) or 1.0
    max_lag = int(round(4 * 60.0 / max(bpm, 1) * (sr / hop)))
    if max_lag + 4 >= len(x):
        return 0.0
    ac = np.correlate(x, x, mode="full")[len(x) - 1:][:max_lag + 4] / denom
    fps = sr / hop
    lag1 = int(round(60.0 / bpm * fps))
    lag2 = int(round(2 * 60.0 / bpm * fps))

    def peak(lag):
        return float(ac[max(0, lag - 2):lag + 3].max()) if lag < len(ac) else 0.0

    p1 = peak(lag1)
    return (peak(lag2) / p1) if p1 > 1e-6 else 0.0


def resolve_octave(bpm, pcm):
    """Halve a fast reading when the kick pattern says the real beat is half as often.

    NOT applied by default. Measured across analysis windows it is unstable — the
    same track gives an ACF ratio of 4.55 at 120 s, -0.01 at 180 s and 0.81 over
    the full side — so any threshold tuned on one window is fitting a boundary
    artifact, not the meter. Kept for experimentation only; the reliable signal
    for octave doubt is a second engine disagreeing by exactly a factor of two.
    """
    if not bpm or not (OCTAVE_LO <= bpm <= OCTAVE_HI):
        return bpm, {"applied": False, "acf": None}
    ratio = kick_acf_ratio(pcm, bpm)
    if ratio >= OCTAVE_ACF:
        return round(bpm / 2, 2), {"applied": True, "acf": round(ratio, 2),
                                   "why": f"kick ACF at 2x period {ratio:.2f}x the grid"}
    return bpm, {"applied": False, "acf": round(ratio, 2)}


def analyze(path, max_seconds=None):
    mel, model = sessions()
    pcm = decode(path, max_seconds)
    spect, T = log_mel(pcm, mel)
    beat_logits, down_logits = logits(spect, model)
    beats = [f / FPS for f in _peaks(beat_logits)]
    bpm, conf, info = bpm_from_beats(np.array(beats))
    octave = {"applied": False, "why": "octave resolver disabled: unstable across windows"}
    if os.environ.get("BEATTHIS_OCTAVE") == "1":
        bpm, octave = resolve_octave(bpm, pcm)
    return {"bpm": bpm, "bpm_raw": bpm, "confidence": conf,
            "octave": octave, "duration": round(len(pcm) / SAMPLE_RATE, 1),
            "beats": len(beats), "info": info, "source": "beatthis"}


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        r = analyze(p)
        print(f"{os.path.basename(p)[:44]:46s} {r['bpm']} bpm  conf {r['confidence']}  "
              f"{r['beats']} beats / {r['duration']}s")
