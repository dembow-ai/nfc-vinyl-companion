/* Corpus check: the estimator's reading across styles and rooms, through the
 * real worklet flux and the real estimator (static/tempo.js).
 *
 *   node sandbox/corpus_check.mjs
 *
 * Six drum patterns (house, breakbeat, tresillo, swing, half-time, sparse) at
 * five tempos, heard near (no change) and far (2.5 kHz roll-off, 10 dB SNR,
 * room noise). The signal is synthetic — a mechanism check, not a substitute
 * for the reference recordings in test/lock_suite.py. It answers two
 * questions per case: does the estimate land on the tempo it was built at,
 * and does the lock rule in settle() fire on it?
 */
import { readFileSync } from "node:fs";
import vm from "node:vm";

const SR = 44100, N = 512, HALF = N / 2, FPS = SR / N;
const SECS = 10;

function rng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
    return s / 2147483648 - 1;
  };
}

/* [kind, beat in the 4-beat bar, amplitude] — k kick, s snare/clap, h hat */
const STYLES = {
  house:     [["k",0,1],["k",1,1],["k",2,1],["k",3,1],["s",1,.8],["s",3,.8],
              ["h",.5,.35],["h",1.5,.35],["h",2.5,.35],["h",3.5,.35]],
  breakbeat: [["k",0,1],["k",1.75,.6],["k",2.5,.9],["s",1,.85],["s",3,.85],
              ["s",3.5,.35],["h",.5,.3],["h",1.5,.3],["h",2,.3],["h",3,.3]],
  tresillo:  [["k",0,1],["k",1.5,.9],["k",3,1],["h",.5,.35],["h",1,.35],
              ["h",2,.35],["h",2.5,.35],["h",3.5,.35]],
  swing:     [["k",0,1],["k",2,1],["s",1,.8],["s",3,.8],["h",.67,.4],
              ["h",1.67,.3],["h",2.67,.4],["h",3.67,.3]],
  halftime:  [["k",0,1],["k",2.75,.7],["s",2,1],["h",.5,.35],["h",1,.35],
              ["h",1.5,.35],["h",2.5,.35],["h",3,.35],["h",3.5,.35]],
  sparse:    [["k",0,1],["k",2,.9],["s",1,1],["s",3,1]],
  /* UK garage 2-step: kick on 1 and 3, clap on 2 and 4, shuffled hats */
  ukg:       [["k",0,1],["k",2,1],["s",1,.85],["s",3,.85],["h",.55,.4],
              ["h",1.55,.3],["h",2.55,.4],["h",3.55,.3],["h",.75,.2],["h",1.75,.2]],
  /* 2-step dnb: straight kick and snare at 174 */
  "2-step":  [["k",0,1],["k",2,1],["s",1,.9],["s",3,.9],["h",.5,.3],["h",1.5,.3],
              ["h",2.5,.3],["h",3.5,.3]],
};

function synth(style, bpm, secs) {
  const n = Math.round(SR * secs), x = new Float32Array(n), rnd = rng(7 + bpm);
  const beat = 60 / bpm, hits = STYLES[style];
  for (let bar = 0; bar * 4 * beat < secs; bar++) {
    for (const [kind, b, a] of hits) {
      const t0 = (bar * 4 + b) * beat + (rnd() + 1) * 0.001;
      const i0 = Math.round(t0 * SR);
      if (kind === "k") {
        for (let k = 0; k < SR * 0.22 && i0 + k < n; k++) {
          const t = k / SR;
          x[i0 + k] += a * Math.exp(-t / 0.07) *
            (0.95 * Math.sin(2 * Math.PI * 55 * t) + 0.45 * Math.sin(2 * Math.PI * 150 * t));
        }
        for (let k = 0; k < SR * beat * 0.8 && i0 + k < n; k++) {  /* bass note */
          const t = k / SR;
          x[i0 + k] += 0.25 * Math.exp(-t / (beat * 0.5)) * Math.sin(2 * Math.PI * 73 * t);
        }
      } else if (kind === "s") {
        const r2 = rng(13 + i0);
        for (let k = 0; k < SR * 0.12 && i0 + k < n; k++)
          x[i0 + k] += a * 0.5 * Math.exp(-(k / SR) / 0.045) * r2();
      } else {
        const r2 = rng(29 + i0);
        for (let k = 0; k < SR * 0.04 && i0 + k < n; k++)
          x[i0 + k] += a * Math.exp(-k / (SR * 0.01)) * r2();
      }
    }
  }
  return x;
}

