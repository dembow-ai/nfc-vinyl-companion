# BPM: what we run now, and what it is worth

The tempo engine was an onset autocorrelation (Essentia `RhythmExtractor2013`).
It is a good algorithm and it is the wrong shape for this problem: autocorrelation
answers "what periodicity dominates the onset envelope", and a kick drum every
other beat produces a perfectly convincing periodicity at twice the tempo. That
is how a 138 BPM dubstep cut gets written down as 69.

This document records what replaced it, measured on the only ground truth this
crate has — 37 vinyl rips whose Rekordbox tempo is already known.

## Reproduce

```bash
.venv/bin/python sandbox/bench_bpm.py --max-seconds 120    # every detector, one pass
.venv/bin/python sandbox/octave_features.py                # octave analysis
```

`corpus()` in `sandbox/bench_bpm.py` matches cut titles to files under
`~/Music/Music Library - Organized`, so a wrongly named folder shows up as a miss
rather than as a silent wrong answer. 37 of 182 cuts resolve; the rest have no
audio on this Mac.

## The engine: Beat This! (CPJKU 2024)

`beatthis_bpm.py` is a Python port of `CPJKU/beat_this`, using the ONNX graphs
already staged in bonk-beta (`models/beatthis_*.onnx`, MIT). It predicts a **beat
grid** — a timestamp for every beat — and the tempo is the median inter-beat
interval, refined over the intervals that agree with it. A half-tempo answer is
therefore not one of the easy mistakes: the model would have to place beats twice
as far apart and still call them beats.

Front end is the model's own log-mel graph at 22.05 kHz / 50 fps, run in 60 s
windows so a long side does not hold the whole STFT in memory.

## Measured on 37 known cuts (120 s window)

| detector | exact | ±1 BPM | octave errors | wrong | median abs error | per track |
|---|---|---|---|---|---|---|
| **Beat This!** | **83.8%** | 83.8% | **4** | 2 | **0.02 BPM** | 5.5 s |
| Essentia multifeature | 81.1% | 81.1% | 6 | 1 | 0.03 BPM | 1.3 s |
| Essentia BeatTrackerMultiFeature | 81.1% | 81.1% | 6 | 1 | 0.03 BPM | 1.1 s |
| Essentia degara | 78.4% | 83.8% | 5 | 1 | 0.05 BPM | 0.4 s |

Essentia multifeature is closer than its reputation suggested — 81% — and it is
4× faster. On this crate they fail on *different* tracks, which is why the
pipeline keeps both and records their agreement rather than picking one.

Two cautions about that table:

- **The three Essentia rows are one opinion, not three.** They share the same
  onset-detection machinery and beat-tracking family, so their agreement is
  correlation, not confirmation. Only Beat This! (a neural beat grid) versus
  Essentia (ODF + autocorrelation/comb) counts as a genuine cross-family check.
  The same mistake made the key comparison useless: four Essentia key profiles
  agreed with each other and were wrong together.
- `BeatTrackerMultiFeature` returned 0/37 in two earlier runs because it returns
  `(beats, confidence)` in this build and the wrapper unpacked four values — the
  exception was being scored as a miss. A benchmark that converts crashes into
  misses grades itself, so exceptions must fail the run.

## Octave ambiguity is the real limit, and it is not a bug

Every remaining error is a metrical-level choice, and the detectors agree with
each other while being wrong: Pugilist "Pyre" is 85 BPM in Rekordbox and 169.7 in
all three estimators; Introspekt "Respect" is 70 in Rekordbox and 140 everywhere.
Agreement between estimators cannot fix this — they are measuring the same pulse
and disagreeing about what to call the beat. This is the open problem in the
field ("Music Tempo Estimation: Are We Done Yet?", TISMIR 2024).

Two things were tried and rejected:

- **Kick-band ACF ratio** (does the low end repeat at twice the grid period?).
  In-sample it looked strong: threshold 4.0 fixed two cases, broke none, 83.8% →
  89.2%. Leave-one-out gave 86.5% — and then the same track measured 4.55 at
  120 s, **−0.01 at 180 s and 0.81 over the full side**. The feature is a window
  boundary artifact, not a meter. It survives only behind `BEATTHIS_OCTAVE=1`.
- **Record-level context** (assume a 12" shares one tempo range). Fails on the
  exact records that need it: Triads genuinely contains 162, 170, 85 and 85 BPM
  cuts, and Rekordbox prints both levels on the same side.

What the pipeline does instead: when the two engines differ by a factor of two,
the cut is flagged `bpm_octave_ambiguous` with both readings kept in `bpm_note`,
so it is visible rather than silently resolved by a coin flip.

## Integrated result

`analyze_gaps.analyse()` now runs Beat This! first, Essentia multifeature second,
and records provenance:

- `bpm_source: "beatthis+essentia"` — both engines within 1 BPM (28 of 37 cuts).
- `bpm_source: "beatthis"` — Beat This! only, with Essentia's value in `bpm_alt`.
- `bpm_octave_ambiguous: true` — the two disagree by exactly 2× (6 of 37).

**Within 1 BPM of Rekordbox: 32/37 = 86.5%.** Against 81% for the previous
Essentia-only path. The five misses: two are Chasm at 139.4 against 138 (+1.4 BPM,
a real disagreement), three are octave convention (85/170, 85/170, 70/140).

## Cost

7.4 s per cut at a 120 s window, ~9 s with the Essentia cross-check. A 182-cut
crate is about 27 minutes of one core — worth running as a batch, not on the
request path. Sessions are loaded once; memory settles near 1.1 GB with
`enable_mem_pattern=False`.

## Not done

- **A detector trained on this crate.** 37 labelled cuts is enough to choose
  between existing engines and not enough to fine-tune one.
- **Downbeat-aware tempo.** Beat This! also emits downbeats; using bar-level
  structure to settle 4/4 vs half-time is the most promising remaining idea, and
  it needs its own validation set before it earns a place in the pipeline.
