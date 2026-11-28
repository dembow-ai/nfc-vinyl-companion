# Tempo estimator

The microphone tempo counter on every sleeve and on `/bpm/`. Robot DJs and CDJ
readouts are integer-rounded; this shows one decimal, because 129.2 and 128.8 are
different tempos to someone beatmatching.

## Pipeline

```
mic → AudioWorklet (512-sample frames, 86 Hz) → FFT → spectral flux
    → 10 s envelope → comb/tempogram over 70–180 BPM × tempo prior
    → parabolic peak refine → lock state machine → UI
```

Four failure modes shaped this, all found by running real tracks through the real
`getUserMedia` path:

1. **Never sample on the main thread.** `requestAnimationFrame` runs at 60 Hz while
   the estimator assumes `sampleRate / fftSize` (86 Hz at 512), so every reading
   scales by that ratio — 120 BPM read as 172. Backgrounded windows throttle
   `setTimeout` to ~14 Hz. The sampler lives in an AudioWorklet and derives fps
   from measured timestamps.
2. **Clamp `-Infinity` before differencing.** The analyser returns `-Infinity` for
   digital silence and `-Inf − -Inf` is `NaN`; one silent frame poisons a window.
3. **A clamped confidence can never fall.** `min(1, ratio)` sat at 100% forever.
   The mapping is asymptotic instead.
4. **A moving number is worse than a slow one.** The locked value is frozen.

## Lock rules

Entry needs 5 agreeing windows within 1.4 BPM. Once locked, everything that makes
it stickier accrues with dwell, **capped at 45 s** — past that, extra dwell would
only make a wrong lock unbreakable:

```
hold tolerance      4 + 0.2 × min(45, dwell) BPM
windows to release  5 + floor(dwell / 6)          (9+ for a metrical jump)
confidence floor    0.42 − 0.005 × min(45, dwell)  (floors at 0.18)
```

A re-lock within 6 BPM of the previous value **resumes** that lock with its banked
dwell instead of starting from zero. Without that, every slip reset the hardening
and the display churned 126 → 123 → 129.

A sustained run of estimates that agree with **each other** but not with the lock
is treated as a real change — pitch fader, next record — and moves the number in
about a second. Noise scatters; a change clusters.

Confidence shown is `max(instant score, assurance, dwell curve)`:

- instant: `1 − exp(−(sharp / 5.5)(0.5 + 0.5·margin))`
- assurance: pays out immediately for a sharp, unambiguous winner
- dwell: ramps on a ~1 s constant once the lock has held a few seconds

Clean music locks at 76–90% and reaches 99% within about five seconds. 100% stays
out of reach unless the estimate is genuinely unambiguous.

## Metrical twins

Half/double ambiguity is not solvable by score — Percival & Tzanetakis (n=4011)
found 52% correct, 32.7% half, 5.2% double. So the UI shows both when they are
close: `133.6/178.1`.

- Octave relatives (2×, ½) are displayed but **never promoted to the lead** — score
  alone would call a 126 BPM house record 63.
- The 4/3 and 3/4 family **are** promoted when they score within 62%, because that
  is the classic comb error where the wrong level inflates.

Digits only appear once a reading has settled. While searching, the readout is a
dim `—` with a shimmer bar: a number that is about to change reads as a bug.

## Test suite

```
/usr/bin/python3 test/lock_suite.py
```

Playwright + Chrome, injecting a WAV into a `MediaStream` so the real mic path is
exercised. Reports lock time, value, BPM error, confidence at lock, slips, value
jumps and stray numbers.

Current results against known records:

| case | lock | value | target | err | slips | jumps |
|---|---|---|---|---|---|---|
| 120 BPM click | 5.0 s | 120.2 | 120 | +0.2 | 0 | 0 |
| Time Flies | 5.0 s | 126.0 | 126 | 0.0 | 0 | 0 |
| Let The Bass | 5.0 s | 129.2 | 129 | +0.2 | 0 | 0 |
| Ricochet | 5.0 s | 139.9 | 140 | −0.1 | 0 | 0 |
| silence | — | — | — | — | 0 | 0 |

J-88 reads `133.6/178.1` provisionally (40–45%) and does not lock — its drums are
sparse enough that the onset envelope is weak. The fix there is a log-frequency
band ODF, not a lower threshold.

## Dependencies

None at runtime. `realtime-bpm-analyzer` (Apache-2.0) was evaluated as a drop-in and
measured identical accuracy on the reference tracks, so it is not vendored.
