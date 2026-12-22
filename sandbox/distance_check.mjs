/* Distance check: does the estimator read the tempo of a track heard from
 * across a room — rolled off, reverberant, quiet, under room noise — with the
 * old absolute dB flux, and with the gated flux in static/tempo-worklet.js?
 *
 *   node sandbox/distance_check.mjs
 *
 * The signal is synthetic (kick, bass note, off-beat hat, 2/4 clap), so this
 * is a mechanism check, not a substitute for the real recordings in
 * test/lock_suite.py. It asks one question: does the gate carry the beat
 * through noise and level loss where the old flux lost it?
 */
import { readFileSync } from "node:fs";
import vm from "node:vm";

const SR = 44100, N = 512, HALF = N / 2;

function rng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
    return s / 2147483648 - 1;
  };
}

function fft(re, im) {
  const n = re.length;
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
    const ang = -2 * Math.PI / len, wr = Math.cos(ang), wi = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let cr = 1, ci = 0;
      for (let k = 0; k < len / 2; k++) {
        const ur = re[i + k], ui = im[i + k];
        const xr = re[i + k + len / 2], xi = im[i + k + len / 2];
        const vr = xr * cr - xi * ci, vi = xr * ci + xi * cr;
        re[i + k] = ur + vr; im[i + k] = ui + vi;
        re[i + k + len / 2] = ur - vr; im[i + k + len / 2] = ui - vi;
        const ncr = cr * wr - ci * wi;
        ci = cr * wi + ci * wr; cr = ncr;
      }
    }
  }
}

function synthTrack(bpm, secs) {
  const n = Math.round(SR * secs), x = new Float32Array(n), rnd = rng(1);
  const beat = 60 / bpm;
  for (let b = 0; b * beat < secs; b++) {
    const t0 = b * beat, i0 = Math.round(t0 * SR);
    for (let k = 0; k < SR * 0.22 && i0 + k < n; k++) {          /* kick */
      const t = k / SR;
      x[i0 + k] += Math.exp(-t / 0.07) *
        (0.95 * Math.sin(2 * Math.PI * 55 * t) + 0.45 * Math.sin(2 * Math.PI * 150 * t));
    }
    for (let k = 0; k < SR * beat * 0.8 && i0 + k < n; k++) {     /* bass note */
      const t = k / SR;
      x[i0 + k] += 0.28 * Math.exp(-t / (beat * 0.5)) * Math.sin(2 * Math.PI * 73 * t);
    }
    const h0 = Math.round((t0 + beat / 2) * SR);                  /* off-beat hat */
    for (let k = 0; k < SR * 0.05 && h0 + k < n; k++)
      x[h0 + k] += 0.30 * Math.exp(-k / (SR * 0.012)) * rnd();
    if (b % 2 === 1) {                                            /* clap on 2 and 4 */
      for (let k = 0; k < SR * 0.12 && i0 + k < n; k++)
        x[i0 + k] += 0.30 * Math.exp(-k / (SR * 0.035)) * rnd();
    }
  }
  return x;
}

function atDistance(x, o) {
  const n = x.length, lp = new Float32Array(n), wet = new Float32Array(n);
  const c = 1 - Math.exp(-2 * Math.PI * (o.lp || 1800) / SR);
  let y = 0;
  for (let i = 0; i < n; i++) { y += (x[i] - y) * c; lp[i] = y; }
  const taps = [[0.021, 0.42], [0.043, 0.28], [0.077, 0.18], [0.118, 0.10]];
  for (let i = 0; i < n; i++) {
    let v = lp[i];
    for (const [d, g] of taps) {
      const j = i - Math.round(d * SR);
      if (j >= 0) v += g * lp[j];
    }
    wet[i] = v * o.gain;
  }
  const rnd = rng(99), cn = 1 - Math.exp(-2 * Math.PI * 1200 / SR);
  const noise = new Float32Array(n);
  let z = 0, nr = 0;
  for (let i = 0; i < n; i++) { z += (rnd() - z) * cn; noise[i] = z; nr += z * z; }
  nr = Math.sqrt(nr / n) || 1;
  let m = 0;
  for (let i = 0; i < n; i++) m += wet[i] * wet[i];
  m = Math.sqrt(m / n) || 1;
  const amp = m / Math.pow(10, o.snr / 20) / nr;
  for (let i = 0; i < n; i++) wet[i] += noise[i] * amp;
  return wet;
}

