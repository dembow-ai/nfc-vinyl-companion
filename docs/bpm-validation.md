# BPM validation — Echo DLs, 19 tracks, 3 engines (2026-12)

Mixed In Key 12 (store.mik12db) vs Beat This! (beatthis_bpm.py) vs the mic tempo
estimator (static/tempo.js, driven headfully through the real sleeve page by
test/mic_probe2.py + test/bpm_validate_run.py, 25 s windows, 60 s mono WAVs).

## Score

- mic vs MIK (17 comparable): 9 exact, 4 twin/dotted, 4 miss
- Beat This! vs MIK (17 comparable): 12 exact, 3 clean octave twins, 2 miss
  (1 junk-confidence read at 0.082; 1 where MIK itself is the outlier)

## Findings

1. On 4/4 material the mic estimator is MIK-grade: every house/garage cut exact,
   one lock in 3.6 s, several at one-decimal parity.
2. Every mic miss on half-time dubstep is the same bug: the dotted 3/2 relative.
   94↔141, 87.6↔131.7, 93.3↔138, 94↔142, 93.3↪140 (Goan Steppers). This is the
   documented J-88 weak class (sparse drums → weak onset envelope); the noted fix
   is a log-frequency band ODF.
3. Beat This! is the oracle: its "disagreements" with MIK are clean octave twins;
   its one bad read flagged itself with confidence 0.082.
4. MIK snaps to integers (126.9995 → 127.0) and carries one self-outlier
   (No Place to Go 112 vs 140/142 from both our engines). Two Echo DLs tracks are
   absent from its db (Bring Dat Back, Goan Steppers).

## Rule for the crate pipeline

Beat This! + MIK agreeing = truth for tags.json. The mic page is the interactive
verifier (tap, twins, listen), not the sole oracle on sparse half-time material.
A mic lock within a factor of 1.5 of the grid value is the dotted-failure
signature and should be flagged.

## Regression cases for the ODF fix

Relief, Tracks of Time, Iridium, Thinking Of You, Goan Steppers (3/2 dotted),
Serenity, Trust Me, Creation (other), plus Time Flies and Let The Bass as
must-stay-locked controls.
