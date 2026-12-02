#!/usr/bin/env python3
"""Key detection with S-KEY (Deezer, MIT) from the ONNX graph Bonk already ships.

Independent of Essentia on purpose: Essentia's KeyExtractor profiles share a
chroma front end and a correlation rule, so they agree with each other and are
wrong together. S-KEY is a neural model with the VQT + ChromaNet inside the
graph, trained on a different corpus — which makes agreement between the two a
real second opinion rather than an echo.

    input   audio  float32 [1, samples]  mono 22050 Hz, peak-normalised
    output  probs  float32 [24]          twelve major keys, then twelve minor
"""
import os

import numpy as np

SAMPLE_RATE = 22050
MODEL_DIRS = [
    os.environ.get("SKEY_MODEL_DIR", ""),
    os.path.expanduser("~/Documents/GitHub/bonk-beta/models"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "models"),
]

# Upstream skey/key_map order.
KEY_MAP = [
    ("A", "major"), ("Bb", "major"), ("B", "major"), ("C", "major"), ("C#", "major"), ("D", "major"),
    ("D#", "major"), ("E", "major"), ("F", "major"), ("F#", "major"), ("G", "major"), ("G#", "major"),
    ("B", "minor"), ("C", "minor"), ("C#", "minor"), ("D", "minor"), ("D#", "minor"), ("E", "minor"),
    ("F", "minor"), ("F#", "minor"), ("G", "minor"), ("G#", "minor"), ("A", "minor"), ("Bb", "minor"),
]

CAMELOT = {
    "major": {"B": "1B", "F#": "2B", "C#": "3B", "G#": "4B", "D#": "5B", "Bb": "6B",
              "F": "7B", "C": "8B", "G": "9B", "D": "10B", "A": "11B", "E": "12B"},
    "minor": {"G#": "1A", "D#": "2A", "Bb": "3A", "F": "4A", "C": "5A", "G": "6A",
              "D": "7A", "A": "8A", "E": "9A", "B": "10A", "F#": "11A", "C#": "12A"},
}
ENHARMONIC = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}

_session = None


def _model_path():
    for d in MODEL_DIRS:
        if d:
            p = os.path.join(d, "skey.onnx")
            if os.path.exists(p):
                return p
            p = os.path.join(d, "skey", "skey.onnx")
            if os.path.exists(p):
                return p
    raise FileNotFoundError("skey.onnx not found")


def session():
    global _session
    if _session is None:
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.enable_mem_pattern = False
        _session = ort.InferenceSession(_model_path(), sess_options=opts,
                                        providers=["CPUExecutionProvider"])
    return _session


def analyze_pcm(pcm):
    import beatthis_bpm
    if len(pcm) < SAMPLE_RATE:
        return None
    peak = float(np.abs(pcm).max()) or 1.0
    x = (pcm / peak).astype(np.float32).reshape(1, -1)
    probs = session().run(None, {"audio": x})[0].reshape(-1)
    order = np.argsort(probs)[::-1]
    idx = int(order[0])
    tonic, mode = KEY_MAP[idx]
    runner = KEY_MAP[int(order[1])][0] + ("m" if KEY_MAP[int(order[1])][1] == "minor" else "")
    return {
        "tonic": tonic, "mode": mode,
        "key": tonic + ("m" if mode == "minor" else ""),
        "camelot": CAMELOT[mode][ENHARMONIC.get(tonic, tonic)],
        "confidence": round(float(probs[idx]), 3),
        "runner_up": runner,
        "margin": round(float(probs[idx] - probs[order[1]]), 3),
    }


def analyze(path, max_seconds=None):
    import beatthis_bpm
    pcm = beatthis_bpm.decode(path, max_seconds=max_seconds)
    return analyze_pcm(pcm)


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        r = analyze(p)
        print(f"{os.path.basename(p)[:44]:46s} {r['key']:4s} {r['camelot']:3s} "
              f"conf {r['confidence']} margin {r['margin']} (next {r['runner_up']})")
