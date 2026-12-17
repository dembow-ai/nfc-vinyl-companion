/* Onset-strength sampler that runs on the audio thread.
 *
 * The main thread cannot sample an AnalyserNode reliably: setTimeout/rAF are
 * throttled to ~14 Hz in a backgrounded or occluded window, and requestAnimation
 * Frame runs at the display rate, not the audio rate. Both wreck tempo accuracy
 * because the estimator needs to know exactly how many frames per second it is
 * looking at. An AudioWorklet is clocked by the audio device itself.
 *
 * Posts one number per 512-sample frame: the spectral flux that rises above
 * each bin's own running mean power, in dB, with the audio clock beside it —
 * the frame number is the only timestamp the estimator can trust, because
 * main-thread arrival times jitter.
 *
 * Distance. A phone across a room or a field hears a quiet, rolled-off,
 * reverberant record under room noise. A dB difference summed over all 256
 * bins is then mostly noise: every quiet bin wobbles about 3 dB a frame and
 * 250 quiet bins outvote the bass. Measuring each bin against its own running
 * mean, and counting only what rises clearly above it, leaves the beat and
 * drops the room. See TEMPO.md.
 */

class OnsetFlux extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const o = (options && options.processorOptions) || {};
    this.N = o.fftSize || 512;
    this.fps = (typeof sampleRate === "number" ? sampleRate : 44100) / this.N;
    this.ring = new Float32Array(this.N);
    this.fill = 0;
    this.frames = 0;               /* samples consumed: the audio clock */
    this.prev = new Float32Array(this.N / 2);   /* last gated excess, dB */
    this.noise = null;             /* per-bin running mean power */
    this.re = new Float32Array(this.N);
    this.im = new Float32Array(this.N);
    this.win = new Float32Array(this.N);
    for (let i = 0; i < this.N; i++)
      this.win[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / (this.N - 1));
    this.ready = false;
  }

  fft() {
    const re = this.re, im = this.im, n = this.N;
    for (let i = 1, j = 0; i < n; i++) {
      let bit = n >> 1;
      for (; j & bit; bit >>= 1) j ^= bit;
      j ^= bit;
      if (i < j) {
        let t = re[i]; re[i] = re[j]; re[j] = t;
        t = im[i]; im[i] = im[j]; im[j] = t;
      }
    }
    for (let len = 2; len <= n; len <<= 1) {
      const ang = -2 * Math.PI / len;
      const wr = Math.cos(ang), wi = Math.sin(ang);
      for (let i = 0; i < n; i += len) {
        let cr = 1, ci = 0;
        for (let k = 0; k < len / 2; k++) {
          const ur = re[i + k], ui = im[i + k];
          const xr = re[i + k + len / 2], xi = im[i + k + len / 2];
          const vr = xr * cr - xi * ci;
          const vi = xr * ci + xi * cr;
          re[i + k] = ur + vr; im[i + k] = ui + vi;
          re[i + k + len / 2] = ur - vr; im[i + k + len / 2] = ui - vi;
          const ncr = cr * wr - ci * wi;
          ci = cr * wi + ci * wr; cr = ncr;
        }
      }
    }
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input.length) return true;
    const ch = input[0];

    for (let s = 0; s < ch.length; s++) {
      this.ring[this.fill++] = ch[s];
      if (this.fill === this.N) {
        const re = this.re, im = this.im;
        for (let i = 0; i < this.N; i++) { re[i] = this.ring[i] * this.win[i]; im[i] = 0; }
        this.fft();

        let flux = 0;
        const half = this.N / 2;
        /* max-filter across ±1 bin (Böck's SuperFlux, µ=2): vibrato and
           release tails smear a hit across neighbours, and the max suppresses
           those spurious onsets before they reach the estimator */
        const mag = this.mag || (this.mag = new Float32Array(half));
        const noise = this.noise || (this.noise = new Float32Array(half));
        /* the DC bin is never part of the flux (k starts at 1), but an unset
           slot reads as a stale -160 the first time anything looks at it */
        mag[0] = Math.sqrt(re[0] * re[0] + im[0] * im[0]);
        for (let k = 1; k < half; k++) {
          const c = Math.sqrt(re[k] * re[k] + im[k] * im[k]);
          mag[k] = c;
        }
        /* The onset is what rises above the bin's own running mean power
           (4 s): gate at 3x that mean (4.8 dB) and count the excess in dB.
           Only ~5% of a noise bin's frames clear the gate, each by a fraction
           of a dB; a beat clears it by the whole transient. Both the mean and
           the flux are ratios, so a quiet, distant signal reads the same as a
           loud one. */
        const a = 1 / (this.fps * 4);
        for (let k = 1; k < half; k++) {
          const l = mag[k - 1] || 0, b = mag[k], r = mag[k + 1] || 0;
          const sm = l > b ? (l > r ? l : r) : (b > r ? b : r);
          const p = sm * sm;
          if (!this.ready) noise[k] = p;
          else noise[k] += (p - noise[k]) * a;
          const g = noise[k] * 3 + 1e-30;
          const v = p > g ? 10 * Math.log10(p / g) : 0;
          const d = v - this.prev[k];
          if (d > 0) flux += d;
          this.prev[k] = v;
        }
        this.ready = true;

        /* Onset emphasis: the flux leaves as its cube. Reverb and distance
           smear one hit over ~13 frames, and the comb's peak is then diluted
           by the ridge around it (sharp 1-2, conf 0.2, no lock). Cubing
           rewards the frame where the whole band hits together and drops the
           tail: sharp 6-10, conf 0.5-0.7 on the same signal, while the near
           case is unchanged. Conf is still a ratio, so noise alone stays under
           the 0.55 lock gate (conf 0.48 on the check's noise control). */
        const out = flux / half;
        this.port.postMessage({ flux: out * out * out, frame: this.frames });
        this.frames += this.N;
        this.fill = 0;
      }
    }
    return true;
  }
}

registerProcessor("onset-flux", OnsetFlux);
