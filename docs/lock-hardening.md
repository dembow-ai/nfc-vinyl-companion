# Lock hardening — honest-lock rule + dotted twin display (2026-12)

Calibration finding first: the dotted 3/2 rivals do NOT score close to the lead.
Relief's top-6 comb candidates are a wall of 90-91s; Thinking Of You's live comb
sits near 112 while locked at 94. A score-ratio guard (the octave guard's shape)
can never see them. What the debug did show: Thinking Of You committed 94 at
83% confidence with a NULL phase fit — zero onsets on the grid it locked.

## The two cuts

1. **Honest-lock rule** (settle): when refineByPhase returns null at lock entry
   (< 12 onsets within 30% of a beat), the lock does not commit — stay
   provisional and keep listening. The J-88 precedent generalized: sparse
   material reads provisional until onsets sit on a grid. Every previously
   correct lock already phase-fits, so nothing honest slows down.
2. **Dotted twin display** (estimateFromEnvelope): when the lead sits in the
   85-105 dotted shelf, the x1.5 relative joins the twin display. A locked
   92.1 now shows "92.1/138.5" — the DJ tempo visible instead of hidden.
   Display only; the lock never swaps on it.

## Regression scoreboard (after)

| case | before | after | verdict |
|---|---|---|---|
| click 120 | 120.2 | 120.3 locked | pass |
| click 140 | — | 140.0 locked | pass |
| silence | no lock | no lock | pass |
| Time Flies | 126.0 | 126.0 locked | pass |
| Let The Bass | 129.0 | 129.9 locked | pass (+0.9, phase window variance) |
| Joyride | 136.0 | 136.1 locked | pass |
| Hamburg | 139.9 | 139.9 locked | pass |
| Relief | 94 locked | 90.8 provisional (twins shown) | honest downgrade |
| Thinking Of You | 94 locked conf 0.83, no onsets on grid | **141.8 locked** (~ MIK 142 / BeatThis 141.8) | fixed |
| Tracks of Time | 87.6 locked, no fit | provisional, no false lock | honest |
| Iridium | 93.3 bare | 92.1 locked + 138.5 shown | truth visible |

Every confident-wrong state resolved to truth or to honest ambiguity; nothing
correct broke. Known open case: pure tresillo intros (Relief) phase-fit the
dotted grid — the onsets genuinely repeat at 1.5 beats there, so the
measurement is honest even though the DJ counts 140; full-track evidence
(snares, hats) is what moves the comb, and the twin display carries it.

## Rebalance (same day): best-guess locks

Withholding the lock entirely swung too far — a readout that wanders forever is
a worse tool than a number that admits what it is. The honest-lock rule now
commits unfitted readings as BEST GUESSES: confidence capped at 0.6, metrical
twin stays on the display, integer snap (demands 0.75) never fires for them.
Re-verified: Relief 97.6 (guess), Tracks of Time 117.4 (guess),
Thinking Of You **142.3 locked** (MIK 142.05), Time Flies 126.1 (control).
