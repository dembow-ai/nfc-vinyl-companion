#!/usr/bin/env python3
"""Measure the microphone tempo detector on real records, through the real code.

The mic path is not the offline analyser: audio comes in through an AudioWorklet
that posts one onset-strength number per 512-sample frame, and `Tempo` estimates
from that stream. Reading the source cannot tell you whether that stream, at that
frame rate, produces the right number — so this runs the actual worklet and the
actual estimator in a real browser over known-tempo files.

    python3 sandbox/mic_bench.py --limit 8
    python3 sandbox/mic_bench.py --noise 10      # add room noise at ~10 dB SNR

Judge it against a DJ's expectation, not a lab's: exact within 0.5 BPM, near
within 1, octave if it is off by 2x/0.5x, wrong otherwise.
"""
import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "sandbox"))

DIST = os.path.join(ROOT, "dist")
SR = 44100
HOP = 512
FPS = SR / HOP


def corpus(limit=None):
    import bench_bpm
    rows = bench_bpm.corpus()
    return rows[:limit] if limit else rows


def to_wav(path, seconds=48):
    """44.1 kHz mono WAV so the browser decodes exactly what a mic would hear."""
    out = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
    # -y: NamedTemporaryFile creates the path, and ffmpeg refuses to overwrite
    # an existing file non-interactively — it exits 0 and leaves 0 bytes, which
    # surfaces later as a bogus "unable to decode audio data".
    subprocess.run(["ffmpeg", "-y", "-nostdin", "-v", "error", "-t", str(seconds),
                    "-i", path, "-ac", "1", "-ar", str(SR), out], check=True)
    return out


JS_SETUP = """
async (args) => {
  const { noise, nonce } = args;
  /* Fetched, not passed as an argument: Playwright truncates multi-megabyte
     string arguments, and a truncated WAV fails decodeAudioData with a
     misleading "unable to decode audio data". */
  /* cache-busted: every cut serves the same URL, and without this the browser
     replays the first clip for every track — which reads as identical wrong
     answers from three different records */
  const buf = await fetch('/clip.wav?n=' + nonce).then(r => r.arrayBuffer());
  const probe = new AudioContext();
  const audio = await probe.decodeAudioData(buf);
  await probe.close();

  if (noise > 0) {
    /* Simulate a room: add white noise at the requested SNR (dB) against the
       track's RMS, so the estimator sees the same kind of floor a phone does. */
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
  src.connect(node);
  node.connect(off.destination);
  src.start(0);
  await off.startRendering();

  const env = Float32Array.from(frames);
  const fps = audio.sampleRate / 512;

  /* Three arms, same envelope stream:
     1. indep  — 8 s windows, 1 s step, median of the window estimates.
                  What the live detector does today.
     2. memory — accumulate each window's SCORE GRID (tempogram) with an
                  exponential decay (16 s half-life, realtime-bpm-analyzer's
                  approach), then argmax the accumulated grid. A noisy window
                  moves the sum a little instead of winning outright.
     3. long   — one estimate over the whole clip. Upper bound: what "memory"
                  converges to if the track never changes tempo.
     Also tracked: the memory arm's RUNNING argmax after each window — its
     spread (stability) and how many seconds until it first lands within
     1 BPM of its final value (time to settle). */
  const win = Math.round(fps * 8), step = Math.round(fps * 1);
  const GMIN = 70, GSTEP = 0.2, NG = Math.round((180 - GMIN) / GSTEP) + 1;
  const decay = Math.pow(0.5, step / (fps * 16));   /* 16 s half-life per step */
  const acc = new Float64Array(NG); let accN = 0;
  const ests = [], runArg = [];
  for (let end = win; end <= env.length; end += step) {
    window.__topN = [];
    const r = Tempo.estimateFromEnvelope(env.slice(end - win, end), fps);
    const grid = window.__topN; window.__topN = null;
    if (r && r.bpm) ests.push({ bpm: r.bpm, conf: r.conf, margin: r.margin, alt: r.alt });
    if (grid && grid.length) {
      /* normalise each window so a loud bar cannot outvote five quiet ones */
      let mx = 0; for (const g of grid) if (g[1] > mx) mx = g[1];
      if (mx > 0) {
        const w = 1 - decay;
        for (const g of grid) {
          const i = Math.round((g[0] - GMIN) / GSTEP);
          if (i >= 0 && i < NG) acc[i] = acc[i] * decay + (g[1] / mx) * w;
        }
        accN++;
      }
    }
    if (accN) {
      let bi = 0; for (let i = 1; i < NG; i++) if (acc[i] > acc[bi]) bi = i;
      /* parabolic refine on the accumulated grid */
      const y0 = acc[bi - 1] ?? acc[bi], y1 = acc[bi], y2 = acc[bi + 1] ?? acc[bi];
      const den = y0 - 2 * y1 + y2;
      const d = den ? Math.max(-0.5, Math.min(0.5, 0.5 * (y0 - y2) / den)) : 0;
      runArg.push(+(GMIN + (bi + d) * GSTEP).toFixed(2));
    }
  }
  const vals = ests.map(e => e.bpm).sort((a, b) => a - b);
  const median = vals.length ? vals[Math.floor(vals.length / 2)] : null;

  const rLong = Tempo.estimateFromEnvelope(env, fps);

  /* memory arm: running argmax stats — spread and time to settle */
  const mvals = runArg.map(v => v);
  const mspread = mvals.length ? Math.max(...mvals) - Math.min(...mvals) : null;
  const mfinal = mvals.length ? mvals[mvals.length - 1] : null;
  let settleT = null;
  if (mvals.length) {
    for (let i = 0; i < mvals.length; i++) {
      if (Math.abs(mvals[i] - mfinal) <= 1) { settleT = (i + 1) * step / fps; break; }
    }
  }
  return { frames: frames.length, fps: +fps.toFixed(2), windows: ests.length,
           median, spread: vals.length ? +(vals[vals.length - 1] - vals[0]).toFixed(2) : null,
           memory: mfinal, memorySpread: mspread !== null ? +mspread.toFixed(2) : null,
           memorySettle: settleT, longWin: rLong && rLong.bpm ? +rLong.bpm.toFixed(2) : null,
           ests: ests.map(e => [+e.bpm.toFixed(2), +e.conf.toFixed(2), e.alt]),
           runArg: mvals.slice(0, 60) };
}
"""


