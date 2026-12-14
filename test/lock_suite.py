"""End-to-end lock behaviour suite: injects audio into the real mic path
(MediaStream override), drives the sleeve page in Chrome, and reports what the
display does. Run: /usr/bin/python3 test/lock_suite.py

A case is a reference WAV from the local harness (`/__audio/`), a click track
synthesised in the page at the tempo under test — so a slow-tempo case needs no
audio file in the repo — or a blocked AudioContext, which must surface as an
error and never as a fake "listening…".
"""
from playwright.sync_api import sync_playwright
import json, sys

CASES = [
    ("wav",     "click44.wav",    120.00, "120 click"),
    ("wav",     "tf_60.wav",      125.56, "Time Flies"),
    ("wav",     "ltb_60.wav",     128.99, "Let The Bass"),
    ("wav",     "tf_dropout.wav", 125.56, "TF + 2s dropout"),
    ("wav",     "ricochet.wav",   140.00, "Ricochet"),
    ("wav",     "j88.wav",        133.00, "J-88"),
    # slow tempos: the comb had one harmonic here, so these read double or
    # never locked. The fix is judged on them.
    ("click",   None,              85.00, "85 click"),
    ("click",   None,              92.00, "92 click"),
    ("click",   None,             105.00, "105 click"),
    ("click",   None,             110.00, "110 click"),
    ("wav",     "silence.wav",     None,  "silence"),
    ("blocked", None,              None,  "blocked context"),
]
SECS = 17
ARGS = ["--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows"]

# getUserMedia, answered with a MediaStream built from a file or from a click
# track. Everything downstream — worklet, flux, estimator, UI — is production.
STREAM = """
(async () => {
  const Real = window.AudioContext || window.webkitAudioContext;
  window.__Ctx = Real;
  const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async (c) => {
    try {
      const ctx = new Real();
      let audio;
      if (window.__click) {
        const sr = ctx.sampleRate, bpm = window.__click;
        const period = sr * 60 / bpm, tick = Math.round(sr * 0.04);
        audio = ctx.createBuffer(1, Math.round(period * 32), sr);
        const d = audio.getChannelData(0);
        for (let t = 0; t < d.length; t += period) {
          const i = Math.round(t);
          for (let k = 0; k < tick && i + k < d.length; k++)
            d[i + k] = Math.exp(-k / (sr * 0.008)) * Math.sin(2 * Math.PI * 90 * k / sr) * 0.9;
        }
      } else {
        const b = await (await fetch(window.__wav)).arrayBuffer();
        audio = await ctx.decodeAudioData(b);
      }
      const src = ctx.createBufferSource();
      src.buffer = audio; src.loop = audio.duration < 30;
      const dest = ctx.createMediaStreamDestination();
      src.connect(dest); src.start();
      await ctx.resume(); return dest.stream;
    } catch (e) { return real(c); }
  };
})();
"""

# What iOS Safari hands a page that asks for the mic outside the tap: a context
# that is suspended and stays suspended. The page must say so.
BLOCKED = """
(() => {
  class Blocked {
    constructor() {
      this.state = "suspended"; this.sampleRate = 44100;
      this.audioWorklet = { addModule: () => Promise.reject(new Error("blocked")) };
    }
    resume() { return Promise.reject(new Error("blocked")); }
    createMediaStreamSource() { return { connect() {} }; }
    createAnalyser() {
      return { fftSize: 512, frequencyBinCount: 256, smoothingTimeConstant: 0,
               getFloatFrequencyData() {} };
    }
    createGain() { return { gain: { value: 0 }, connect() {} }; }
    close() { this.state = "closed"; }
  }
  window.AudioContext = Blocked;
})();
"""


def run(pg, kind, wav, bpm):
    if kind == "wav":
        pg.add_init_script("window.__wav = %r;" % ("/__audio/" + wav))
    elif kind == "click":
        pg.add_init_script("window.__click = %r;" % float(bpm))
    pg.add_init_script(STREAM)
    if kind == "blocked":
        pg.add_init_script(BLOCKED)
    pg.goto("http://127.0.0.1:8765/38978342/")
    pg.evaluate("document.getElementById('tempoBtn').click()"); pg.wait_for_timeout(200)
    pg.evaluate("document.getElementById('tlisten').click()")
    samples, t = [], 0.0
    while t < SECS:
        pg.wait_for_timeout(250); t += 0.25
        samples.append({
            "t": round(t, 2),
            "n": pg.evaluate("document.getElementById('tnum').textContent"),
            "p": pg.evaluate("document.getElementById('tpct').textContent"),
            "s": pg.evaluate("document.getElementById('tstate').textContent"),
        })
    return samples


def blocked_verdict(samples):
    """An error, never a fake "listening…": the state after three seconds must
    say something, and it must not still be claiming to listen."""
    late = [s["s"] for s in samples if s["t"] > 3]
    if any(t.strip().lower().startswith("listening") for t in late):
        return "fake listening"
    return "error shown" if late and late[-1].strip() else "no message"


def summarise(samples, truth):
    first_lock = next((s["t"] for s in samples if s["s"] == "locked"), None)
    locked = [s for s in samples if s["s"] == "locked"]
    vals = [s["n"] for s in locked]
    slips = sum(1 for i in range(1, len(samples))
                if samples[i-1]["s"] == "locked" and samples[i]["s"] != "locked")
    jumps = sum(1 for i in range(1, len(vals)) if vals[i] != vals[i-1])
    pcts = [int(s["p"].strip("%")) for s in locked if s["p"].endswith("%")]
    final = locked[-1]["n"].split("/")[0] if locked else "—"
    err = abs(float(final) - truth) if (truth and final not in ("—", "")) else None
    junk = sum(1 for s in samples if s["n"] not in ("—", "") and s["s"] not in ("locked", "tap"))
    return {
        "lock_at": first_lock, "value": final, "err": err,
        "pct_at_lock": pcts[0] if pcts else None,
        "pct_max": max(pcts) if pcts else None,
        "slips": slips, "value_jumps": jumps, "stray_numbers": junk,
        "state": samples[-1]["s"] if samples else "",
    }


def main():
    rows = []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=False, args=ARGS)
        for kind, wav, truth, label in CASES:
            ctx = b.new_context(permissions=["microphone"], viewport={"width": 430, "height": 932})
            pg = ctx.new_page()
            samples = run(pg, kind, wav, truth)
            s = summarise(samples, truth)
            s["verdict"] = blocked_verdict(samples) if kind == "blocked" else "—"
            if kind == "blocked":
                # no number and no lock to report for a context that never ran
                s.update({"lock_at": None, "value": "—", "err": None})
            s["case"] = label
            rows.append(s)
            ctx.close()
        b.close()
    hdr = (f"{'case':17s} {'lock@':>6s} {'value':>6s} {'err':>4s} {'%@lock':>7s} "
           f"{'%max':>5s} {'slips':>6s} {'jumps':>6s} {'stray':>6s}  state / verdict")
    print(hdr); print("-" * len(hdr))
    for r in rows:
        f = lambda v, w, d="—": (f"{v}" if v is not None else d).rjust(w)
        tail = r["verdict"] if r["verdict"] != "—" else r["state"]
        print(f"{r['case']:17s} {f(r['lock_at'],6)} {f(r['value'],6)} {f(r['err'],4)} "
              f"{f(r['pct_at_lock'],7)} {f(r['pct_max'],5)} {f(r['slips'],6)} {f(r['value_jumps'],6)} "
              f"{f(r['stray_numbers'],6)}  {tail}")
    print(json.dumps(rows))

main()
