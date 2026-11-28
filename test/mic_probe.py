#!/usr/bin/env python3
"""Measure what the REAL microphone pipeline reports for a known-tempo file.

Chrome's fake capture device proved unreliable (silent output, throttled timers),
so this injects a MediaStream built from the file into getUserMedia instead.
Everything downstream — AnalyserNode, flux, estimator, UI — is the production
path, untouched: same analyser, same timing, same code.

    python3 test/mic_probe.py <wav-url-or-path> [seconds] [page-url]
"""
import json
import statistics
import sys
import time

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8765/38978342/"

INIT = """
(async () => {
  const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  window.__fake = { started: false, error: null };
  navigator.mediaDevices.getUserMedia = async (constraints) => {
    try {
      const ctx = new AudioContext();
      const buf = await (await fetch(window.__wav)).arrayBuffer();
      const audio = await ctx.decodeAudioData(buf);
      const src = ctx.createBufferSource();
      src.buffer = audio; src.loop = true;
      const dest = ctx.createMediaStreamDestination();
      src.connect(dest); src.start();
      await ctx.resume();
      window.__fake.started = true;
      return dest.stream;
    } catch (e) {
      window.__fake.error = String(e);
      return real(constraints);
    }
  };
})();
"""

ARGS = [
    "--autoplay-policy=no-user-gesture-required",
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
]


def probe(wav_url, seconds=20, url=URL, headless=False):
    readings = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=headless, args=ARGS)
        ctx = browser.new_context(permissions=["microphone"],
                                  viewport={"width": 430, "height": 932})
        ctx.add_init_script(f"window.__wav = {json.dumps(wav_url)};")
        ctx.add_init_script(INIT)
        page = ctx.new_page()
        page.on("pageerror", lambda e: print("  [pageerror]", str(e)[:160]))
        page.goto(url, wait_until="load")
        page.evaluate("document.getElementById('tempoBtn').click()")
        page.wait_for_timeout(300)
        page.evaluate("document.getElementById('tlisten').click()")

        t0 = time.time()
        while time.time() - t0 < seconds:
            page.wait_for_timeout(400)
            readings.append({
                "t": round(time.time() - t0, 1),
                "bpm": page.evaluate("document.getElementById('tnum').textContent"),
                "state": page.evaluate("document.getElementById('tstate').textContent"),
                "dbg": page.evaluate("JSON.stringify(Tempo.debug)"),
            })
        fake = page.evaluate("JSON.stringify(window.__fake)")
        browser.close()

    nums = [float(r["bpm"]) for r in readings if r["bpm"] not in ("—", "", None)]
    tail = nums[-10:]
    return {"file": wav_url.split("/")[-1], "fake": fake,
            "distinct": sorted(set(round(n) for n in nums)),
            "final": nums[-1] if nums else None,
            "tail_median": round(statistics.median(tail), 1) if tail else None,
            "timeline": [(r["t"], r["bpm"]) for r in readings],
            "last_dbg": readings[-1]["dbg"] if readings else None}


if __name__ == "__main__":
    wav = sys.argv[1]
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 20
    url = sys.argv[3] if len(sys.argv) > 3 else URL
    if wav.startswith("/"):
        import os
        wav = "/__audio/" + os.path.basename(wav)
    r = probe(wav, secs, url)
    print(json.dumps({k: v for k, v in r.items() if k != "timeline"}, indent=1)[:1400])
    print("bpm over time:", " ".join(f"{t}={b}" for t, b in r["timeline"]))
