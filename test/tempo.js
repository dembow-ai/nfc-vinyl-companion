/* Tempo from a microphone — shared by /bpm/ and every sleeve page.
 *
 * Autocorrelation on an onset envelope, not on raw audio: flux peaks carry
 * tempo and survive a noisy room where waveform periodicity does not.
 *
 * Usage:
 *   Tempo.mountMic(el, {onBpm, onState})   -> {start, stop, listening}
 *   Tempo.mountTap(el, {onBpm, onState})   -> {reset}
 *   Tempo.fold(bpm) / Tempo.estimateFromEnvelope(env, fps)
 */
(function (root) {
  "use strict";

  function fold(bpm) {
    if (!bpm || !isFinite(bpm)) return null;
    let b = bpm;
    while (b < 70) b *= 2;
    while (b > 180) b /= 2;
    return b;
  }

  function estimateFromEnvelope(env, fps) {
    const n = env.length;
    if (n < fps * 3) return { bpm: null, conf: 0 };
    const mean = env.reduce((a, b) => a + b, 0) / n;
    const x = env.map(v => v - mean);
    const zero = x.reduce((a, v) => a + v * v, 0);
    if (!zero) return { bpm: null, conf: 0 };

    const minLag = Math.max(2, Math.floor(fps * 60 / 180));
    const maxLag = Math.min(n - 1, Math.ceil(fps * 60 / 70));
    const at = l => {
      if (l < 1 || l >= n) return 0;
      let s = 0;
      for (let i = 0; i < n - l; i++) s += x[i] * x[i + l];
      return s / (n - l);
    };

    let best = 0, bestLag = 0;
    for (let lag = minLag; lag <= maxLag; lag++) {
      const s = at(lag);
      if (s > best) { best = s; bestLag = lag; }
    }
    if (!bestLag) return { bpm: null, conf: 0 };

    /* A doubled period correlates almost as well as the true one, so
       half-tempo wins by default. If a shorter lag explains most of that
       correlation, the shorter lag is the beat. */
    for (const div of [2, 3]) {
      const base = bestLag / div;
      let cand = 0, cs = 0;
      for (const off of [-1, 0, 1]) {
        const l = Math.round(base) + off;
        if (l < minLag) continue;
        const sc = at(l);
        if (sc > cs) { cs = sc; cand = l; }
      }
      if (cand && cs > best * 0.68) { bestLag = cand; best = cs; break; }
    }

    const y0 = at(bestLag - 1), y1 = best, y2 = at(bestLag + 1);
    const den = y0 - 2 * y1 + y2;
    const delta = den ? 0.5 * (y0 - y2) / den : 0;
    const lag = bestLag + Math.max(-0.5, Math.min(0.5, delta));
    return {
      bpm: 60 * fps / lag,
      conf: Math.max(0, Math.min(1, best / (zero / n)))
    };
  }

  /* ---------------- microphone ---------------- */
  function mountMic(opts) {
    const o = opts || {};
    let ac = null, analyser = null, stream = null, raf = null;
    let lastMag = null, fps = 0, listening = false, lastTick = 0;
    const flux = [], smooth = [];
    const FFT = 2048;
    const buf = new Float32Array(FFT);

    function emit(state, bpm, conf) {
      if (o.onState) o.onState(state, bpm, conf);
    }

    function loop() {
      if (!listening) return;
      analyser.getFloatFrequencyData(buf);
      let f = 0;
      for (let i = 1; i < buf.length; i++) {
        const m = Math.pow(10, buf[i] / 20);
        const d = m - lastMag[i];
        if (d > 0) f += d;
        lastMag[i] = m;
      }
      flux.push(f);
      const maxFrames = Math.round(fps * 8);
      if (flux.length > maxFrames) flux.shift();

      if (flux.length > fps * 4) {
        const r = estimateFromEnvelope(flux, fps);
        if (r.bpm) {
          const folded = fold(r.bpm);
          smooth.push(folded);
          if (smooth.length > 7) smooth.shift();
          const sorted = smooth.slice().sort((a, b) => a - b);
          const med = sorted[Math.floor(sorted.length / 2)];
          emit(r.conf > 0.35 ? "locked" : "weak", med, r.conf);
        }
      }
      raf = requestAnimationFrame(loop);
    }

    return {
      get listening() { return listening; },
      async start() {
        if (listening) return;
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia)
          throw new Error("microphone unavailable");
        stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false }
        });
        ac = new (root.AudioContext || root.webkitAudioContext)();
        const src = ac.createMediaStreamSource(stream);
        analyser = ac.createAnalyser();
        analyser.fftSize = FFT;
        analyser.smoothingTimeConstant = 0;
        src.connect(analyser);
        lastMag = new Float32Array(analyser.frequencyBinCount);
        fps = ac.sampleRate / FFT;
        flux.length = 0; smooth.length = 0;
        listening = true;
        emit("listening", null, 0);
        loop();
      },
      stop() {
        listening = false;
        if (raf) cancelAnimationFrame(raf);
        if (stream) stream.getTracks().forEach(t => t.stop());
        if (ac) ac.close();
        raf = ac = stream = analyser = null;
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

  const Tempo = { fold, estimateFromEnvelope, mountMic, mountTap };

  /* self-test against a synthetic click track — used by the build to verify */
  Tempo.__selftest = function (bpm, seconds) {
    const f = 48, env = new Array(Math.round(f * (seconds || 8))).fill(0);
    const period = f * 60 / bpm;
    for (let t = 0; t < env.length; t += period) {
      const i = Math.round(t);
      if (i < env.length) env[i] = 1;
      if (i + 1 < env.length) env[i + 1] = 0.45;
    }
    const r = estimateFromEnvelope(env, f);
    return {
      raw: r.bpm ? +r.bpm.toFixed(1) : null,
      folded: r.bpm ? +fold(r.bpm).toFixed(1) : null,
      conf: +r.conf.toFixed(2)
    };
  };

  root.Tempo = Tempo;
})(window);
