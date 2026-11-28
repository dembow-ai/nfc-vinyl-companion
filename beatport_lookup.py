#!/usr/bin/env python3
"""Beatport BPM + key via Exa (no browser, no Cloudflare fight).

Release pages render their track table client-side, so Exa only sees the shell.
Track pages carry BPM/Key in server HTML, so we search for the release, then
pull each track page and parse.

    python3 beatport_lookup.py              # records that have local audio
    python3 beatport_lookup.py --all        # every record in records.json

Writes results/beatport.json + results/beatport.jsonl
"""
import json, os, re, ssl, sys, time, urllib.request

def _ctx():
    try:
        import certifi
        if os.path.exists(certifi.where()):
            return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    for p in ("/etc/ssl/cert.pem", "/opt/homebrew/etc/openssl@3/cert.pem",
              "/usr/local/etc/ca-certificates/cert.pem",
              "/opt/homebrew/etc/ca-certificates/cert.pem"):
        if os.path.exists(p):
            return ssl.create_default_context(cafile=p)
    return ssl._create_unverified_context()


CTX = _ctx()

ROOT = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.expanduser("~/.hermes/.env")
OUT = os.path.join(ROOT, "results")

BPM_RE = re.compile(r"BPM:\s*(\d+(?:\.\d+)?)")
KEY_RE = re.compile(r"Key:\s*([A-G][#b]?\s*(?:maj|min|major|minor|Maj|Min)?)")
TITLE_RE = re.compile(r"^(.*?)\s*\|\s*Music & Downloads on Beatport", re.S)


def api_key():
    for line in open(ENV):
        m = re.match(r'^\s*EXA[A-Z_]*\s*=\s*"?([^"\n]+)"?', line)
        if m:
            return m.group(1).strip()
    sys.exit("EXA_API_KEY missing from ~/.hermes/.env")


KEY = api_key()


def post(path, body, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(
                "https://api.exa.ai" + path, data=json.dumps(body).encode(),
                headers={"x-api-key": KEY, "Content-Type": "application/json"})
            return json.load(urllib.request.urlopen(req, timeout=90, context=CTX))
        except Exception as e:
            if i == tries - 1:
                print(f"    ! exa {path} failed: {e}", flush=True)
                return {}
            time.sleep(2 * (i + 1))


def norm(s):
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s or "")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def camelot(key, mode):
    MAJ = {"C": "8B", "C#": "3B", "D": "10B", "D#": "5B", "E": "12B", "F": "7B",
           "F#": "2B", "G": "9B", "G#": "4B", "A": "11B", "A#": "6B", "B": "1B"}
    MIN = {"C": "5A", "C#": "12A", "D": "7A", "D#": "2A", "E": "9A", "F": "4A",
           "F#": "11A", "G": "6A", "G#": "1A", "A": "8A", "A#": "3A", "B": "10A"}
    FLAT = {"Ab": "G#", "Bb": "A#", "Db": "C#", "Eb": "D#", "Gb": "F#"}
    k = key.strip().title().replace(" ", "")
    k = FLAT.get(k, k)
    return (MIN if mode == "min" else MAJ).get(k)


def parse_track(text):
    b, k = BPM_RE.search(text), KEY_RE.search(text)
    if not b or not k:
        return None
    key_raw = (k.group(1) or "").strip()
    mode = "min" if re.search(r"min", key_raw, re.I) else "maj"
    letter = re.sub(r"(maj|min|major|minor)", "", key_raw, flags=re.I).strip()
    cam = camelot(letter, mode)
    return {
        "bpm": float(b.group(1)),
        "key_musical": f"{letter} {mode}",
        "camelot": cam,
        "openkey": (cam[:-1] + ("d" if cam.endswith("B") else "m")) if cam else None,
    }


def wanted_titles(rec):
    """{(normalized title): (side, position)} from the Discogs sides map."""
    out = {}
    for side, cuts in (rec.get("sides") or {}).items():
        for c in cuts:
            t = norm(c.get("title", ""))
            if t:
                out[t] = (side, c.get("n", ""))
    return out


CACHE_PATH = os.path.join(OUT, "exa_cache.json")


def load_cache():
    try:
        return json.load(open(CACHE_PATH))
    except Exception:
        return {}


def save_cache(c):
    os.makedirs(OUT, exist_ok=True)
    json.dump(c, open(CACHE_PATH, "w"))


def main():
    recs = json.load(open(os.path.join(ROOT, "records.json")))["records"]
    if "--all" not in sys.argv:
        have = set(json.load(open("/tmp/rip_hits.json")).keys())
        recs = [r for r in recs if str(r["id"]) in have]

    os.makedirs(OUT, exist_ok=True)
    results, jl = [], open(os.path.join(OUT, "beatport.jsonl"), "w")
    cache = load_cache()

    for n, r in enumerate(recs, 1):
        artist, title = r.get("artist", ""), r.get("title", "")
        print(f"[{n}/{len(recs)}] {artist} — {title}", flush=True)

        want_t = wanted_titles(r)
        cut_words = " ".join(list(want_t.keys())[:6])
        s = post("/search", {"query": f"{artist} {title} {cut_words} beatport",
                             "includeDomains": ["beatport.com"], "numResults": 15})
        urls = [x["url"] for x in s.get("results", []) if "/track/" in x.get("url", "")]
        # de-dup, keep order
        seen, track_urls = set(), []
        for u in urls:
            if u not in seen:
                seen.add(u)
                track_urls.append(u[:-1] if u.endswith("/") else u)

        cuts = []
        for i in range(0, len(track_urls), 8):
            batch = track_urls[i:i + 8]
            c = post("/contents", {"urls": batch, "text": {"maxCharacters": 3000}})
            for res in c.get("results", []):
                url = res.get("url", "")
                text = cache.get(url) or res.get("text") or ""
                cache[url] = text
                p = parse_track(text)
                if not p:
                    continue
                m = TITLE_RE.search(text)
                head = (m.group(1) if m else text[:90]).strip()
                p.update(url=url, page_title=head[:120])
                cuts.append(p)
            time.sleep(0.4)

        # keep only cuts that actually match one of this record's disc titles
        want_artist = norm(artist)
        want = wanted_titles(r)
        matched = []
        for c in cuts:
            page = norm(c["page_title"])
            if want_artist and want_artist not in page:
                continue
            hits = [t for t in want if t and t in page]
            if not hits:
                continue
            best = max(hits, key=len)                     # prefer "chasm pugilist remix" over "chasm"
            if "remix" in page and "remix" not in best:   # don't let a remix page fill an original
                continue
            side, pos = want[best]
            c.update(side=side, pos=pos, disc_title=best)
            matched.append(c)

        # one row per disc position: best BPM match wins
        by_pos = {}
        for c in matched:
            k = c.get("pos") or c.get("disc_title")
            by_pos.setdefault(k, c)
        keep = list(by_pos.values())
        results.append({"record": r["id"], "artist": artist, "title": title,
                        "matched": len(keep), "of": len(want), "cuts": keep})
        print(f"    {len(keep)}/{len(want)} cuts matched on Beatport", flush=True)
        for c in keep:
            print(f"      {c['bpm']:>6} {str(c['openkey'] or '-'):>3}  {c['page_title'][:64]}", flush=True)

    json.dump(results, open(os.path.join(OUT, "beatport.json"), "w"), indent=1)
    save_cache(cache)
    total = sum(len(r["cuts"]) for r in results)
    withbpm = sum(1 for r in results if r["cuts"])
    print(f"\n{total} cuts across {withbpm}/{len(results)} records -> {OUT}/beatport.json")


if __name__ == "__main__":
    main()
