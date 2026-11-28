#!/usr/bin/env python3
"""Essentia BPM + key over the vinyl rips, resumable.

Reads /tmp/rip_hits.json (record id -> [audio paths]), appends one JSON line per
file to analysis.jsonl so a crash never loses work.

    .venv/bin/python analyze.py
"""
import json, os, sys

import essentia.standard as es

ROOT = os.path.dirname(os.path.abspath(__file__))
HITS = "/tmp/rip_hits.json"
OUT = os.path.join(ROOT, "analysis.jsonl")
SEG = 180.0  # seconds of audio; enough for tempo/key, 3x faster than full sides

MAJ = dict(zip("C C# D D# E F F# G G# A A# B".split(),
               ["8B", "3B", "10B", "5B", "12B", "7B", "2B", "9B", "4B", "11B", "6B", "1B"]))
MIN = dict(zip("C C# D D# E F F# G G# A A# B".split(),
               ["5A", "12A", "7A", "2A", "9A", "4A", "11A", "6A", "1A", "8A", "3A", "10A"]))

# Essentia hands back flats as often as sharps; both maps are sharp-keyed
ENHARMONIC = {"Ab": "G#", "Bb": "A#", "Cb": "B", "Db": "C#", "Eb": "D#", "Fb": "E", "Gb": "F#"}


def openkey(camelot):
    """Camelot 8B -> Open Key 8d, 8A -> 8m."""
    return camelot[:-1] + ("d" if camelot.endswith("B") else "m")


def load(path):
    # AudioLoader returns (audio, sr, channels, md5, bitrate, codec) in this build
    audio, sr = es.AudioLoader(filename=path)()[:2]
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 44100:
        audio = es.Resample(inputSampleRate=sr, outputSampleRate=44100)(audio)
    return audio[: int(SEG * 44100)]


def main():
    hits = json.load(open(HITS))
    jobs = [(rid, p) for rid, ps in hits.items() for p in ps]

    done = set()
    if os.path.exists(OUT):
        for line in open(OUT):
            try:
                d = json.loads(line)
                if d.get("ok"):
                    done.add(d["path"])
            except Exception:
                pass

    todo = [(rid, p) for rid, p in jobs if p not in done]
    print(f"{len(jobs)} files, {len(done)} already done, {len(todo)} to go", flush=True)

    with open(OUT, "a") as out:
        for i, (rid, path) in enumerate(todo, 1):
            rec = {"record": rid, "path": path, "file": os.path.basename(path)}
            try:
                audio = load(path)
                bpm, beats, conf, _, _ = es.RhythmExtractor2013(method="multifeature")(audio)
                key, scale, strength = es.KeyExtractor()(audio)
                camelot = (MAJ if scale == "major" else MIN)[ENHARMONIC.get(key, key)]
                rec.update(ok=True, bpm=round(float(bpm), 1), bpm_conf=round(float(conf), 3),
                           key=key, scale=scale, key_strength=round(float(strength), 3),
                           camelot=camelot, openkey=openkey(camelot),
                           musical=f"{key} {scale}")
            except Exception as e:
                rec.update(ok=False, error=f"{type(e).__name__}: {e}")
            out.write(json.dumps(rec) + "\n")
            out.flush()
            print(f"[{i}/{len(todo)}] {rec.get('bpm','-')} {rec.get('openkey','-')} "
                  f"conf={rec.get('bpm_conf','-')}  {rec['file'][:60]}", flush=True)


if __name__ == "__main__":
    main()
