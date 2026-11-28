"""End-to-end lock behaviour suite: injects audio into the real mic path
(MediaStream override), drives the sleeve page in Chrome, and reports what the
display does. Run: /usr/bin/python3 test/lock_suite.py"""
from playwright.sync_api import sync_playwright
import json, sys

CASES = [
    ("click44.wav",       120.00, "120 click"),
    ("tf_60.wav",         125.56, "Time Flies"),
    ("ltb_60.wav",        128.99, "Let The Bass"),
    ("tf_dropout.wav",    125.56, "TF + 2s dropout"),
    ("ricochet.wav",      140.00,  "Ricochet"),
    ("j88.wav",           133.00,  "J-88"),
    ("silence.wav",        None,   "silence"),
]
SECS = 17
ARGS = ["--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows"]

def run(pg, wav):
    init = """
    window.__wav = "/__audio/%s";
    (async () => {
      const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = async (c) => {
        try {
          const ctx = new AudioContext();
          const b = await (await fetch(window.__wav)).arrayBuffer();
          const a = await ctx.decodeAudioData(b);
          const s = ctx.createBufferSource(); s.buffer = a; s.loop = a.duration < 30;
          const d = ctx.createMediaStreamDestination(); s.connect(d); s.start();
          await ctx.resume(); return d.stream;
        } catch (e) { return real(c); }
      };
    })();
    """ % wav
    pg.add_init_script(init)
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
    }

def main():
    rows = []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=False, args=ARGS)
        for wav, truth, label in CASES:
            ctx = b.new_context(permissions=["microphone"], viewport={"width": 430, "height": 932})
            pg = ctx.new_page()
            s = summarise(run(pg, wav), truth)
            s["case"] = label
            rows.append(s)
            ctx.close()
        b.close()
    hdr = f"{'case':16s} {'lock@':>6s} {'value':>6s} {'err':>4s} {'%@lock':>7s} {'%max':>5s} {'slips':>6s} {'jumps':>6s} {'stray':>6s}"
    print(hdr); print("-" * len(hdr))
    for r in rows:
        f = lambda v, w, d="—": (f"{v}" if v is not None else d).rjust(w)
        print(f"{r['case']:16s} {f(r['lock_at'],6)} {f(r['value'],6)} {f(r['err'],4)} "
              f"{f(r['pct_at_lock'],7)} {f(r['pct_max'],5)} {f(r['slips'],6)} {f(r['value_jumps'],6)} {f(r['stray_numbers'],6)}")
    print(json.dumps(rows))

main()
