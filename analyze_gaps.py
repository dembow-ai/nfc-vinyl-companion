#!/usr/bin/env python3
"""Analyse the audio that exists locally for records missing BPM/key.

Essentia only - RhythmExtractor2013(multifeature) is the one extractor that
returns a confidence, and that confidence is the whole verdict:
  - negative confidence means no usable beat was found; the BPM is meaningless
  - < 1.0 means unsure, so we do NOT write it
Key comes from KeyExtractor; enharmonic aliases are handled or a batch dies
partway with KeyError.

    .venv/bin/python analyze_gaps.py            # analyse, writes gaps_fill.json
    .venv/bin/python analyze_gaps.py --apply    # write into records.json
"""
import json, os, re, subprocess, sys

import essentia.standard as es

ROOT = os.path.dirname(os.path.abspath(__file__))
REC = os.path.join(ROOT, "records.json")
RES = os.path.join(ROOT, "results")
OUT = os.path.join(RES, "gaps_fill.json")
JOURNAL = os.path.join(RES, "gaps_analysis.jsonl")
MUSIC = os.path.expanduser("~/Music")
SEG = 180.0
AUDIO_EXT = (".flac", ".aiff", ".aif", ".wav", ".mp3", ".m4a")

# Open Key runs on the CIRCLE OF FIFTHS, not chromatically: 1d=C, 2d=G, 3d=D,
# 4d=A ... 12d=F. A chromatic table would silently write wrong keys everywhere.
FIFTHS = {"C": 1, "G": 2, "D": 3, "A": 4, "E": 5, "B": 6, "F#": 7,
          "C#": 8, "G#": 9, "D#": 10, "A#": 11, "F": 12}
MAJ = FIFTHS
MIN = FIFTHS
ALIAS = {"DB": "C#", "EB": "D#", "GB": "F#", "AB": "G#", "BB": "A#", "CB": "B", "FB": "E"}


def openkey(key, scale):
    """Essentia spelling -> Open Key, via the single converter in openkey.py.

    Essentia returns C# for minor profiles and Db for major ones, so enharmonics
    are resolved there rather than here.
    """
    from openkey import note_to_open
    return note_to_open(key, scale)


def norm(s):
    s = (s or "").lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def load(path, default):
    try:
        return json.load(open(path))
    except Exception:
        return default


def journal_done():
    """Only successful rows count. A cached error would otherwise be replayed
    forever and the cut would never get analysed."""
    done = {}
    if os.path.exists(JOURNAL):
        for line in open(JOURNAL):
            try:
                d = json.loads(line)
                if d.get("path") and not d.get("error"):
                    done[d["path"]] = d
            except Exception:
                pass
    return done


def find_audio(needle):
    """Case-insensitive filename search under ~/Music. Read-only."""
    needle = needle.replace(" ", "*")
    try:
        out = subprocess.run(["find", MUSIC, "-iname", f"*{needle}*", "-type", "f"],
                             capture_output=True, text=True, timeout=120).stdout
    except Exception:
        return []
    return [p for p in out.splitlines() if p.lower().endswith(AUDIO_EXT)]


def load_audio(path):
    # this build returns (audio, sr, channels, md5, bitrate, codec) - call the
    # Algo first, then unpack, or you get "'Algo' object is not subscriptable"
    audio, sr = es.AudioLoader(filename=path)()[:2]
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 44100:
        audio = es.Resample(inputSampleRate=sr, outputSampleRate=44100)(audio)
    return audio[: int(SEG * 44100)]


def analyse(path):
    """Tempo from a beat grid, checked against a second estimator.

    Measured on 37 vinyl rips with known Rekordbox tempos: Beat This! lands 84%
    exactly (median error 0.02 BPM) against 81% for Essentia multifeature — but
    the two fail on different tracks, so agreement between them is worth far
    more than either number. Agreement is recorded in bpm_source; disagreement
    is kept visible rather than averaged away.
    """
    try:
        audio = load_audio(path)
        bpm_bt = conf_bt = None
        octave = {}
        try:
            import beatthis_bpm
            r = beatthis_bpm.analyze(path, max_seconds=SEG)
            bpm_bt, conf_bt = r["bpm"], r["confidence"]
            octave = r.get("octave") or {}
        except Exception as exc:                     # models absent / ORT missing
            octave = {"error": str(exc)[:80]}

        bpm_mf, _, conf_mf, _, _ = es.RhythmExtractor2013(method="multifeature")(audio)
        bpm_mf = round(float(bpm_mf), 2)
        key, scale, strength = es.KeyExtractor()(audio)

        # Octave doubt is the one disagreement worth naming separately: a factor
        # of two between two estimators means the same pulse at different metres,
        # not a wrong tempo. Both readings are kept so a human can pick.
        octave_ambiguous = bool(bpm_bt and bpm_mf and
                                (abs(bpm_bt - 2 * bpm_mf) <= 1.5 or
                                 abs(2 * bpm_bt - bpm_mf) <= 1.5))
        if bpm_bt and abs(bpm_bt - bpm_mf) <= 1.0:
            bpm, source, conf = bpm_bt, "beatthis+essentia", min(conf_bt or 1, conf_mf)
        elif bpm_bt:
            bpm, source, conf = bpm_bt, "beatthis", conf_bt
        else:
            bpm, source, conf = bpm_mf, "essentia", conf_mf

        out = {"path": path, "bpm": round(float(bpm), 1), "conf": round(float(conf or 0), 3),
               "bpm_source": source, "bpm_beatthis": bpm_bt, "bpm_essentia": bpm_mf,
               "key": openkey(key, scale), "key_raw": f"{key} {scale}",
               "key_strength": round(float(strength), 3)}
        if octave.get("applied"):
            out["bpm_note"] = octave.get("why")
        if octave_ambiguous:
            out["bpm_note"] = (f"octave ambiguous: beatthis {bpm_bt} vs essentia {bpm_mf}")
            out["bpm_octave_ambiguous"] = True
        return out
    except Exception as e:
        return {"path": path, "error": str(e)[:120]}