def classify(hit, truth):
    if not hit:
        return "miss"
    d = abs(hit - truth)
    if d <= 0.5:
        return "same"
    if d <= 1.0:
        return "near"
    for f in (2.0, 0.5):
        if abs(hit - truth * f) <= 1.0:
            return "octave"
    return "wrong"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--noise", type=float, default=0, help="white noise SNR in dB; 0 = clean")
    ap.add_argument("--seconds", type=float, default=48)
    ap.add_argument("--out", default=os.path.join(ROOT, "results", "mic_bench.json"))
    args = ap.parse_args()

    # Serve the built JS plus the clip from one directory: same-origin fetch,
    # and the worklet resolves exactly as it does on the real page.
    serve = tempfile.mkdtemp(prefix="micbench-")
    for f in ("tempo.js", "tempo-worklet.js"):
        shutil.copy(os.path.join(DIST, f), os.path.join(serve, f))
    open(os.path.join(serve, "index.html"), "w").write("<!doctype html><title>mic bench</title>")
    clip = os.path.join(serve, "clip.wav")
    server = subprocess.Popen([sys.executable, "-m", "http.server", "8791", "--directory", serve],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    rows = corpus(args.limit)
    print(f"{len(rows)} cuts · {args.seconds:.0f}s each · noise {args.noise:g} dB SNR\n")

    from patchright.sync_api import sync_playwright
    results = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto("http://127.0.0.1:8791/")
            page.add_script_tag(url="/tempo.js")
            # patchright evaluates in an ISOLATED world: page.evaluate() cannot see
            # `Tempo`, while wait_for_function() runs in the page's own world and
            # can. So the whole analysis runs as one predicate and returns its
            # result through json_value() — verified with a global set by a script
            # tag that evaluate() could not read.
            page.wait_for_function("() => !!window.Tempo")

            for r in rows:
                tmp = to_wav(r["path"], args.seconds)
                shutil.move(tmp, clip)          # ffmpeg wrote to /tmp; serve it here
                out = page.wait_for_function(JS_SETUP, arg={"noise": args.noise,
                                                             "nonce": str(time.time())},
                                             timeout=180000).json_value()
                hit = out.get("median")
                verdict = classify(hit, r["truth"])
                results.append({**r, **out, "verdict": verdict})
                print(f"  {r['record'][:24]:24s} {str(r['title'])[:16]:16s} truth {r['truth']:>6} "
                      f"-> {str(round(hit, 2) if hit else '-'):>7} {verdict:6s} "
                      f"spread {out.get('spread')} conf {out['ests'][-1][1] if out['ests'] else '-'} "
                      f"alt {out['ests'][-1][2] if out['ests'] else '-'}", flush=True)
            browser.close()
    finally:
        server.terminate()
        shutil.rmtree(serve, ignore_errors=True)

    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    n = len(results)
    same = counts.get("same", 0)
    ok = same + counts.get("near", 0)
    print(f"\n{'=' * 70}")
    print(f"mic path over {n} cuts: exact {same} ({100*same/n:.0f}%) · "
          f"within 1 BPM {ok} ({100*ok/n:.0f}%) · octave {counts.get('octave',0)} · "
          f"wrong {counts.get('wrong',0)} · miss {counts.get('miss',0)}")
    errs = [abs(r["median"] - r["truth"]) for r in results if r.get("median")]
    if errs:
        print(f"median absolute error {statistics.median(errs):.2f} BPM")
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    json.dump({"noise": args.noise, "seconds": args.seconds, "results": results,
               "summary": {"n": n, "exact": same, "within1": ok, **counts}},
              open(args.out, "w"), indent=1, ensure_ascii=False)
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
