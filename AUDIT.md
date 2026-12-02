# Workflow audit — what is wrong, what was fixed, what remains

Audited the crate pipeline end to end: 33 root scripts (~6,700 LOC), 35 records,
182 cuts, one Cloudflare Pages deploy, one local dashboard. Findings are ordered
by what can actually hurt you, not by tidiness.

## Verdict

The pipeline produces trustworthy *numbers* and was built on an untrustworthy
*foundation*. Three structural faults mattered more than any algorithm:

1. **`key` meant three different things** depending on which script wrote the row
   (Camelot integer + mode, Open Key string, or a note name). Every stage was
   internally consistent, so nothing errored — and every sleeve page printed a key
   converted by one of four separate, three-of-them-wrong functions.
2. **Six scripts truncated `records.json` before writing it.** A crash between
   truncate and finish lost the crate. No atomic write, no validation, one backup.
3. **Nothing tested anything.** No unit tests, no CI. The key bug survived weeks
   of use; a single test on `camelot_to_open("11A")` would have caught it on day one.

## Findings

| # | severity | finding | evidence | status |
|---|---|---|---|---|
| 1 | critical | `key` had three encodings across sources | 55 int+mode, 90 str (Open Key *and* note names), 37 null in one file | **fixed**: canonical `key` (Open Key) + `camelot`, mode removed |
| 2 | critical | four competing key converters, three wrong | `build.py`, `cuts_lookup.py`, `beatport_lookup.py` pasted Camelot through; `fill_online.py` used `(n-5)` | **fixed**: `openkey.py` is the only implementation |
| 3 | critical | non-atomic writes to the only data file | `json.dump(doc, open(REC,"w"))` in 6 scripts | **fixed**: `store.save()` — temp file, fsync, `os.replace`, `.bak`, validate-before-write |
| 4 | high | no schema enforcement; bad values reached pages | `bpm` stored as int and float; keys unvalidated | **fixed**: `schema.normalize_doc()` + `validate()`, run on every write |
| 5 | high | no tests, no CI | zero test files, no workflow | **fixed**: 27 unit tests + CI gate |
| 6 | high | three overlapping "fill" paths (`fill_online`, `verify_online`+`apply_online`, `enrich`) | duplicated merge logic with different rules | **fixed**: `fill_online.py` deleted; verify → apply, and enrich for committee fills |
| 7 | high | analysis window inconsistent (180 s in `analyze_gaps.py`, 120 s in benchmarks, 30 s in the key test) | tempo and key both drift with window length | **partly fixed**: benchmarks pin 120 s; `SEG` documented. Canonical constant still to centralise |
| 8 | medium | keys are printed as fact but are ~33% reliable | cross-model test below | **open**: display provenance, don't imply certainty |
| 9 | medium | `results/` is gitignored, so evidence (bench runs, conflicts, review queues) is not versioned | `git check-ignore results/` | **open**: commit the small summaries, ignore the caches |
| 10 | medium | dashboard runs only while a shell is open; no service | earlier session noted no LaunchAgent | **open**: launchd unit or a `make dashboard` |
| 11 | medium | no `requirements.txt`, no LICENSE | absent; `essentia`, `onnxruntime`, `patchright` implicit | **open**: pin deps, pick a licence |
| 12 | low | `find_audio()` shells out to `find` with a 120 s timeout | slow on a 936-artist library, silently truncates | **open**: walk with a cached index |
| 13 | low | `add_record.py` shells out per step, so one failure leaves a partial import | `subprocess.run` chain | **open**: import in-process, or make steps idempotent |
| 14 | low | 33 flat scripts at repo root | discoverability | **partly fixed**: dead paths removed; a `crate.py` dispatcher is the next step |

## Cross-validation with other models

**Tempo.** Four engines on 37 real vinyl rips with known Rekordbox tempo:

| engine | exact | median error | per track |
|---|---|---|---|
| Beat This! (CPJKU 2024, ONNX) | 83.8% | 0.02 BPM | 7.4 s |
| Essentia multifeature | 81.1% | 0.03 BPM | 1.7 s |
| Essentia degara | 78.4% | 0.05 BPM | 0.5 s |
| Essentia BeatTrackerMultiFeature | — | — | broken wrapper: returns no beats |

They fail on *different* tracks, which is what makes agreement useful: integrated
result 32/37 = 86.5% within 1 BPM.

**Key.** The uncomfortable result. Two independent families were tested against
the same 12 files:

```
                        exact vs Rekordbox
Essentia bgate                 4/12   33%
Essentia krumhansl             4/12   33%
Essentia temperley             2/12   17%
Essentia edma                  4/12   33%
S-KEY (Deezer neural, ONNX)    4/12   33%
```

The four Essentia profiles agree with **each other** and are wrong together —
they share a chroma front end, so they cannot validate one another. S-KEY is a
genuinely independent model and lands on the same 33%, with very low confidence
(0.045–0.093) on these recordings.

That leaves three possibilities and no way to separate them from this data:
Rekordbox's own key analysis is weak on these rips; the rips are pitch-shifted
(turntable speed); or keys are simply this hard on sparse electronic material.
**Do not treat a printed key as verified.** Either way the display rule should be:
show the source, and prefer Rekordbox/catalogue over model-derived.

## Refactors applied

```
new   openkey.py       one converter, tested against two published charts
new   schema.py        canonical cut shape + structural validation
new   store.py         the only writer: normalise -> validate -> atomic replace
new   tests/           27 tests: conversions, normalisation, store, decisions
new   .github/workflows/ci.yml   tests + schema check + "dist is not stale"
gone  fill_online.py   superseded by verify_online + apply_online + enrich
gone  repair_openkeys.py  superseded by schema.normalize on write
```

The committed `dist/` is now guarded: CI rebuilds and fails if the output differs
from what is committed, so a deploy can never ship a stale page.

## Recommended next, in order

1. **Make keys honest in the UI** — a key with `key_source` not in
   `{rekordbox, beatport, yoyaku}` renders as a candidate, not a fact.
2. **`requirements.txt` + LICENSE**, and pin essa/onnx versions; the analysis path
   currently depends on whatever is in this machine's `.venv`.
3. **One analysis constant** (`ANALYSIS_SECONDS`) used by the pipeline and the
   benchmarks; today they disagree and the numbers move with it.
4. **Dashboard as a service** — a launchd unit, so resync is not tied to a terminal.
5. **`crate.py` dispatcher** (`crate sync | analyse | enrich | build | deploy`) so
   the entry points stop being 33 filenames.
