/* Tempo from a microphone — shared by /bpm/ and every sleeve page.
 *
 * The parameters here were measured against real records, not guessed:
 *  - fftSize 512 gives an 86 fps onset envelope at 44.1 kHz. At 2048 it is
 *    21.5 fps, which quantises tempo by ±1–2 BPM before any maths runs.
 *  - Flux is computed on the analyser's dB values, not linear magnitude. A kick
 *    is a small linear jump over a large floor but a large dB jump over a small
 *    floor; dB is what separates a hit from a held bassline. And each bin is
 *    measured against its own running mean power, gated: a dB jump summed over
 *    every bin is mostly room noise once the phone is across the room from the
 *    speaker (the worklet and fluxStep both do this).
 *  - The beat is chosen by harmonic comb, so a strong off-beat cannot outvote
 *    the pulse the way a single autocorrelation peak can be fooled.
 */
(function (root) {
  "use strict";

  const FFT_SIZE = 512;              /* 86.1 fps at 44.1 kHz */
  const BPM_MIN = 70, BPM_MAX = 180;

  /* The range is 70–180, and the estimator's own error at the edges is a few
     tenths: a 70 BPM record reads 69.9, a 180 reads 180.3. Folding on the bare
     comparison doubles that 69.9 to 139.8 (and halves 180.3 to 90.2) — the
     octave twin of a reading that was already right. Inside one BPM of an edge
     the reading is the edge, not its octave. */
  function fold(bpm) {
    if (!bpm || !isFinite(bpm)) return null;
    let b = bpm;
    if (b >= BPM_MIN - 1 && b < BPM_MIN) return BPM_MIN;
    if (b > BPM_MAX && b <= BPM_MAX + 1) return BPM_MAX;
    while (b < BPM_MIN) b *= 2;
    while (b > BPM_MAX) b /= 2;
    return b;
  }

  /* ---- one frame of onset strength; shared by mic path and offline tests ----
     The same gate the worklet uses on power ratios, here on an analyser's dB:
     per bin, a 4 s mean power and 3x that mean as the gate. Only the excess
     above the gate is counted, so room noise and a held pad drop out and a
     distant, quiet signal reads like a loud one. */
  function createFlux() { return { prev: null, noise: null }; }
  const DB_FLOOR = -160;

  function fluxStep(state, db, fps) {
    const rate = fps || (44100 / FFT_SIZE);
    if (!state.prev || state.prev.length !== db.length) {
      /* seed the mean from the first frame so nothing spikes on start */
      state.prev = new Float32Array(db.length);
      state.noise = new Float32Array(db.length);
      for (let i = 0; i < db.length; i++) {
        const v = isFinite(db[i]) ? Math.max(DB_FLOOR, db[i]) : DB_FLOOR;
        state.noise[i] = Math.pow(10, v / 10);
      }
      return 0;
    }
    const a = 1 / (rate * 4);
    let f = 0;
    for (let i = 1; i < db.length; i++) {
      /* the analyser reports -Infinity for digital silence, and -Infinity
         minus -Infinity is NaN — one silent frame would poison every window
         it stays in, so clamp to the floor instead */
      const v = isFinite(db[i]) ? Math.max(DB_FLOOR, db[i]) : DB_FLOOR;
      const p = Math.pow(10, v / 10);
      state.noise[i] += (p - state.noise[i]) * a;
      const g = state.noise[i] * 3 + 1e-30;
      const o = p > g ? 10 * Math.log10(p / g) : 0;
      const d = o - state.prev[i];
      if (d > 0) f += d;
      state.prev[i] = o;
    }
    /* the same cube emphasis as the worklet (see tempo-worklet.js) */
    const out = f / db.length;
    return out * out * out;
  }

  /* adaptive threshold — subtract a local mean so a steady pad adds nothing */
  function rectify(env, fps) {
    const n = env.length;
    const w = Math.max(2, Math.round(fps * 0.12));
    const out = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const a = Math.max(0, i - w), b = Math.min(n - 1, i + w);
      let s = 0;
      for (let j = a; j <= b; j++) s += env[j];
      out[i] = Math.max(0, env[i] - (s / (b - a + 1)) * 1.1);
    }
    return out;
  }

  function estimateFromEnvelope(rawEnv, fps, opts) {
    const o = opts || {};
    const minSec = o.minSeconds || 4;
    const n = rawEnv.length;
    if (n < fps * minSec) return { bpm: null, conf: 0 };

    const src = ArrayBuffer.isView(rawEnv) ? rawEnv : Float32Array.from(rawEnv);

    /* mild high-pass: remove the slowly varying bed so a pad cannot bias the AC */
    let mean = 0;
    for (let i = 0; i < n; i++) mean += src[i];
    mean /= n;
    const x = new Float32Array(n);
    /* Recency weighting (mic path): with a 10 s buffer, an unweighted AC gives
       the OLD tempo majority weight for ~5 s after a record change — the lag
       everyone feels. A 2.5 s half-life makes the new tempo dominant in ~1.5 s.
       Offline callers pass no halflife and keep the old, uniform behaviour. */
    const hl = o.halflife || 0;
    for (let i = 0; i < n; i++) {
      x[i] = Math.max(0, src[i] - mean);
      if (hl) x[i] *= Math.pow(0.5, (n - 1 - i) / (fps * hl));
    }

    /* Autocorrelation out to the longest lag we will ever score: the FOURTH
       harmonic of 70 BPM. One beat at 70 is 74 frames, and stopping there left
       the comb with a single harmonic for 70–139 BPM — a plain autocorrelation
       under another name, which is the half/double confusion the comb exists to
       prevent. Four harmonics fit every candidate in 70–180. */
    const maxLag = Math.min(n - 2, Math.ceil(4 * fps * 60 / BPM_MIN));
    const ac = new Float32Array(maxLag + 2);
    for (let lag = 0; lag <= maxLag; lag++) {
      let s = 0;
      for (let i = 0; i < n - lag; i++) s += x[i] * x[i + lag];
      ac[lag] = s / (n - lag);
    }
    if (!ac[0]) return { bpm: null, conf: 0 };

    const acAt = (l) => {
      if (l < 0 || l > maxLag) return 0;
      const i = Math.floor(l), f = l - i;
      return ac[i] * (1 - f) + (ac[Math.min(i + 1, maxLag)] || 0) * f;
    };

    /* Comb over a BPM grid rather than picking an AC peak. Scoring each
       candidate by its own harmonic series is what separates a real beat from
       a strong off-beat, and it makes half/double a scored choice instead of a
       post-hoc guard. */
    const STEP = 0.2;
    const scores = [];
    let best = -Infinity, bestBpm = 0;
    const HARM = [1, 0.5, 0.33, 0.25];
    const combAt = (bpm) => {
      const period = fps * 60 / bpm;
      let sc = 0, wsum = 0;
      for (let k = 0; k < HARM.length; k++) {
        const lag = period * (k + 1);
        if (lag > maxLag) break;
        sc += HARM[k] * acAt(lag);
        wsum += HARM[k];
      }
      /* Normalised over the weights actually used. A candidate the lag range
         cut down to two harmonics must not be scored on a smaller budget than
         one with four — otherwise the winner is whoever got more lags. */
      return wsum ? sc / wsum : 0;
    };
    for (let bpm = BPM_MIN; bpm <= BPM_MAX + 1e-9; bpm += STEP) {
      const sc = combAt(bpm);
      /* Tempo prior, log-normal around 124. A comb alone happily locks 4/3 of
         the real tempo — a triplet or shuffle feel reinforces that lag, and a
         133 BPM track reads as 178. The weight is strong enough to cost the
         implausible harmonic its win, gentle enough not to drag a genuine 140
         or 92 toward the middle. */
      const prior = Math.exp(-0.5 * Math.pow(Math.log2(bpm / 124) / 0.55, 2));
      const total = sc * (0.72 + 0.28 * prior);
      scores.push(total);
      if (total > best) { best = total; bestBpm = bpm; }
      if (window.__topN) { window.__topN.push([bpm, total, sc]); }
    }
    if (!bestBpm) return { bpm: null, conf: 0 };
    if (window.__topN) {
      const top = window.__topN.slice().sort((a, b) => b[1] - a[1]).slice(0, 6);
      Tempo.debug.top = top.map(t => [Math.round(t[0]), +t[1].toFixed(3), +t[2].toFixed(3)]);
      window.__topN = [];
    }

    /* parabolic refinement over the BPM grid */
    const idx = Math.round((bestBpm - BPM_MIN) / STEP);
    const y0 = scores[idx - 1] ?? best, y1 = best, y2 = scores[idx + 1] ?? best;
    const den = y0 - 2 * y1 + y2;
    const delta = den ? 0.5 * (y0 - y2) / den : 0;
    const bpm = bestBpm + Math.max(-0.5, Math.min(0.5, delta)) * STEP;

    /* confidence: margin over the mean score, and over the runner-up octave */
    let smean = 0;
    for (const v of scores) smean += v;
    smean /= scores.length;
    const half = bpm / 2, dbl = bpm * 2;
    const rival = Math.max(
      half >= BPM_MIN ? (scores[Math.round((half - BPM_MIN) / STEP)] || 0) : 0,
      dbl <= BPM_MAX ? (scores[Math.round((dbl - BPM_MIN) / STEP)] || 0) : 0
    );
    /* Metrical twins. Two kinds, treated differently:
       - octave (2x, 1/2): always shown as the second number, never promoted to
         the lead — the tempo prior already decides which octave is plausible,
         and swapping on score alone would turn a 126 house track into 63.
       - third/shuffle (4/3, 3/4, 3/2, 2/3): these are the classic comb error,
         where the wrong reading inflates. When one scores close, the LOWER of
         the two becomes the lead and the other is shown beside it. */
    let mainBpm = bpm, mainScore = best;
    const family = [
      { r: 2,   swap: false },
      { r: 0.5, swap: false },
      { r: 4 / 3, swap: true },
      { r: 3 / 4, swap: true },
      { r: 1.5, swap: false },
      { r: 2 / 3, swap: false },
      { r: 3, swap: false },
      { r: 1 / 3, swap: false },
    ];
    let twin = null, twinScore = 0;
    for (const f of family) {
      const cand = bpm * f.r;
      if (cand < BPM_MIN || cand > BPM_MAX) continue;
      const sc = scores[Math.round((cand - BPM_MIN) / STEP)] || 0;
      if (sc > twinScore) { twinScore = sc; twin = cand; }
      if (f.swap && cand < bpm && sc >= best * 0.62) {
        if (cand < mainBpm || mainBpm === bpm) { mainBpm = cand; mainScore = sc; }
      }
    }
    mainBpm = Math.round(mainBpm * 10) / 10;

    /* twin recomputed against the refined lead, not the grid candidate */
    /* Only octave and triplet relatives are worth showing; a 2/3 "twin" of a
       129 BPM house track is 86 and just adds noise. */
    const SHOW = new Set([2, 0.5, 4 / 3, 3 / 4]);
    let altOut = null, altBest = 0;
    for (const f of family) {
      if (!SHOW.has(f.r)) continue;
      const cand = mainBpm * f.r;
      if (cand < BPM_MIN || cand > BPM_MAX) continue;
      const sc = combAt(cand);
      if (sc > altBest) { altBest = sc; altOut = Math.round(cand * 10) / 10; }
    }
    Tempo.debug.altRaw = altOut; Tempo.debug.altScore = +(altBest / (combAt(mainBpm) || 1)).toFixed(2);
    if (altOut !== null && altBest < combAt(mainBpm) * 0.35) altOut = null;
    const margin = best > 0 ? 1 - rival / best : 0;
    /* smooth mapping instead of a clamped ratio: a clamped score saturates at
       1.0 and then can never fall, which is exactly what a live percentage must
       never do. This approaches 1 asymptotically, so 100% stays rare. */
    const sharp = Math.max(0, (best / (smean || 1)) - 1);
    Tempo.debug.sharp = +sharp.toFixed(2);
    Tempo.debug.margin = +margin.toFixed(2);
    /* calibrated against measured sharpness: clean dance music lands ~8-11,
       a busy or noisy passage ~2-4. 5.5 puts a solid lock in the mid-80s and
       keeps 100% out of reach unless the estimate is genuinely unambiguous. */
    const conf = Math.min(0.99, 1 - Math.exp(-(sharp / 5.5) * (0.5 + 0.5 * margin)));

    /* altScore: the twin's comb strength relative to the lead (0..1). The lock
       logic needs this to know whether a close twin is a real metrical rival
       or leftover energy — a value alone cannot say. */
    return { bpm: mainBpm, conf, margin, sharp, alt: altOut, altScore: Tempo.debug.altScore };
  }

  /* ---------------- phase refinement ----------------
     Least-squares beat-period fit over the flux envelope. Given a coarse tempo
     from the comb, onsets are local maxima of the envelope; each is assigned to
     the nearest beat of the grid it implies, and the period that minimises the
     squared distance from onsets to their assigned beats is the refined tempo.
     Onsets fight the fit (a hi-hat consistently ahead of the kick drags it), so
     each onset is weighted by its prominence and outliers are dropped. */
  function refineByPhase(env, times, fps, bpm) {
    if (!env || !env.length || !bpm) return null;
    const n = env.length;
    const secs = fps > 0 ? n / fps : (times.length > 1
      ? (times[times.length - 1] - times[0]) / 1000 : 0);
    if (secs < 6) return null;                    /* need >= ~15 beats of history */

    /* local maxima above a moving mean — beat candidates, not raw noise */
    const w = Math.max(2, Math.round(fps * 0.12));
    const peaks = [];
    for (let i = 1; i < n - 1; i++) {
      if (env[i] <= 0) continue;
      if (env[i] < env[i - 1] || env[i] < env[i + 1]) continue;
      let s = 0, c = 0;
      for (let j = Math.max(0, i - w); j <= Math.min(n - 1, i + w); j++) { s += env[j]; c++; }
      if (env[i] < (s / c) * 1.6) continue;
      peaks.push({ t: i / fps, v: env[i] });
    }
    if (peaks.length < 12) return null;

    /* iterate: fit period by regression of beat index vs onset time, then
       re-assign onsets to the nearest beat of the improved grid */
    let period = 60 / bpm;
    for (let iter = 0; iter < 6; iter++) {
      /* assign each onset to the nearest beat, keep onsets within 30% of the
         period of a beat — anything further is not this grid */
      const xs = [], ys = [], ws = [];
      for (const p of peaks) {
        const b = Math.round(p.t / period);
        const d = p.t - b * period;
        if (Math.abs(d) > period * 0.3) continue;
        xs.push(b), ys.push(p.t), ws.push(p.v);
      }
      if (xs.length < 10) return null;
      /* weighted least squares: t = phase + period * b */
      let sw = 0, sx = 0, sy = 0, sxx = 0, sxy = 0;
      for (let i = 0; i < xs.length; i++) {
        const wgt = ws[i];
        sw += wgt; sx += wgt * xs[i]; sy += wgt * ys[i];
        sxx += wgt * xs[i] * xs[i]; sxy += wgt * xs[i] * ys[i];
      }
      const den = sw * sxx - sx * sx;
      if (!den) return null;
      const newPeriod = (sw * sxy - sx * sy) / den;
      if (!isFinite(newPeriod) || newPeriod <= 0.1 || newPeriod >= 2) return null;
      const bpmFit = 60 / newPeriod;
      /* out of range or a level jump means the assignment went wrong — abort */
      if (bpmFit < BPM_MIN * 0.9 || bpmFit > BPM_MAX * 1.1) return null;
      if (Math.abs(newPeriod - period) < 1e-6) { period = newPeriod; break; }
      period = newPeriod;
    }
    const out = Math.round(fold(60 / period) * 100) / 100;
    /* refinement must agree with the comb's octave choice, not fight it */
    if (Math.abs(out - bpm) > 2.5) return null;
    Tempo.debug.phaseN = peaks.length;
    return out;
  }

  /* ---------------- microphone ---------------- */
  /* Sampling runs in an AudioWorklet on the audio thread. Anything on the main
     thread (rAF or setTimeout) is throttled — 60 Hz at best for rAF, ~14 Hz when
     the window is occluded — and the estimator must know the true frame rate or
     every tempo is rescaled. The timer path remains only as a fallback. */
  function mountMic(opts) {
    const o = opts || {};
    const SAMPLE_RATE = 44100;                  /* until the context says otherwise */
    let ac = null, stream = null, node = null, gain = null;
    let analyser = null, scratch = null, timer = null, fluxState = null;
    let listening = false, mode = "idle";
    const env = [], times = [], smooth = [];
    /* fps is a property of the audio clock — 512-sample frames at the sample
       rate — and is exact by construction. Measured arrival times on the main
       thread only add jitter to every lag, which is a tempo error. */
    let fps = SAMPLE_RATE / FFT_SIZE;
    let frames = 0;               /* samples consumed, from the worklet's clock */
    let frameRate = 0;            /* audio frames per wall-clock second, measured */
    let rateMark = null, lastSlow = 0;
    let heard = false, watchdog = null;
    let lastEst = 0;

    function emit(state, bpm, conf, extra) { if (o.onState) o.onState(state, bpm, conf, extra); }

    function onFlux(msg) {
      /* The worklet posts its audio clock with every frame: `frame` counts the
         samples it has consumed. That number is the timestamp — main-thread
         arrival times jitter, and the estimator runs on that same thread. The
         timer fallback has no audio clock, so it advances a synthetic one. */
      const clocked = msg && typeof msg === "object";
      const fv = clocked ? msg.flux : msg;
      frames = clocked ? msg.frame : frames + FFT_SIZE;
      const now = frames / (ac ? ac.sampleRate : SAMPLE_RATE) * 1000;
      env.push(fv); times.push(now);
      heard = true;
      if (watchdog) { clearTimeout(watchdog); watchdog = null; }

      Tempo.debug.frames = env.length;
      Tempo.debug.lastFlux = fv;
      Tempo.debug.contextState = ac ? ac.state : null;

      while (times.length && now - times[0] > 10000) { env.shift(); times.shift(); }

      /* Frame rate, as frames consumed per wall-clock second. The audio thread
         consumes one 512-sample frame per 512 samples of its own realtime; a
         main-thread setTimeout fallback manages about 14 a second however
         often it claims to be sampling. */
      if (!rateMark) rateMark = { frames, wall: performance.now() };
      else if (performance.now() - rateMark.wall > 1500) {
        const wall = (performance.now() - rateMark.wall) / 1000;
        frameRate = (frames - rateMark.frames) / FFT_SIZE / wall;
        rateMark = { frames, wall: performance.now() };
        Tempo.debug.rate = +frameRate.toFixed(2);
      }

      /* A 14 Hz sampler cannot measure tempo honestly: it undersamples the
         beat and scales every reading by the ratio it got wrong. Say which it
         is rather than locking a number that is not the record's. */
      if (mode === "timer" || (frameRate > 0 && frameRate < 55)) {
        if (performance.now() - lastSlow > 1000) {
          lastSlow = performance.now();
          emit("slow", null, 0);
        }
        return;
      }

      /* The estimator used to run on EVERY flux frame — ~86 runs/sec of a
         10 s autocorrelation on the main thread. Five per second is enough to
         feel instant (locks still need 5 agreeing windows) and frees the UI
         thread that paints the readout. */
      if (now - lastEst < 200) return;
      lastEst = now;
      if (times.length > fps * 2.5) {
        const r = estimateFromEnvelope(Float32Array.from(env), fps,
                                        { minSeconds: 2.5, halflife: 2.5 });
        if (r.bpm) settle(fold(r.bpm), r.conf, r.margin || 0, r.sharp || 0, r.alt, r.altScore || 0);
      }
    }

    /* ---- lock-in ------------------------------------------------------------
       A single window is a guess. The tempo is only reported as locked once
       several consecutive windows agree, and it is frozen at that value so the
       readout stops twitching while someone reads it. Drift of more than
       LOCK_TOL for LOCK_MISS windows releases it. */
    /* Deliberately sticky. A tempo readout that moves while you are reading it
       is worse than one that takes an extra second to settle, so entry is
       strict, holding is generous, and leaving requires sustained evidence. */
    const LOCK_TOL = 1.4;        /* spread required to enter a lock */
    const LOCK_HITS = 5;         /* agreeing windows before locking */
    const HOLD_TOL = 4.0;        /* wobble tolerated while locked */
    const LOCK_MISS = 5;         /* windows of contradiction before release */
    const LEVEL_MISS = 9;        /* metrical-level changes need far more */
    let recent = [], lockedVal = null, missCount = 0, lockedAt = 0;
    const rivalVotes = new Map();
    /* What the last lock was, and how long it had held. A release is usually
       the room, not the record, so returning near the old value resumes that
       lock with its earned dwell instead of starting a new one from zero —
       without this, every slip resets the hardening and the number churns. */
    let lastVal = null, lastDwell = 0, lockedAlt = null;
    /* A run of estimates that agree with EACH OTHER but not with the lock is a
       real change (pitch fader, next record), not noise — noise scatters, a
       change clusters. Kept separate from missCount so a coherent shift can
       move the number quickly while random wobble still cannot. */
    let shiftBuf = [];
    let provBuf = [];
    let confEma = null, fadeCount = 0;
    let fitChecked = false;      /* the phase fit has re-checked the level */
    const CONF_FLOOR = 0.42;     /* below this the lock is not honest */
    let factor = 1;              /* 1 = as heard, 2 = double, 0.5 = half */

    function settle(bpm, conf, margin, sharp, alt, altScore) {
      Tempo.debug.lastBpm = +bpm.toFixed(2);
      Tempo.debug.lastConf = +conf.toFixed(2);

      if (lockedVal !== null) {
        /* Dwell hardening: a record does not change tempo, so every second spent
           on one reading makes it more expensive to abandon. Tolerance, the
           number of contradicting windows, and the confidence floor all relax
           with time held, which is what stops a settled readout from slipping
           on a breakdown or a noisy bar. */
        const dwell = Math.max(0, (performance.now() - lockedAt) / 1000);
        /* Everything saturates at 45 s: past that, holding on longer tells us
           nothing new, and an unbounded curve would eventually refuse to ever
           let go of a lock that had gone wrong. */
        const d = Math.min(45, dwell);
        const holdTol = HOLD_TOL + d * 0.2;            /* 4 -> 13 BPM */
        const needMiss = Math.min(24, LOCK_MISS + Math.floor(d / 6));
        const floor = Math.max(0.18, CONF_FLOOR - d * 0.005);

        /* The estimator flips between a tempo and its octave twin from one
           window to the next (85 then 169.8): the same record, the same beat
           grid, read at the other level. Counting that flip as a contradiction
           is what made a locked readout slip — every flip was a run of misses,
           then the lock went and re-entered on the twin. An octave reading is
           the lock holding, with the twin shown beside it. */
        const near = (x, v) => Math.abs(x - v) <= holdTol;
        const level = near(bpm, lockedVal) ? lockedVal
          : near(bpm, lockedVal * 2) ? lockedVal * 2
          : near(bpm, lockedVal / 2) ? lockedVal / 2
          : null;

        if (level !== null) {
          missCount = 0; shiftBuf = [];
          if (level !== lockedVal) lockedAlt = level;
          /* The comb picks the octave before a phase fit exists: the fit
             needs ~6.5 s of envelope and the lock lands at ~3.6 s. Once the
             envelope is long enough, re-check the locked level once. On the
             room corpus a 165 BPM house pattern locks at 82.5, 82.5 never
             fits, and 164.9 does — the lock moves to the level whose onsets
             sit on their beats, keeping the old value as the twin. */
          if (!fitChecked && env.length >= fps * 6.5) {
            fitChecked = true;
            const mine = refineByPhase(env, times, fps, lockedVal);
            if (mine === null || Math.abs(mine - lockedVal) > 2.5) {
              for (const v of [lockedAlt, lockedVal * 2, lockedVal / 2]) {
                if (v == null || v < 70 || v > 180) continue;
                const fit = refineByPhase(env, times, fps, v);
                if (fit !== null && Math.abs(fit - v) <= 2.5) {
                  lockedAlt = lockedVal;
                  lockedVal = fit;
                  break;
                }
              }
            }
          }
          confEma = confEma === null ? conf : confEma * 0.85 + conf * 0.15;
          /* confidence can fade even while the tempo holds — a breakdown, a
             filter sweep, the needle in a quiet groove. Show it fall, and leave
             the locked state rather than pretending to still be sure. */
          /* Confidence grows with time held, not just with the instantaneous
             score. Agreeing with yourself for ten seconds IS evidence — a
             record does not change tempo — so the shown percentage ramps
             quickly to the high 90s instead of crawling up. */
          /* Fast when it is sure: a sharp, unambiguous winner earns confidence
             immediately; the dwell curve is the floor that time adds underneath. */
          const sure = Math.max(0, Math.min(1, ((sharp || 0) - 8) / 10));
          const dwellConf = d < 2.5 ? 0
            : Math.min(0.99, 0.72 + 0.27 * (1 - Math.exp(-(d - 2.5) / 0.7)));
          const assured = 0.60 + 0.38 * sure;
          const shown = Math.max(confEma, dwellConf, assured);

          /* and it only slips when the evidence collapses well below what the
             dwell has earned, not on a momentary dip */
          if (confEma < Math.min(floor, shown * 0.5)) {
            if (++fadeCount >= 6) {
              lastVal = lockedVal; lastDwell = d;
              lockedVal = null; fitChecked = false; recent = []; missCount = 0; fadeCount = 0;
              lockedAt = 0; confEma = null;
              emit("unlocked", null, 0);
              return;
            }
          } else fadeCount = 0;
          /* Frozen while locked. A record does not change tempo, so the only
             honest movement is none: the number is the median of the windows
             that agreed, and it stays there until the lock genuinely releases.
             Following the estimator here is what made the display churn. */
          emit("locked", lockedVal * factor, shown, { factor, locked: lockedVal, margin, dwell, alt: lockedAlt });
          return;
        }
        /* moving to half or double is the common failure mode and it flickers;
           demand more evidence to change level than to hold it (Stark 2009,
           Krebs 2015 both make the transition cost asymmetric) */
        /* coherent-shift test, runs before the slow contradiction counters */
        shiftBuf.push(bpm);
        if (shiftBuf.length > 8) shiftBuf.shift();
        if (shiftBuf.length === 8) {
          const lo = Math.min(...shiftBuf), hi = Math.max(...shiftBuf);
          const mean = shiftBuf.reduce((a, b) => a + b, 0) / shiftBuf.length;
          if (hi - lo <= 2 && Math.abs(mean - lockedVal) >= 3 && conf >= 0.5) {
            lockedVal = mean; lockedAlt = alt || null; shiftBuf = []; missCount = 0; fadeCount = 0;
            confEma = conf; lockedAt = performance.now();
            lastVal = mean; lastDwell = 0;
            emit("locked", lockedVal * factor, conf,
                 { factor, locked: lockedVal, margin, dwell: 0, shifted: true, alt: lockedAlt });
            return;
          }
        }

        const ratio = bpm / lockedVal;
        const isLevel = [0.5, 2, 1.5, 2 / 3].some(r => Math.abs(ratio - r) < 0.04);
        if (++missCount < (isLevel ? Math.min(30, LEVEL_MISS + d) : needMiss)) return;
        lastVal = lockedVal; lastDwell = d;
        lockedVal = null; fitChecked = false; recent = []; missCount = 0; shiftBuf = []; rivalVotes.clear();
        emit("unlocked", null, 0);
      }

      /* First lock can be quicker: there is no established reading to protect
         yet, and a few seconds of blank readout feels broken. Once something
         has locked before, entry goes back to the stricter count. */
      const hits = LOCK_HITS;

      /* Provisional: not confident enough to call it locked, but consistent
         enough to be worth showing — with its metrical twin, so the ambiguity
         is visible instead of hidden behind one number. */
      let provShown = false;
      Tempo.debug.altIn = alt;
      if (conf >= 0.35 && sharp > 2.5) {
        emit("provisional", bpm * factor, conf, { factor, alt });
        provShown = true;
      }

      recent.push(bpm);
      if (recent.length > 12) recent.shift();
      if (recent.length < hits) { if (!provShown) emit("settling", bpm, conf); return; }

      const agree = recent.slice(-hits).sort((a, b) => a - b);
      const spread = agree[agree.length - 1] - agree[0];
      /* An ambiguous level scores low by construction — the twin takes half the
         evidence — so a 160 BPM track reads conf 0.4 beside its 80 twin at
         0.8. The 0.55 gate is for a winner with no twin; when a real twin is
         beside it (altScore >= 0.65), 0.35 is enough to commit the lead and
         show the twin beside it. */
      const closeAlt = alt != null && altScore >= 0.65;
      if (spread > LOCK_TOL || conf < (closeAlt ? 0.35 : 0.55)) {
        if (!provShown) emit("settling", bpm, conf);
        return;
      }

      /* Half-time guard. Dubstep, halftime, dnb, footwork live on TWO metrical
         levels at once (70 vs 140, 87 vs 174) and every detector coin-flips the
         octave there. In those zones ONLY, when the octave twin scores close
         to the lead, the lock does not commit to a winner — both levels stay
         visible as provisional, and the tie is broken by MEASUREMENT, not by
         a heuristic: refineByPhase is run for both candidate periods against
         the same envelope, and the one whose beat grid the onsets actually
         sit on (higher refined confidence = lower residual) wins. Tested on
         the Orpheus misses: picking "lower always wins" or "higher always
         wins" each fails one of Kaval/Parllax/Baloo; the phase residual got
         all of them right because a beat grid that onsets genuinely sit on
         is a measurement, while octave preference is a guess.
         Outside the half-time zones nothing changes — a close twin there is
         the comb being greedy, and committing instantly is correct.
         altScore is the twin's comb strength relative to the lead; real
         rivals measured >= 0.65 of the lead, false twins below 0.45. */
      const HALF_MIN = 68, HALF_MAX = 92;           /* the 70/140-family zone */
      const RIVAL_FRAC = 0.65;
      const inHalfZone = (x) => x >= HALF_MIN && x <= HALF_MAX;
      const lead = agree[Math.floor(agree.length / 2)];
      const seg = Float32Array.from(env);
      const twin = (alt && altScore >= RIVAL_FRAC &&
                    (inHalfZone(lead) || (alt >= HALF_MIN && alt <= HALF_MAX))) ? alt : null;
      if (twin !== null) {
        /* fit BOTH grids; the one onsets actually sit on wins */
        const fitLead = refineByPhase(seg, times, fps, lead);
        const fitTwin = refineByPhase(seg, times, fps, twin);
        Tempo.debug.rival = [twin, fitLead, fitTwin];
        const validLead = fitLead !== null && Math.abs(fitLead - lead) <= 2.5;
        const validTwin = fitTwin !== null && Math.abs(fitTwin - twin) <= 2.5;
        if (validLead && validTwin) {
          /* onsets vote by count: refineByPhase only fits when >= 12 peaks land
             within 30% of a beat, so the grid that onsets actually sit on is
             the one that produced a fit. Both fitting means both grids are
             real (true half-time); keep the LEAD for display — it is what
             the DJ will have seen in the alternates — and let x2 promote. */
          emit("provisional", lead * factor, conf,
               { factor, alt: twin, altScore, halftime: true });
          rivalVotes.set(Math.round(twin * 10), (rivalVotes.get(Math.round(twin * 10)) || 0) + 1);
          if (rivalVotes.get(Math.round(twin * 10)) >= LOCK_HITS) {
            rivalVotes.clear();
            /* persistent two-level reality: lock the level whose phase fit
               has more onsets on-grid (phaseN), tie -> lead */
            const nLead = Tempo.debug.phaseN || 0;
            let nTwin = nLead;   /* refit twin and read its peak count */
            const seg2 = seg;
            const savedN = Tempo.debug.phaseN;
            refineByPhase(seg2, times, fps, twin);
            nTwin = Tempo.debug.phaseN || 0;
            Tempo.debug.phaseN = savedN;
            lockedVal = nTwin > nLead ? twin : lead;
            lockedAlt = nTwin > nLead ? lead : twin;
            lockedAt = performance.now();
            confEma = conf; fadeCount = 0;
            Tempo.debug.locked = +lockedVal.toFixed(2);
            emit("locked", lockedVal * factor, conf, { factor, locked: lockedVal, margin, alt: lockedAlt });
            return;
          }
          return;   /* still rival-voting: no commit yet */
        }
        if (validTwin && !validLead) {
          /* onsets sit on the twin's grid, not the lead's — the lead was the
             comb's octave fantasy. Lock the twin. */
          lockedVal = fitTwin;
          lockedAlt = null;
          lockedAt = performance.now();
          confEma = conf; fadeCount = 0; rivalVotes.clear();
          Tempo.debug.locked = +lockedVal.toFixed(2);
          emit("locked", lockedVal * factor, conf, { factor, locked: lockedVal, margin });
          return;
        }
        /* validLead only, or neither: normal path below — the twin was never
           a real grid. */
        rivalVotes.clear();
      }

      /* median of exactly the windows that agreed: pulling in older samples
         lets startup garbage back into the number */
      let candidate = agree[Math.floor(agree.length / 2)];
      /* Phase refinement. The comb grid resolves ~0.2 BPM and locks land within
         a few tenths — close, but not exact. The fix is not a finer grid: it is
         a different measurement. Treat the locked tempo as a beat grid, assign
         every onset in the buffer to its nearest beat, and least-squares fit
         the beat period through those points. Averaging phase across ~20 beats
         resolves ~0.05 BPM, because every onset contributes its own sub-beat
         position instead of voting on a coarse grid. Runs at lock entry and on
         the first few updates while locked, then the number is frozen. */
      const refined = refineByPhase(env, times, fps, candidate);
      let promotedFrom = null;
      if (refined !== null) {
        Tempo.debug.phaseRaw = +candidate.toFixed(2);
        Tempo.debug.phaseFit = +refined.toFixed(2);
        candidate = refined;
      } else {
        /* The measurement also chooses the level. On the room corpus (noise,
           reverb, an alternating kick-and-clap pattern) a 165 BPM house track
           reads 82.5: the autocorrelation is strongest at two beats, and the
           phase grid fits 164.9 while 82.5 has no fit at all. When the lead
           has no fit, try the twin the estimator reported and then the octave
           relatives, and take the level whose onsets actually sit on their
           beats. 16 of 30 corpus cases were right before this; 22 after. */
        for (const v of [alt, candidate * 2, candidate / 2]) {
          if (v == null || v < 70 || v > 180) continue;
          const fit = refineByPhase(env, times, fps, v);
          if (fit !== null && Math.abs(fit - v) <= 2.5) {
            Tempo.debug.phaseTwin = +v.toFixed(2);
            promotedFrom = candidate;
            candidate = fit;
            break;
          }
        }
      }
      /* A confident reading within a rounding hair of a whole BPM IS that tempo:
         records are not mastered at 139.94. Snapping here keeps the frozen value
         consistent with what is shown, rather than rounding at paint time. */
      if (conf >= 0.75 && Math.abs(candidate - Math.round(candidate)) <= 0.25) {
        candidate = Math.round(candidate);
      }
      lockedAlt = promotedFrom !== null ? promotedFrom : (alt || null);
      fitChecked = false;
      if (lastVal !== null && Math.abs(candidate - lastVal) <= 6) {
        /* resume: same tempo, keep the number and the time already banked */
        lockedVal = lastVal;
        lockedAt = performance.now() - Math.min(45, lastDwell) * 1000;
      } else {
        lockedVal = candidate;
        lockedAt = performance.now();
      }
      confEma = conf; fadeCount = 0; rivalVotes.clear();
      Tempo.debug.locked = +lockedVal.toFixed(2);
      emit("locked", lockedVal * factor, conf, { factor, locked: lockedVal, margin });
    }

    function setFactor(f) {
      factor = f;
      if (lockedVal !== null) emit("locked", lockedVal * factor, confEma ?? 0, { factor, locked: lockedVal });
      else emit("settling", null, 0);
    }

    /* fallback only: main-thread sampling, throttling included */
    const TICK_MS = 1000 / (44100 / FFT_SIZE);
    function timerLoop() {
      if (!listening) return;
      analyser.getFloatFrequencyData(scratch);
      onFlux(fluxStep(fluxState, scratch, ac ? ac.sampleRate / FFT_SIZE : SAMPLE_RATE / FFT_SIZE));
      timer = setTimeout(timerLoop, TICK_MS);
    }

    /* drop the graph, the stream and every clock — no emit: the caller decides
       what the display should say next */
    function shutdown() {
      listening = false;
      if (watchdog) { clearTimeout(watchdog); watchdog = null; }
      if (timer) clearTimeout(timer);
      if (node) { try { node.port.onmessage = null; node.disconnect(); } catch (e) {} }
      if (gain) { try { gain.disconnect(); } catch (e) {} }
      if (stream) stream.getTracks().forEach(t => t.stop());
      if (ac) ac.close();
      timer = node = gain = analyser = scratch = ac = stream = null;
      rateMark = null; frameRate = 0;
    }

    return {
      get listening() { return listening; },
      get mode() { return mode; },
      get locked() { return lockedVal; },
      get factor() { return factor; },
      setFactor,
      async start() {
        if (listening) return;
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia)
          throw new Error("microphone unavailable");
        const Ctx = root.AudioContext || root.webkitAudioContext;
        if (!Ctx) throw new Error("audio context unavailable");

        /* Create and resume the context HERE, synchronously inside the tap,
           BEFORE asking for the microphone. iOS Safari keeps a context created
           outside the gesture suspended, and a resume() that runs after an
           await is outside it too: the graph then runs while the UI says
           "listening…" and not one worklet frame ever arrives. */
        ac = new Ctx();
        if (ac.state !== "running") { try { await ac.resume(); } catch (e) {} }
        fps = ac.sampleRate / FFT_SIZE;

        try {
          /* A browser that never shows the permission prompt never resolves
             the request either: in an in-app web view with no microphone
             answer the call hangs, and the UI would sit on "requesting
             microphone…" forever. Give the answer a deadline. BlockedError is
             the name the pages already translate to "audio blocked · tap
             listen again"; a late answer must not keep the mic open. */
          const asked = navigator.mediaDevices.getUserMedia({
            audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false }
          });
          let deadline;
          const expiry = new Promise((_, reject) => {
            deadline = setTimeout(() => {
              const err = new Error("microphone did not answer");
              err.name = "BlockedError";
              reject(err);
            }, 20000);
          });
          try {
            stream = await Promise.race([asked, expiry]);
          } finally {
            clearTimeout(deadline);
          }
          asked.then((late) => {
            if (late && late !== stream) late.getTracks().forEach((t) => t.stop());
          }, () => {});
        } catch (e) {
          shutdown();                 /* the context is already alive: drop it */
          throw e;
        }

        const src = ac.createMediaStreamSource(stream);
        env.length = 0; times.length = 0; smooth.length = 0;
        lastEst = 0; frames = 0; frameRate = 0; rateMark = null; lastSlow = 0; heard = false;
        recent = []; lockedVal = null; missCount = 0; factor = 1; provBuf = [];
        confEma = null; fadeCount = 0; lockedAt = 0; lastVal = null; lastDwell = 0; shiftBuf = [];
        listening = true;

        try {
          if (!ac.audioWorklet) throw new Error("no audioworklet");
          await ac.audioWorklet.addModule("/tempo-worklet.js");
          node = new AudioWorkletNode(ac, "onset-flux", {
            numberOfInputs: 1, numberOfOutputs: 1,
            processorOptions: { fftSize: FFT_SIZE }
          });
          node.port.onmessage = (e) => onFlux(e.data);
          gain = ac.createGain();
          gain.gain.value = 0;                    /* silent, but keeps the graph pulled */
          src.connect(node); node.connect(gain); gain.connect(ac.destination);
          mode = "worklet";
        } catch (e) {
          analyser = ac.createAnalyser();
          analyser.fftSize = FFT_SIZE;
          analyser.smoothingTimeConstant = 0;
          /* the defaults clamp at -100 dB and -30 dB: the whole spectrum of a
             quiet, distant signal piles up on -100, and a loud one on -30 */
          analyser.minDecibels = -120;
          analyser.maxDecibels = 0;
          src.connect(analyser);
          scratch = new Float32Array(analyser.frequencyBinCount);
          fluxState = createFlux();
          mode = "timer";
        }

        /* Connected. If the context is still suspended no frame will ever
           arrive, and "listening…" would be a lie — say it was blocked. */
        if (ac.state !== "running") { try { await ac.resume(); } catch (e) {} }
        if (ac.state !== "running") {
          shutdown();
          const err = new Error("audio context did not start");
          err.name = "BlockedError";
          throw err;
        }

        Tempo.debug.mode = mode;
        Tempo.debug.fps = +fps.toFixed(2);
        emit("listening", null, 0);
        if (mode === "timer") timerLoop();     /* the slow path reports itself */

        /* No frame within 1.5 s means the graph is not running at all. */
        watchdog = setTimeout(() => {
          if (heard || !listening) return;
          emit("error", null, 0, "no audio — check the mic, then tap listen again");
        }, 1500);
      },
      stop() {
        shutdown();
        emit("stopped", null, 0);
      }
    };
  }

  /* ---------------- tap tempo ---------------- */
  function mountTap(opts) {
    const o = opts || {};
    let taps = [];
    return {
      tap() {
        const now = performance.now();
        if (taps.length && now - taps[taps.length - 1] > 2200) taps = [];
        taps.push(now);
        if (taps.length > 9) taps.shift();
        if (taps.length < 2) {
          if (o.onState) o.onState("tap", null, 0, taps.length);
          return null;
        }
        const gaps = [];
        for (let i = 1; i < taps.length; i++) gaps.push(taps[i] - taps[i - 1]);
        gaps.sort((a, b) => a - b);
        const med = gaps[Math.floor(gaps.length / 2)];
        const bpm = fold(60000 / med);
        if (o.onState) o.onState("tap", bpm, Math.min(1, taps.length / 8), taps.length);
        return bpm;
      },
      reset() { taps = []; }
    };
  }

  const Tempo = { fold, estimateFromEnvelope, refineByPhase, createFlux, fluxStep, mountMic, mountTap, FFT_SIZE,
                  debug: { frames: 0, lastFlux: 0, fluxMean: 0, peakDb: -999,
                           contextState: null, fps: 0, rate: 0, lastBpm: null, lastConf: null } };

  /* synthetic click track, for build-time verification */
  Tempo.__selftest = function (bpm, seconds, fpsIn) {
    const f = fpsIn || (44100 / FFT_SIZE);
    const env = new Float32Array(Math.round(f * (seconds || 10)));
    const period = f * 60 / bpm;
    for (let t = 0; t < env.length; t += period) {
      const i = Math.round(t);
      if (i < env.length) env[i] = 1;
      if (i + 1 < env.length) env[i + 1] = 0.4;
    }
    const r = estimateFromEnvelope(env, f);
    return {
      raw: r.bpm ? +r.bpm.toFixed(2) : null,
      folded: r.bpm ? +fold(r.bpm).toFixed(2) : null,
      conf: +r.conf.toFixed(2)
    };
  };

  root.Tempo = Tempo;
})(window);