/* the flux as it was: positive dB differences summed over every bin */
function oldFlux(samples) {
  const win = new Float32Array(N), re = new Float32Array(N), im = new Float32Array(N);
  const prev = new Float32Array(HALF), mag = new Float32Array(HALF);
  for (let i = 0; i < N; i++) win[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / (N - 1));
  const env = [];
  let frames = 0;
  for (let off = 0; off + N <= samples.length; off += N) {
    for (let i = 0; i < N; i++) { re[i] = samples[off + i] * win[i]; im[i] = 0; }
    fft(re, im);
    for (let k = 0; k < HALF; k++) mag[k] = Math.sqrt(re[k] * re[k] + im[k] * im[k]);
    let flux = 0;
    for (let k = 1; k < HALF; k++) {
      const a = mag[k - 1] || 0, b = mag[k], c = mag[k + 1] || 0;
      const sm = a > b ? (a > c ? a : c) : (b > c ? b : c);
      const db = 20 * Math.log10(sm + 1e-9), v = isFinite(db) ? db : -160;
      const d = v - prev[k];
      if (d > 0) flux += d;
      prev[k] = v;
    }
    env.push({ flux: flux / HALF, frame: frames });
    frames += N;
  }
  return env;
}

function newFlux(samples) {
  let Cls = null, sink = null;
  const ctx = {
    sampleRate: SR,
    AudioWorkletProcessor: function () { this.port = { postMessage: (m) => sink.push(m) }; },
    registerProcessor: (_name, C) => { Cls = C; },
  };
  vm.runInNewContext(
    readFileSync(new URL("../static/tempo-worklet.js", import.meta.url), "utf8"), ctx);
  const proc = new Cls({ processorOptions: { fftSize: N } });
  sink = [];
  for (let i = 0; i < samples.length; i += 128)
    proc.process([[samples.subarray(i, Math.min(i + 128, samples.length))]]);
  return sink;
}

function loadTempo() {
  const ctx = { performance, console, isFinite, Math, Float32Array, Array, Set, Map, Object };
  vm.createContext(ctx);
  ctx.window = ctx;
  vm.runInContext(
    readFileSync(new URL("../static/tempo.js", import.meta.url), "utf8"), ctx);
  return ctx.Tempo;
}

/* the live cadence: every 0.2 s, estimate on the last 10 s with recency weight */
function readings(Tempo, env, fps) {
  const every = Math.round(fps * 0.2), win = Math.round(fps * 10);
  const out = [];
  for (let end = Math.round(fps * 2.6); end <= env.length; end += every) {
    const buf = env.slice(Math.max(0, end - win), end).map((e) => e.flux);
    const r = Tempo.estimateFromEnvelope(Float32Array.from(buf), fps,
      { minSeconds: 2.5, halflife: 2.5 });
    if (r.bpm) out.push({ t: end / fps, bpm: Tempo.fold(r.bpm), conf: r.conf,
                           sharp: r.sharp || 0, margin: r.margin || 0,
                           alt: r.alt, altScore: r.altScore || 0 });
  }
  return out;
}

/* how many windows the lock rule in settle() would fire on: 5 in a row within
   LOCK_TOL (1.4 BPM), at conf >= 0.55 — or 0.35 when a real twin is shown */
function locks(rs) {
  let n = 0;
  for (let i = 4; i < rs.length; i++) {
    const r = rs[i];
    const closeAlt = r.alt != null && (r.altScore || 0) >= 0.65;
    if (r.conf < (closeAlt ? 0.35 : 0.55)) continue;
    const w = rs.slice(i - 4, i + 1).map((x) => x.bpm);
    if (Math.max(...w) - Math.min(...w) <= 1.4) n++;
  }
  return n;
}

