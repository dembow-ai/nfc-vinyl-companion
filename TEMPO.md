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

Seven rules shaped this, the first four found by running real tracks through the
real `getUserMedia` path:

1. **Never sample on the main thread.** `requestAnimationFrame` runs at 60 Hz while
   the estimator assumes `sampleRate / fftSize` (86 Hz at 512), so every reading
   scales by that ratio — 120 BPM read as 172. Backgrounded windows throttle
   `setTimeout` to ~14 Hz. The sampler lives in an AudioWorklet and takes fps
   from the audio clock (rule 6).
2. **Clamp `-Infinity` before differencing.** The analyser returns `-Infinity` for
   digital silence and `-Inf − -Inf` is `NaN`; one silent frame poisons a window.
3. **A clamped confidence can never fall.** `min(1, ratio)` sat at 100% forever.
   The mapping is asymptotic instead.
4. **A moving number is worse than a slow one.** The locked value is frozen.

Two rules hold the rest together; breaking either one is how the comb became a
plain autocorrelation again:

5. **Score every candidate on the same harmonic budget.** The autocorrelation
   reaches the fourth harmonic of 70 BPM (~295 frames at 86 fps) and the comb is
   normalised by the weights it actually used. Stopping at one beat (74 frames)
   left 70–139 BPM with a single harmonic, so house and techno were scored by an
   ordinary autocorrelation — the half/double confusion the comb exists to
   prevent. A candidate the lag range cuts short must not be scored on a smaller
   budget than one that got every lag.
6. **Time everything on the audio clock.** `fps` is `sampleRate / fftSize`, exact
   by construction, and envelope stamps are frame numbers posted by the worklet,
   never `performance.now()` on arrival: arrival jitter moves every lag. A
   main-thread sampler manages ~14 Hz, which cannot measure tempo at all — when
   the measured frame rate is under 55 Hz the estimator emits `slow` and never
   locks, rather than rescaling every reading by the ratio it got wrong.

7. **An onset is a bin rising above its own running mean, not a dB jump.**
   A phone across a room, or across a field, hears a quiet, rolled-off,
   reverberant record under room noise. Every quiet bin's level then wobbles
   ~3 dB a frame, and a positive dB difference summed over all 256 bins is
   about 3 of flux whatever the music does — 250 quiet bins outvote the bass,
   and a beat adds ~2 at best. Each bin is measured against its 4 s mean power
   and gated at 3× that mean (4.8 dB); only the excess above the gate counts,
   in dB. Noise clears the gate on ~5% of frames, each by a fraction of a dB;
   a beat clears it by the whole transient. Both the mean and the flux are
   ratios, so a quiet, distant signal reads like a loud one, and a held pad
   sits on its own mean and adds nothing. The timer fallback's analyser is
   widened to −120…0 dB so a quiet spectrum is not clamped flat at −100.
   The flux then leaves the sampler **cubed** (onset emphasis): reverb and
   distance smear one hit over ~13 frames and the comb's peak is diluted by
   the ridge around it, so the cube rewards the frame where the whole band
   hits together and drops the tail. `sandbox/distance_check.mjs` is the room
   check: on a synthetic 6 dB-SNR, 1.8 kHz-rolled-off signal the old dB flux
   reads 90–127 BPM at every tempo and never locks; gated, it reads the right
   value 66–80% of windows; cubed, conf clears 0.55 and the lock rule fires,
   while noise alone stays at conf 0.48 and never locks.

The `AudioContext` is also created and resumed **inside the tap**, before
`getUserMedia`: iOS Safari keeps a context made outside the gesture suspended,
and `resume()` after an `await` is outside it too. A context that still is not
`running` once the graph is connected throws `BlockedError` instead of showing
"listening…" to a page that will never receive a frame, and a watchdog reports
`no audio` when no frame arrives within 1.5 s.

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

An octave flip inside a lock is not a contradiction: the estimator reads 85 and
then 169.8 from one window to the next — the same record and beat grid at the
other level — so an octave reading holds the lock and shows the twin beside it.

An ambiguous level scores low by construction (the twin takes half the
evidence), so a tempo with a real twin beside it (altScore ≥ 0.65) locks at
confidence 0.35 instead of 0.55.

When the lead has **no phase fit**, the fit chooses the level: try the reported
twin and then the octave relatives, and lock the one whose onsets sit on their
beats. On the room corpus (`sandbox/corpus_check.mjs`) a 165 BPM house pattern
reads 82.5, the 82.5 grid has no fit, and 164.9 does — 16 of 30 corpus cases
were right before this rule, 22 after.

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

Cases: the six reference tracks and silence from `dist/__audio/`, four slow click
tracks (85, 92, 105, 110 BPM) synthesised in the page so they need no audio file
in the repo, and a blocked `AudioContext` — the page must say so, never show
"listening…".

Two sandbox checks need no audio files and no browser:

```
node sandbox/distance_check.mjs   # the room check: one 120 BPM pattern at four
                                  # distances, and noise alone
node sandbox/corpus_check.mjs     # eight drum patterns (house, breakbeat,
                                  # tresillo, swing, half-time, sparse, UKG
                                  # 2-step, 2-step dnb) × five tempos ×
                                  # near/far: the reading, the confidence and
                                  # the lock rule per case
```

Corpus readings through the full path (`onFlux` → `settle`), far room: UKG and
2-step lock correctly at 88, 105, 128, 132, 165 and 174; 150 reads half (75);
2-step dnb at 174 locks its half-time level (87).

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
