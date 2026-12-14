#!/usr/bin/env python3
"""For each miss: what did the estimator's alt/candidate list hold at lock time?

Runs the same live-semantics loop as mic_bench_orpheus, but records the alt
field and the full top-N score grid at the moment of lock, then checks whether
the TRUE tempo was present as alt, as a scored candidate, and where it ranked.
"""
import json, os, shutil, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
SR = 44100

JS = """
async (args) => {
  const { nonce } = args;
  const buf = await fetch('/clip.wav?n=' + nonce).then(r => r.arrayBuffer());
  const probe = new AudioContext();
  const audio = await probe.decodeAudioData(buf);
  await probe.close();
  const off = new OfflineAudioContext(1, audio.length, audio.sampleRate);
  await off.audioWorklet.addModule('/tempo-worklet.js');
  const node = new AudioWorkletNode(off, 'onset-flux', { processorOptions: { fftSize: 512 } });
  const frames = [];
  node.port.onmessage = (e) => frames.push(e.data.flux);   /* the worklet posts {flux, frame} */
  const src = off.createBufferSource();
  src.buffer = audio;
  src.connect(node); node.connect(off.destination);
  src.start(0);
  await off.startRendering();
  const env = Float32Array.from(frames);
  const fps = audio.sampleRate / 512;

  const win = Math.round(fps * 10), tick = Math.round(fps * 0.2);
  const recent = [];
  let locked = null, lockAlt = null, lockGrid = null, lockSeg = null;
  for (let end = Math.round(fps * 2.5); end <= env.length; end += tick) {
    const start = Math.max(0, end - win);
    const seg = env.slice(start, end);
    if (seg.length < fps * 2.5) continue;
    window.__topN = [];
    const r = Tempo.estimateFromEnvelope(seg, fps, { minSeconds: 2.5, halflife: 2.5 });
    /* the hook drains itself into Tempo.debug.top at the end of each call —
       __topN is always empty when read afterwards */
    const grid = (Tempo.debug.top || []).map(t => t);
    if (!r || !r.bpm) continue;
    const b = Tempo.fold(r.bpm);
    recent.push(b);
    if (recent.length > 12) recent.shift();
    if (locked === null && recent.length >= 5) {
      const a = recent.slice(-5).sort((x, y) => x - y);
      if (a[4] - a[0] <= 1.4 && r.conf >= 0.55) {
        let cand = a[2];
        const ref = Tempo.refineByPhase(seg, [], fps, cand);
        if (ref !== null && Math.abs(ref - cand) <= 2.5) cand = ref;
        if (r.conf >= 0.75 && Math.abs(cand - Math.round(cand)) <= 0.25) cand = Math.round(cand);
        locked = cand; lockAlt = r.alt; lockGrid = grid.map(g => [+g[0].toFixed(1), +g[1].toFixed(3)]);
        lockSeg = seg.length / fps;
      }
    }
  }
  return { locked, alt: lockAlt, grid: lockGrid, segSec: lockSeg };
}
"""

def main():
    misses = json.load(open(sys.argv[1]))
    serve = tempfile.mkdtemp(prefix="micalt-")
    for f in ("tempo.js", "tempo-worklet.js"):
        shutil.copy(os.path.join(DIST, f), serve)
    open(os.path.join(serve, "index.html"), "w").write("<!doctype html><title>x</title>")
    clip = os.path.join(serve, "clip.wav")
    server = subprocess.Popen([sys.executable, "-m", "http.server", "8796", "--directory", serve],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    from patchright.sync_api import sync_playwright
    print(f"{len(misses)} miss tracks\n")
    out = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto("http://127.0.0.1:8796/")
            page.add_script_tag(url="/tempo.js")
            page.wait_for_function("() => !!window.Tempo")
            for m in misses:
                subprocess.run(["ffmpeg","-y","-nostdin","-v","error","-t","75",
                                "-i", m["path"], "-ac","1","-ar",str(SR), clip], check=True)
                r = page.wait_for_function(JS, arg={"nonce": str(time.time())},
                                           timeout=180000).json_value()
                truth = m["truth"]
                # where does truth sit in the grid?
                rank = None
                if r.get("grid"):
                    for i, (bpm, sc) in enumerate(sorted(r["grid"], key=lambda g: -g[1])):
                        if abs(bpm - truth) <= 1.0: rank = i + 1; break
                altCovers = r.get("alt") is not None and (
                    abs(r["alt"] - truth) <= 1.0 or
                    abs(r["alt"]*2 - truth) <= 1.0 or abs(r["alt"]/2 - truth) <= 1.0)
                out.append({**m, **r, "truthRank": rank, "altCovers": altCovers})
                print(f"  {m['name'][:42]:42s} truth {truth:>6} locked {str(r.get('locked')):>7}")
                print(f"    alt {str(r.get('alt')):>7} altCovers={altCovers}  truthRank={rank}  seg={r.get('segSec')}")
                top = sorted(r.get("grid") or [], key=lambda g: -g[1])[:5]
                print(f"    grid top5: {top}")
            browser.close()
    finally:
        server.terminate(); shutil.rmtree(serve, ignore_errors=True)
    json.dump(out, open(os.path.join(ROOT,"results","mic_orpheus_alts.json"),"w"), indent=1)
    n = len(out)
    print(f"\nalt covered truth on {sum(1 for r in out if r['altCovers'])}/{n} misses; "
          f"truth in top-5 grid on {sum(1 for r in out if (r['truthRank'] or 99) <= 5)}/{n}")

if __name__ == "__main__":
    main()
