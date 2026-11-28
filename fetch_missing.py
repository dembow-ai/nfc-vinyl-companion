#!/usr/bin/env python3
"""Pull the releases that are missing BPM/key through the /dl pipeline.

For each record with gaps: search Tidal/Deezer via the VPS's orpheus-search-json,
accept only an exact-ish artist+album match, then hand the URL to
music-orpheus-dl (the same script EchoDubBot's /dl calls). FLAC lands under
/srv/music/orpheus on the VPS; rsync brings it home for Essentia.

    /usr/bin/python3 fetch_missing.py --plan        # what it would fetch
    /usr/bin/python3 fetch_missing.py --one <id>    # single release, validate
    /usr/bin/python3 fetch_missing.py               # all gaps
"""
import json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
REC = os.path.join(ROOT, "records.json")
RES = os.path.join(ROOT, "results")
STATE = os.path.join(RES, "dl_state.json")
HOST = "oracle-vps-root"


def norm(s):
    s = (s or "").lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def load(p, d):
    try:
        return json.load(open(p))
    except Exception:
        return d


def save(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(o, open(p, "w"), indent=1, ensure_ascii=False)


def ssh(cmd, timeout=240):
    r = subprocess.run(["ssh", "-o", "ConnectTimeout=10", HOST, cmd],
                       capture_output=True, text=True, timeout=timeout)
    return r.stdout, r.stderr, r.returncode


def gaps(records):
    out = []
    for rec in records:
        cuts = [c for s in rec["sides"].values() for c in s]
        miss = [c for c in cuts if not c.get("bpm")]
        if miss:
            out.append((rec, len(miss), len(cuts)))
    return sorted(out, key=lambda x: -x[1])


def search(artist, title):
    q = f"{artist} {title}".replace("'", "")
    out, err, rc = ssh(f'orpheus-search-json "{q}" album 6')
    try:
        return json.loads(out)
    except Exception:
        return {}


def pick(doc, artist, title):
    """Exact artist, album title contained. Anything looser is a wrong record."""
    na, nt = norm(artist), norm(title)
    if not na or na == "various":
        return None
    best = None
    for svc, items in (doc.get("services") or {}).items():
        for it in items:
            a, t = norm(it.get("artist")), norm(it.get("title"))
            if not a or not t:
                continue
            if a != na and na not in a:
                continue
            if t != nt and nt not in t and t not in nt:
                continue
            score = (a == na) * 2 + (t == nt) * 2 + (svc == "tidal")
            if best is None or score > best[0]:
                best = (score, it, svc)
    return best


def main():
    data = load(REC, None)
    if not data:
        sys.exit("no records.json")
    records = data["records"]
    state = load(STATE, {})

    todo = gaps(records)
    if "--one" in sys.argv:
        want = sys.argv[sys.argv.index("--one") + 1]
        todo = [t for t in todo if str(t[0]["id"]) == want]
    if "--plan" in sys.argv:
        for rec, miss, tot in todo:
            print(f"  {miss:2}/{tot:2}  {rec['artist'][:26]:26} {rec['title'][:30]}")
        print(f"\n{len(todo)} releases, {sum(t[1] for t in todo)} cuts missing")
        return

    for rec, miss, tot in todo:
        rid = str(rec["id"])
        if state.get(rid, {}).get("status") == "downloaded":
            print(f"skip {rid} {rec['title']} (already downloaded)", flush=True)
            continue
        print(f"\n{rec['artist']} — {rec['title']}  ({miss}/{tot} missing)", flush=True)
        doc = search(rec["artist"], rec["title"])
        hit = pick(doc, rec["artist"], rec["title"])
        if not hit:
            print("  no confident match on Tidal/Deezer - leaving blank", flush=True)
            state[rid] = {"status": "not_found", "artist": rec["artist"], "title": rec["title"]}
            save(STATE, state)
            continue
        score, it, svc = hit
        print(f"  match: {svc} {it.get('artist')} — {it.get('title')} ({it.get('year')})", flush=True)
        out, err, rc = ssh(f"timeout 1500 music-orpheus-dl '{it['url']}'", timeout=1700)
        tail = (out or err).strip().splitlines()[-3:]
        ok = "error" not in (out + err).lower() and rc == 0
        print(f"  {'downloaded' if ok else 'FAILED'}: {' | '.join(tail)[:160]}", flush=True)
        state[rid] = {"status": "downloaded" if ok else "failed", "url": it["url"],
                      "service": svc, "album": it.get("title"), "score": score}
        save(STATE, state)

    got = sum(1 for v in state.values() if v.get("status") == "downloaded")
    print(f"\n{got} releases downloaded · state -> {STATE}")


if __name__ == "__main__":
    main()
