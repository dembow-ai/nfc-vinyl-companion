#!/usr/bin/env python3
"""Crate dashboard — the control panel for the vinyl companion.

Runs on the Mac (127.0.0.1 only) because the pipeline needs Python, the Discogs
API and wrangler; a static Cloudflare page cannot do any of that. The dashboard
is the one place to see what is in the crate, what is new on Discogs, what is
missing metadata, and to run the whole pipeline end to end.

    python3 dashboard.py          # http://127.0.0.1:8770

Steps map onto the existing scripts — this file orchestrates, it does not
reimplement anything:

    sync    discogs_collect.py     pull the Discogs collection
    art     fetch_art.py           download missing cover art
    build   build.py               render dist/
    deploy  wrangler pages deploy  publish to vinyl.bonkdj.com
    full    sync -> art -> build
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable or "/usr/bin/python3"
VENV = os.path.join(ROOT, ".venv", "bin", "python")
# Essentia only exists in the project venv; analysis degrades to a warning when
# the venv is missing rather than pretending the step ran.
ANALYSE_PY = VENV if os.path.exists(VENV) else None
PORT = int(os.environ.get("DASHBOARD_PORT", "8770"))
HOST = "127.0.0.1"

STEPS = {
    "analyse": [ANALYSE_PY or PY, "analyze_gaps.py"],
    "verify": [PY, "verify_online.py", "--missing"],
    "applyonline": [PY, "apply_online.py", "--apply"],
    "art": [PY, "fetch_art.py"],
    "build": [PY, "build.py"],
    "apply": [ANALYSE_PY or PY, "analyze_gaps.py", "--apply"],
    "deploy": ["npx", "--yes", "wrangler", "pages", "deploy", "dist",
               "--project-name", "vinyl", "--commit-dirty=true"],
}
PIPELINE = ["art", "build"]

LOG = []                 # [(ts, stream, line)]
LOG_LOCK = threading.Lock()
JOB = {"name": None, "started": None, "finished": None, "code": None, "step": None}


# ---------------------------------------------------------------- helpers
def read_json(rel, default=None):
    try:
        with open(os.path.join(ROOT, rel)) as fh:
            return json.load(fh)
    except Exception:
        return default


def flatten_cuts(records):
    return [c for r in records for side in r.get("sides", {}).values() for c in side]


def run_step(name, extra_env=None):
    """Run one pipeline step to completion, streaming its output into LOG."""
    cmd = STEPS[name]
    env = dict(os.environ, PYTHONUNBUFFERED="1", **(extra_env or {}))
    with LOG_LOCK:
        LOG.append((time.time(), "cmd", "$ " + " ".join(cmd)))
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True,
                            bufsize=1, env=env)
    for line in proc.stdout:
        with LOG_LOCK:
            LOG.append((time.time(), "out", line.rstrip()))
            del LOG[:-4000]
    proc.wait()
    with LOG_LOCK:
        LOG.append((time.time(), "done", f"{name} exited {proc.returncode}"))
    return proc.returncode


def sync_worker():
    """resync: find records on Discogs that are not in the crate, import each
    with add_record.py (which APPENDS — build_records.py would rebuild the file
    and drop Rekordbox BPMs), then one art pass and one build."""
    JOB.update(name="sync", started=time.time(), finished=None, code=None, step="discogs")
    code = 0
    ids = discogs_collection_ids(max_age=0)
    doc = read_json("records.json", {}) or {}
    have = {str(r.get("id")) for r in doc.get("records", [])}
    new = [i for i in ids if i not in have]
    with LOG_LOCK:
        LOG.append((time.time(), "out",
                    f"discogs: {len(ids)} in collection, {len(have)} in crate, "
                    f"{len(new)} new"))
    for rid in new:
        JOB["step"] = f"import {rid}"
        with LOG_LOCK:
            LOG.append((time.time(), "cmd", f"$ {PY} add_record.py {rid} --no-post"))
        proc = subprocess.Popen([PY, "add_record.py", rid, "--no-post"], cwd=ROOT,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, bufsize=1)
        for line in proc.stdout:
            with LOG_LOCK:
                LOG.append((time.time(), "out", line.rstrip()))
        proc.wait()
        if proc.returncode != 0:
            code = proc.returncode
            break
    if new and code == 0 and ANALYSE_PY:
        for rid in new:
            JOB["step"] = f"analyse {rid}"
            with LOG_LOCK:
                LOG.append((time.time(), "cmd", f"$ {ANALYSE_PY} analyze_gaps.py --only {rid}"))
            proc = subprocess.Popen([ANALYSE_PY, "analyze_gaps.py", "--only", rid], cwd=ROOT,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, bufsize=1)
            for line in proc.stdout:
                with LOG_LOCK:
                    LOG.append((time.time(), "out", line.rstrip()))
            proc.wait()
        # merge whatever the analysis found, then rebuild
        JOB["step"] = "apply"
        code = run_step("apply")
    elif new and not ANALYSE_PY:
        with LOG_LOCK:
            LOG.append((time.time(), "err",
                        "no .venv — skipped analysis (Essentia lives there)"))

    if new and code == 0:
        for step in ("art", "build"):
            JOB["step"] = step
            code = run_step(step)
            if code != 0:
                break
    JOB.update(finished=time.time(), code=code, step=None)


def job_worker(name, sequence):
    JOB.update(name=name, started=time.time(), finished=None, code=None, step=None)
    code = 0
    for step in sequence:
        JOB["step"] = step
        code = run_step(step)
        if code != 0:
            break
    JOB.update(finished=time.time(), code=code, step=None)


def start_job(name, sequence):
    if JOB["started"] and not JOB["finished"]:
        return False, f"{JOB['name']} is already running"
    t = threading.Thread(target=job_worker, args=(name, sequence), daemon=True)
    t.start()
    return True, f"started {name}"


# ---------------------------------------------------------------- discogs
def discogs_token():
    tok = os.environ.get("DISCOGS_TOKEN")
    if tok:
        return tok.strip()
    try:
        with open(os.path.join(ROOT, ".env")) as fh:
            for line in fh:
                if line.startswith("DISCOGS_TOKEN"):
                    return line.split("=", 1)[1].strip()
    except Exception:
        pass
    return None


def discogs_user():
    return os.environ.get("DISCOGS_USER", "interfluve")


_COLL_CACHE = {"at": 0, "ids": []}


def discogs_collection_ids(max_age=60):
    """Ids in the Discogs collection, straight from the API (not the stale cache)."""
    now = time.time()
    if now - _COLL_CACHE["at"] < max_age:
        return _COLL_CACHE["ids"]
    tok = discogs_token()
    if not tok:
        return _COLL_CACHE["ids"] or []
    ids, page = [], 1
    while True:
        url = (f"https://api.discogs.com/users/{discogs_user()}/collection/"
               f"folders/0/releases?per_page=100&page={page}&sort=added&sort_order=desc")
        req = urllib.request.Request(url, headers={
            "Authorization": f"Discogs token={tok}",
            "User-Agent": "CrateDashboard/1.0 +https://github.com/dembow-ai/nfc-vinyl-companion",
        })
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.load(r)
        except Exception as exc:
            with LOG_LOCK:
                LOG.append((time.time(), "err", f"discogs collection failed: {exc}"))
            break
        for rel in d.get("releases", []):
            rid = (rel.get("basic_information") or {}).get("id") or rel.get("id")
            if rid:
                ids.append(str(rid))
        pg = d.get("pagination") or {}
        if page >= (pg.get("pages") or 1):
            break
        page += 1
        time.sleep(1.1)
    _COLL_CACHE.update(at=time.time(), ids=ids)
    return ids


# ---------------------------------------------------------------- status
def live_check(url="https://vinyl.bonkdj.com/", timeout=6):
    try:
        req = urllib.request.Request(url, method="GET",
                                     headers={"User-Agent": "crate-dashboard"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return {"ok": r.status == 200, "status": r.status}
    except Exception as exc:
        return {"ok": False, "status": str(exc)[:80]}


def status_payload():
    records = (read_json("records.json", {}) or {}).get("records", [])
    cuts = flatten_cuts(records)
    analysed = [c for c in cuts if c.get("bpm")]

    # live collection is the truth; the file cache is only a fallback
    live_ids = discogs_collection_ids(max_age=120)
    cached = read_json("discogs_collection.json", {}) or {}
    cached_ids = set()
    for rel in cached.get("releases", []) if isinstance(cached, dict) else []:
        rid = rel.get("basic_information", {}).get("id") or rel.get("id")
        if rid:
            cached_ids.add(str(rid))
    # keep the cache usable whether it stored ids, releases, or a bare list
    if not cached_ids and isinstance(cached, list):
        for rel in cached:
            rid = (rel.get("basic_information", {}) or {}).get("id") or rel.get("id")
            if rid:
                cached_ids.add(str(rid))

    in_crate = {str(r.get("id")) for r in records if r.get("id")}
    source = set(live_ids) or cached_ids
    discogs_only = sorted(source - in_crate)

    art_dir = os.path.join(ROOT, "art")
    art_files = set(os.listdir(art_dir)) if os.path.isdir(art_dir) else set()
    missing_art = [r.get("id") for r in records
                   if r.get("id") and not any(f.startswith(str(r["id"])) for f in art_files)]

    def mtime(rel):
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            return None
        return datetime.fromtimestamp(os.path.getmtime(p), timezone.utc).isoformat()

    conflicts = read_json("results/conflicts.json", []) or []
    verified = read_json("results/online_verify.json", {}) or {}
    online_bpm = sum(1 for v in verified.values() if v.get("bpm"))

    return {
        "conflicts": len(conflicts),
        "online_verified": online_bpm,
        "records": len(records),
        "cuts": len(cuts),
        "analysed": len(analysed),
        "coverage": round(100 * len(analysed) / len(cuts)) if cuts else 0,
        "missing_art": len(missing_art),
        "discogs_cached": len(source),
        "discogs_only": discogs_only[:40],
        "unimported": len(discogs_only),
        "build_age": mtime("dist/index.html"),
        "records_age": mtime("records.json"),
        "live": live_check(),
        "job": JOB,
        "steps": ["sync", "analyse", "verify", "art", "build", "deploy", "full"],
        "log_len": len(LOG),
    }


# ---------------------------------------------------------------- server
class Handler(BaseHTTPRequestHandler):
    server_version = "crate-dashboard/1.0"

    def log_message(self, *a):        # keep the terminal quiet
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            with open(os.path.join(ROOT, "templates", "dashboard.html"), "rb") as fh:
                return self._send(200, fh.read(), "text/html; charset=utf-8")
        if path == "/api/status":
            return self._send(200, status_payload())
        if path == "/api/log":
            since = 0
            if "?since=" in self.path:
                try:
                    since = int(self.path.split("since=")[1].split("&")[0])
                except ValueError:
                    since = 0
            with LOG_LOCK:
                chunk = LOG[since:]
                lines = [{"t": t, "kind": k, "text": s} for t, k, s in chunk]
            return self._send(200, {"base": since, "lines": lines})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return self._send(400, {"error": "bad json"})

        path = self.path.split("?")[0]
        if path == "/api/run":
            step = body.get("step")
            if step == "sync":
                if JOB["started"] and not JOB["finished"]:
                    return self._send(409, {"error": f"{JOB['name']} is already running"})
                threading.Thread(target=sync_worker, daemon=True).start()
                ok, msg = True, "started sync"
            elif step == "full":
                if JOB["started"] and not JOB["finished"]:
                    return self._send(409, {"error": f"{JOB['name']} is already running"})
                JOB.update(name="full", started=time.time(), finished=None, code=None, step="sync")
                threading.Thread(target=lambda: (sync_worker(),
                    JOB.update(name="full")), daemon=True).start()
                ok, msg = True, "started full pipeline"
            elif step in STEPS:
                ok, msg = start_job(step, [step])
            else:
                return self._send(400, {"error": f"unknown step {step!r}"})
            return self._send(200 if ok else 409, {"ok": ok, "message": msg})

        if path == "/api/add":
            ref = (body.get("ref") or "").strip()
            if not ref:
                return self._send(400, {"error": "need a Discogs url or id"})
            if not re.match(r"^(\d{4,}|https?://(www\.)?discogs\.com/\S+)$", ref):
                return self._send(400, {"error": "that does not look like a Discogs url or id"})
            if JOB["started"] and not JOB["finished"]:
                return self._send(409, {"error": f"{JOB['name']} is already running"})

            def add_worker():
                JOB.update(name=f"add {ref}", started=time.time(), finished=None,
                           code=None, step="add")
                with LOG_LOCK:
                    LOG.append((time.time(), "cmd", f"$ {PY} add_record.py {ref}"))
                proc = subprocess.Popen([PY, "add_record.py", ref], cwd=ROOT,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, bufsize=1)
                for line in proc.stdout:
                    with LOG_LOCK:
                        LOG.append((time.time(), "out", line.rstrip()))
                proc.wait()
                if proc.returncode == 0:
                    run_step("build")
                JOB.update(finished=time.time(), code=proc.returncode, step=None)

            threading.Thread(target=add_worker, daemon=True).start()
            return self._send(200, {"ok": True, "message": f"importing {ref}"})

        return self._send(404, {"error": "not found"})


def main():
    if not os.path.exists(os.path.join(ROOT, "templates", "dashboard.html")):
        sys.exit("templates/dashboard.html missing")
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"crate dashboard → http://{HOST}:{PORT}")
    print("  sync · art · build · deploy · add record · full pipeline")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