function score(rs, truth) {
  if (!rs.length) return "no estimate";
  const late = rs.filter((r) => r.t >= 5);
  if (!late.length) return "no estimate";
  const vals = late.map((r) => r.bpm).sort((a, b) => a - b);
  const med = vals[Math.floor(vals.length / 2)];
  const near = late.filter((r) => Math.abs(r.bpm - truth) < 1.5).length / late.length;
  const conf = late.reduce((a, r) => a + r.conf, 0) / late.length;
  const sharp = late.reduce((a, r) => a + r.sharp, 0) / late.length;
  return `${med.toFixed(1).padStart(6)} ${String(Math.round(near * 100)).padStart(3)}% ` +
         `${conf.toFixed(2)} ${sharp.toFixed(1).padStart(4)} ${String(locks(rs)).padStart(3)}`;
}

const SECS = 20;
const CASES = [
  ["near 120",            120, { lp: 20000, gain: 1,    snr: 40 }],
  ["room 120",            120, { lp: 4000,  gain: 0.05, snr: 18 }],
  ["far 120",             120, { lp: 2500,  gain: 0.02, snr: 10 }],
  ["outdoor 120",         120, { lp: 1800,  gain: 0.008, snr: 6 }],
  ["outdoor 85",           85, { lp: 1800,  gain: 0.008, snr: 6 }],
  ["outdoor 105",         105, { lp: 1800,  gain: 0.008, snr: 6 }],
  ["outdoor 126",         126, { lp: 1800,  gain: 0.008, snr: 6 }],
  ["outdoor 140",         140, { lp: 1800,  gain: 0.008, snr: 6 }],
];

/* The worklet now cubes the gated flux (onset emphasis); one variant left so
   the table reads old dB flux against the new well. */
const VARIANTS = { new: (a) => a };
const withFlux = (env, a) => env.map((e, i) => ({ flux: a[i], frame: e.frame }));

const Tempo = loadTempo();
const fps = SR / N;
const hdr = "case        truth | " +
  ["old", ...Object.keys(VARIANTS)].map((k) => `${k.padEnd(21)}`).join(" | ");
console.log(hdr);
console.log("                    | " +
  ["old", ...Object.keys(VARIANTS)].map(() => "   med  near conf   sh  lk").join(" | "));
console.log("-".repeat(hdr.length));
for (const [name, bpm, o] of CASES) {
  const sig = atDistance(synthTrack(bpm, SECS), o);
  const eo = oldFlux(sig), en = newFlux(sig);
  const a = en.map((e) => e.flux);
  const parts = [score(readings(Tempo, eo, fps), bpm)];
  for (const fn of Object.values(VARIANTS))
    parts.push(score(readings(Tempo, withFlux(en, fn(a)), fps), bpm));
  console.log(`${name.padEnd(11)} ${String(bpm).padStart(5)} | ` + parts.join(" | "));
}

/* noise only: no beat to find — neither should agree on a number */
{
  const n = Math.round(SR * SECS), rnd = rng(5), sig = new Float32Array(n);
  const c = 1 - Math.exp(-2 * Math.PI * 1200 / SR);
  let z = 0;
  for (let i = 0; i < n; i++) { z += (rnd() - z) * c; sig[i] = z; }
  const en = newFlux(sig), a = en.map((e) => e.flux);
  const share = (rs) => {
    if (rs.length < 5) return 0;
    const vals = rs.slice(-20).map((r) => r.bpm).sort((x, y) => x - y);
    const med = vals[Math.floor(vals.length / 2)];
    return rs.slice(-20).filter((r) => Math.abs(r.bpm - med) < 1.5).length / Math.min(20, rs.length);
  };
  const parts = [];
  for (const fn of Object.values(VARIANTS)) {
    const rs = readings(Tempo, withFlux(en, fn(a)), fps);
    const vals = rs.slice(-20).map((r) => r.bpm.toFixed(0));
    const conf = rs.slice(-20).reduce((s, r) => s + r.conf, 0) / Math.min(20, rs.length);
    parts.push(`${(share(rs) * 100).toFixed(0)}% ${new Set(vals).size} vals ` +
               `conf ${conf.toFixed(2)} lk ${locks(rs)}`);
  }
  console.log(`noise only      — | ` + parts.join(" | "));
}
