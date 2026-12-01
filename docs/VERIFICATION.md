# Verification: what each source is worth, and what gets written

Every number on a sleeve page has to survive the question "how do you know".
This document records the measurements that decide which sources are allowed to
answer, so the rules are not folklore.

## Reproduce

```bash
python3 sandbox/bench_methods.py --n 40      # score each source against Rekordbox
python3 sandbox/validate_pipeline.py         # replay through the real decision logic
python3 enrich.py                            # dry run: what would be written
python3 enrich.py --apply                    # write confirmed values only
```

`sandbox/bench_methods.py` samples one cut per record from the cuts whose
Rekordbox tempo is already known, asks every source, and sorts the answers into
five outcomes: same (±0.5), near (±1.0), octave (2× or ½× — the same pulse at a
different metrical level), wrong, and miss.

## Measured on 40 known cuts

| source | hits | precision | median latency | cost |
|---|---|---|---|---|
| yoyaku | 17/40 | 76.5% | ~1.3 s | free (shop API) |
| beatport (via Exa) | 19/40 | 68.4% | ~1.5 s | 1 search |
| tunebat / songbpm (via Exa) | 16/40 | 62.5% | ~2.7 s | 1 search |
| deezer | 3/40 | 66.7% | ~0.7 s | free |
| traxsource (via Exa) | 0/40 | — | ~2.7 s | dropped |
| junodownload (via Exa) | 0/40 | — | — | dropped |

Traxsource and Juno are not indexed at track level; the single Juno "hit" in
probing came from a bestseller chart page, which is why the matcher now refuses
URLs containing `/charts/`, `/bestsellers/`, `/genre/` or `/labels/`.

## The finding that shaped the pipeline

| decision | correct | precision |
|---|---|---|
| two or more sources agree | 12/12 | **100%** |
| one source alone | 6/11 | 55% |
| sources disagree across families | 0/4 | 0% |

A lone catalogue hit is a coin flip wearing a decimal point. So:

- **Confirmed** (≥2 independent sources on the same pulse, octave-equivalent
  values counted as the same) → written.
- **Single** → reported, never written, however plausible.
- **Conflict / held / unknown** → reported, never written.

Octave handling matters: beatport reports drum & bass at 69 where the track is
138. Agreement is judged on pulse, and the value chosen is the one nearest the
rest of the record's own tempos — a 12" is internally consistent, and that
settles 69 vs 138 better than any ranking between sources.

Keys are stricter still: they cannot be cross-checked the way tempos can, so a
key is only written when two sources agree on it.

## What this cannot fix

Coverage is limited by what the sources carry, not by the pipeline. Of 35
records, Yoyaku stocks 13 — it is a shop, and "not stocked" says nothing about
whether a tempo exists. Of the 40 cuts with no tempo, the committee confirmed 3.

The remaining cuts are answerable only from the audio. That is the next real
step, and it is compute rather than network.