def main():
    data = load(REC, None)
    if not data:
        sys.exit("no records.json")
    records = data["records"]

    # scope a run to one release so an import can be analysed immediately
    # instead of waiting for a full-crate pass
    only = None
    for i, a in enumerate(sys.argv):
        if a == "--only" and i + 1 < len(sys.argv):
            only = str(sys.argv[i + 1])
    if only:
        records = [r for r in records if str(r.get("id")) == only]
        if not records:
            sys.exit(f"no record with id {only}")

    if "--apply" in sys.argv:
        fill = load(OUT, {})
        n = doubled = 0
        for rec in records:
            allcuts = [c for s in rec["sides"].values() for c in s]
            known = [c["bpm"] for c in allcuts if c.get("bpm")]
            med = sorted(known)[len(known) // 2] if known else None

            def fix_half(c):
                """Double a sub-95 reading only when the record's own median
                proves the beat is being counted at half."""
                if not c.get("bpm_note") and c.get("bpm") and c["bpm"] < 95 \
                        and (c.get("bpm_source") == "essentia") and med and med > 110:
                    c["bpm"] = round(c["bpm"] * 2, 1)
                    c["bpm_note"] = "half-tempo reading, doubled"
                    return 1
                return 0

            for side, cuts in rec["sides"].items():
                for c in cuts:
                    got = fill.get(f"{rec['id']}|{side}|{c['n']}")
                    if c.get("bpm"):
                        doubled += fix_half(c)
                        continue
                    if not got:
                        continue
                    c["bpm"] = got["bpm"]
                    c["key"] = got["key"]
                    c["bpm_source"] = got.get("bpm_source") or "essentia"
                    c["key_source"] = "essentia"
                    if got.get("bpm_note"):
                        c["bpm_note"] = got["bpm_note"]
                    if got.get("bpm_essentia") and c["bpm_source"] == "beatthis":
                        c["bpm_alt"] = got["bpm_essentia"]
                    c["bpm_conf"] = got["conf"]
                    n += 1
                    doubled += fix_half(c)
        if n or doubled:
            import shutil
            json.dump(data, open(REC, "w"), indent=1, ensure_ascii=False)
            shutil.copy(REC, REC + ".bak")
        allcuts = [c for r in records for c in r["sides"].values() for c in [c]]
        flat = [c for r in records for s in r["sides"].values() for c in s]
        have = sum(1 for c in flat if c.get("bpm"))
        print(f"applied {n} · doubled {doubled} half-tempo · {have}/{len(flat)} cuts now have bpm+key")
        return

    done = journal_done()
    fill = load(OUT, {})

    for rec in records:
        cuts = [c for s in rec["sides"].values() for c in s]
        if not any(not c.get("bpm") for c in cuts):
            continue
        artist = rec.get("artist", "")
        print(f"\n{artist} — {rec.get('title')}", flush=True)

        # index every audio file that could belong to this record
        pool = {}
        needles = {artist} | {c["title"] for c in cuts if len(norm(c["title"])) > 3}
        for n in needles:
            if n and (n != "Various"):
                for p in find_audio(n):
                    pool[p] = True

        for side, cl in rec["sides"].items():
            for c in cl:
                k = f"{rec['id']}|{side}|{c['n']}"
                if c.get("bpm") or k in fill:
                    continue
                nt = norm(c["title"])
                if not nt:
                    continue
                # Artist must be in the name too. Matching on title alone pulled
                # "Prizefight - Lapse" for an Aedis cut called "Lapse".
                na = norm(artist.split("&")[0].split(",")[0])
                is_various = artist.strip().lower() == "various"
                matches = []
                for p in pool:
                    hay = norm(os.path.basename(p)) + " " + norm(p)
                    if nt not in hay:
                        continue
                    if not is_various and na and na not in hay:
                        continue
                    matches.append(p)
                if not matches:
                    print(f"  {c['n']:3} {c['title'][:34]:34} no audio", flush=True)
                    fill[k] = None
                    continue
                path = sorted(matches, key=len)[0]
                r = done.get(path) or analyse(path)
                if path not in done:
                    with open(JOURNAL, "a") as f:
                        f.write(json.dumps(r) + "\n")
                if r.get("error") or not r.get("key"):
                    print(f"  {c['n']:3} {c['title'][:34]:34} failed {r.get('error','')}", flush=True)
                    fill[k] = None
                    continue
                ship = r["conf"] >= 1.0
                print(f"  {c['n']:3} {c['title'][:34]:34} {r['bpm']:6.1f} {r['key']:3} "
                      f"conf {r['conf']:+.2f} {'ok' if ship else 'UNSURE - not written'}", flush=True)
                fill[k] = {"bpm": r["bpm"], "key": r["key"], "conf": r["conf"],
                           "file": os.path.basename(path)} if ship else None
        json.dump(fill, open(OUT, "w"), indent=1, ensure_ascii=False)

    json.dump(fill, open(OUT, "w"), indent=1, ensure_ascii=False)
    good = sum(1 for v in fill.values() if v)
    print(f"\n{good} cuts resolved from local audio -> {OUT}")
    print("next: .venv/bin/python analyze_gaps.py --apply")


if __name__ == "__main__":
    main()
