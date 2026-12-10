import functools, glob, http.server, json, os, sys, threading
from urllib.parse import unquote

sys.path.insert(0, "/tmp")
from mic_probe2 import probe2

ROOT = "/Users/suhaas/Documents/GitHub/vinyl-tags/dist"
PORT = 8899

class H(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        if path.startswith("/__audio/"):
            return os.path.join("/tmp/validate_audio", os.path.basename(unquote(path)))
        return super().translate_path(path)
    def log_message(self, *a):
        pass

srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(H, directory=ROOT))
threading.Thread(target=srv.serve_forever, daemon=True).start()

url = f"http://127.0.0.1:{PORT}/38978342/"
files = sorted(glob.glob("/tmp/validate_audio/*.wav"))
start, end = int(sys.argv[1]), int(sys.argv[2])

results = {}
if os.path.exists("/tmp/mic_results.json"):
    results = json.load(open("/tmp/mic_results.json"))

for f in files[start:end]:
    name = os.path.basename(f)
    if name in results and "error" not in results[name]:
        continue
    try:
        r = probe2("/__audio/" + name, seconds=25, url=url, headless=False)
        results[name] = {"final": r["final"], "tail_median": r["tail_median"],
                         "distinct": r["distinct"], "states": r["states"],
                         "final_raw": r.get("final_raw")}
        print(f"{name[:44]:46s} final {r['final']}  median {r['tail_median']}  distinct {r['distinct']}", flush=True)
    except Exception as e:
        results[name] = {"error": str(e)[:160]}
        print(f"{name[:44]:46s} ERR {str(e)[:100]}", flush=True)
    json.dump(results, open("/tmp/mic_results.json", "w"), indent=1)

srv.shutdown()
print("chunk done", start, end)