/* the far room: rolled-off, reverberant, quiet, under room noise */
function atDistance(x, o) {
  const n = x.length, lp = new Float32Array(n), wet = new Float32Array(n);
  const c = 1 - Math.exp(-2 * Math.PI * (o.lp || 2500) / SR);
  let y = 0;
  for (let i = 0; i < n; i++) { y += (x[i] - y) * c; lp[i] = y; }
  const taps = [[0.021, 0.42], [0.043, 0.28], [0.077, 0.18], [0.118, 0.10]];
  for (let i = 0; i < n; i++) {
    let v = lp[i];
    for (const [d, g] of taps) {
      const j = i - Math.round(d * SR);
      if (j >= 0) v += g * lp[j];
    }
    wet[i] = v * (o.gain || 0.02);
  }
  const rnd = rng(99), cn = 1 - Math.exp(-2 * Math.PI * 1200 / SR);
  const noise = new Float32Array(n);
  let z = 0, nr = 0;
  for (let i = 0; i < n; i++) { z += (rnd() - z) * cn; noise[i] = z; nr += z * z; }
  nr = Math.sqrt(nr / n) || 1;
  let m = 0;
  for (let i = 0; i < n; i++) m += wet[i] * wet[i];
  m = Math.sqrt(m / n) || 1;
  const amp = m / Math.pow(10, (o.snr || 10) / 20) / nr;
  for (let i = 0; i < n; i++) wet[i] += noise[i] * amp;
  return wet;
}

let Cls = null, sink = null;
function workletFlux(samples) {
  if (!Cls) {
    const ctx = {
      sampleRate: SR,
      AudioWorkletProcessor: function () { this.port = { postMessage: (m) => sink.push(m) }; },
      registerProcessor: (_name, C) => { Cls = C; },
    };
    vm.runInNewContext(
      readFileSync(new URL("../static/tempo-worklet.js", import.meta.url), "utf8"), ctx);
  }
  sink = [];
  const proc = new Cls({ processorOptions: { fftSize: N } });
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
  const flux = env.map((e) => e.flux);
  const out = [];
  for (let end = Math.round(fps * 2.6); end <= flux.length; end += every) {
    const r = Tempo.estimateFromEnvelope(
      flux.slice(Math.max(0, end - win), end), fps, { minSeconds: 2.5, halflife: 2.5 });
    if (r.bpm) out.push({ bpm: Tempo.fold(r.bpm), conf: r.conf, alt: r.alt,
                          altScore: r.altScore || 0 });
  }
  return out;
}

/* the lock rule as settle() runs it: 5 windows within 1.4 BPM, and the
   confidence gate — 0.35 when a real twin is beside the lead, else 0.55 */
function locks(rs) {
  let n = 0;
  for (let i = 4; i < rs.length; i++) {
    const r = rs[i];
    const closeAlt = r.alt != null && r.altScore >= 0.65;
    if (r.conf < (closeAlt ? 0.35 : 0.55)) continue;
    const w = rs.slice(i - 4, i + 1).map((x) => x.bpm);
    if (Math.max(...w) - Math.min(...w) <= 1.4) n++;
  }
  return n;
}

const Tempo = loadTempo();
const CASES = [
  ["near", { lp: 20000, gain: 1, snr: 40 }],
  ["far", { lp: 2500, gain: 0.02, snr: 10 }],
];
const TEMPOS = [88, 105, 132, 150, 165];

let right = 0, total = 0;
console.log("style       bpm   room    med  conf  lk  verdict");
console.log("-".repeat(56));
for (const style of Object.keys(STYLES)) {
  for (const bpm of TEMPOS) {
    for (const [room, o] of CASES) {
      const env = workletFlux(atDistance(synth(style, bpm, SECS), o));
      const rs = readings(Tempo, env, FPS);
      total++;
      if (!rs.length) {
        console.log(`${style.padEnd(11)} ${String(bpm).padStart(3)}   ${room.padEnd(4)}    —     —   0  no estimate`);
        continue;
      }
      const late = rs.filter((r) => r.bpm);
      const vals = late.map((r) => r.bpm).sort((a, b) => a - b);
      const med = vals[Math.floor(vals.length / 2)];
      const conf = late.reduce((s, r) => s + r.conf, 0) / late.length;
      const lk = locks(rs);
      const ratio = med / bpm;
      const exact = Math.abs(med - bpm) <= 1.5;
      const level = [0.5, 2].some((r) => Math.abs(ratio - r) < 0.02);
      if (exact) right++;
      const verdict = exact ? "exact" : level ? "half/double" : "wrong";
      console.log(`${style.padEnd(11)} ${String(bpm).padStart(3)}   ${room.padEnd(4)} ` +
        `${med.toFixed(1).padStart(5)}  ${conf.toFixed(2)}  ${String(lk).padStart(2)}  ${verdict}`);
    }
  }
}
console.log("-".repeat(56));
console.log(`${right}/${total} cases read the tempo they were built at`);
