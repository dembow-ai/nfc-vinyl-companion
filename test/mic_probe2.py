import json, statistics, sys, time
from playwright.sync_api import sync_playwright

ARGS = [
    "--autoplay-policy=no-user-gesture-required",
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
]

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


def probe2(wav_url, seconds, url, headless=False):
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
        page.wait_for_selector("#tempoBtn", timeout=20000)
        page.click("#tempoBtn")
        page.wait_for_selector("#tlisten", timeout=10000)
        page.click("#tlisten")

        t0 = time.time()
        while time.time() - t0 < seconds:
            page.wait_for_timeout(400)
            readings.append({
                "t": round(time.time() - t0, 1),
                "bpm": page.evaluate("document.getElementById('tnum').textContent"),
                "state": page.evaluate("document.getElementById('tstate').textContent"),
            })
        fake = page.evaluate("JSON.stringify(window.__fake)")
        browser.close()

    def first_num(s):
        try:
            return float(str(s).split("/")[0])
        except (ValueError, AttributeError):
            return None
    nums = [n for n in (first_num(r["bpm"]) for r in readings) if n is not None]
    tail = nums[-8:]
    return {"file": wav_url.split("/")[-1], "fake": fake,
            "distinct": sorted(set(round(n) for n in nums)),
            "final": nums[-1] if nums else None,
            "tail_median": round(statistics.median(tail), 1) if tail else None,
            "states": sorted(set(r["state"] for r in readings))[-3:],
            "final_raw": readings[-1]["bpm"] if readings else None,
            "timeline": [(r["t"], r["bpm"], r["state"]) for r in readings]}


if __name__ == "__main__":
    wav = sys.argv[1]
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 22
    url = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:8899/38978342/"
    hl = (len(sys.argv) > 4 and sys.argv[4] == "1")
    r = probe2(wav, secs, url, headless=hl)
    print(json.dumps({k: v for k, v in r.items() if k != "timeline"}, indent=1))
    print("timeline:", " ".join(f"{t}={b}({s[:6]})" for t, b, s in r["timeline"]))
