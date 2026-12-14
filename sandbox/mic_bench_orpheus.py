#!/usr/bin/env python3
"""Mic-path validation on OrpheusOctober tracks with committee-agreed truth.

Truth = Beat This! and Essentia multifeature agreeing within 1 BPM on the full
track (two independent algorithm families). The mic path is then simulated the
way the live detector runs it: 10 s buffer, recency-weighted (2.5 s half-life),
2.5 s warmup, phase refinement applied to the lock candidate — the shipped code.
"""
import json, os, shutil, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "sandbox"))
DIST = os.path.join(ROOT, "dist")
SR = 44100

JS = """
async (args) => {
  const { noise, nonce } = args;
  const buf = await fetch('/clip.wav?n=' + nonce).then(r => r.arrayBuffer());
  const probe = new AudioContext();
  const audio = await probe.decodeAudioData(buf);
  await probe.close();
  if (noise > 0) {
    const d = audio.getChannelData(0);
    let sum = 0;
    for (let i = 0; i < d.length; i++) sum += d[i] * d[i];
    const rms = Math.sqrt(sum / d.length) || 1e-4;
    const nrms = rms / Math.pow(10, noise / 20);
    for (let i = 0; i < d.length; i++) d[i] += (Math.random() * 2 - 1) * nrms * 1.7;
  }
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

  /* live semantics: 10 s sliding buffer, 0.2 s update tick, recency-weighted */
  const win = Math.round(fps * 10), tick = Math.round(fps * 0.2);
  const recent = [];
  let locked = null;
  const trace = [];
  for (let end = Math.round(fps * 2.5); end <= env.length; end += tick) {
    const start = Math.max(0, end - win);
    const seg = env.slice(start, end);
    if (seg.length < fps * 2.5) continue;
    const r = Tempo.estimateFromEnvelope(seg, fps, { minSeconds: 2.5, halflife: 2.5 });
    if (!r || !r.bpm) continue;
    const b = Tempo.fold(r.bpm);
    /* settle() replica: 5 agreeing estimates within LOCK_TOL lock it */
    recent.push(b);
    if (recent.length > 12) recent.shift();
    if (locked === null && recent.length >= 5) {
      const a = recent.slice(-5).sort((x, y) => x - y);
      if (a[4] - a[0] <= 1.4 && r.conf >= 0.55) {
        let cand = a[2];
        const ref = Tempo.refineByPhase(seg, [], fps, cand);
        if (ref !== null && Math.abs(ref - cand) <= 2.5) cand = ref;
        if (r.conf >= 0.75 && Math.abs(cand - Math.round(cand)) <= 0.25) cand = Math.round(cand);
        locked = cand;
      }
    }
    trace.push(+b.toFixed(2));
  }
  return { locked, first: trace[0] ?? null,
           tStart: trace.length ? +(2.5).toFixed(1) : null, n: trace.length,
           last5: trace.slice(-5) };
}
"""

def classify(hit, truth):
    if hit is None: return "miss"
    d = abs(hit - truth)
    if d <= 0.5: return "exact"
    if d <= 1.0: return "near"
    for f in (2.0, 0.5):
        if abs(hit - truth * f) <= 1.0: return "octave"
    return "wrong"

def main():
    truth_rows = [r for r in json.load(open(sys.argv[1])) if r.get("agree") and r.get("truth")]
    # dedupe by path
    seen = set(); rows = []
    for r in truth_rows:
        if r["path"] not in seen: rows.append(r); seen.add(r["path"])
    print(f"{len(rows)} tracks with agreed truth\n")
    serve = tempfile.mkdtemp(prefix="micorph-")
    for f in ("tempo.js", "tempo-worklet.js"):
        shutil.copy(os.path.join(DIST, f), serve)
    open(os.path.join(serve, "index.html"), "w").write("<!doctype html><title>x</title>")
    clip = os.path.join(serve, "clip.wav")
    server = subprocess.Popen([sys.executable, "-m", "http.server", "8797", "--directory", serve],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    results = []
    from patchright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto("http://127.0.0.1:8797/")
            page.add_script_tag(url="/tempo.js")
            page.wait_for_function("() => !!window.Tempo")
            for r in rows:
                subprocess.run(["ffmpeg", "-y", "-nostdin", "-v", "error",
                                "-t", "75", "-i", r["path"], "-ac", "1", "-ar", str(SR), clip],
                               check=True)
                out = page.wait_for_function(JS, arg={"noise": 0, "nonce": str(time.time())},
                                             timeout=180000).json_value()
                v = classify(out.get("locked"), r["truth"])
                results.append({**r, "locked": out.get("locked"), "verdict": v})
                print(f"  {r['name'][:44]:44s} truth {r['truth']:>6} -> locked {str(out.get('locked')):>7} {v}", flush=True)
            browser.close()
    finally:
        server.terminate(); shutil.rmtree(serve, ignore_errors=True)

    n = len(results)
    from collections import Counter
    c = Counter(r["verdict"] for r in results)
    print(f"\n{'='*66}")
    print(f"mic path (live semantics) on {n} Orpheus tracks:")
    print(f"  exact {c['exact']} ({100*c['exact']/n:.0f}%) · near {c['near']} · "
          f"within-1 {c['exact']+c['near']} ({100*(c['exact']+c['near'])/n:.0f}%) · "
          f"octave {c['octave']} · wrong {c['wrong']} · miss {c['miss']}")
    errs = [abs(r["locked"] - r["truth"]) for r in results if r.get("locked")]
    if errs:
        import statistics
        errs.sort()
        print(f"  median abs error {statistics.median(errs):.3f} BPM · max {errs[-1]:.2f}")
    out = os.path.join(ROOT, "results", "mic_orpheus.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(results, open(out, "w"), indent=1, ensure_ascii=False)
    print(f"-> {out}")

if __name__ == "__main__":
    main()
