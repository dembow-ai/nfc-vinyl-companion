#!/usr/bin/env python3
"""Fill BPM + Open Key for every cut in records.json.

Order of authority:
  1. a value already present (never overwritten)
  2. Discogs tracklist gives the per-track artist on compilations
  3. Tunebat (BPM + Camelot natively), then SongBPM, reached through Exa
     because both sit behind Cloudflare and refuse a plain curl

Writes results/online_fill.json as it goes (resumable), and only touches
records.json in apply().

    /usr/bin/python3 fill_online.py --test 3
    /usr/bin/python3 fill_online.py
    /usr/bin/python3 fill_online.py --apply
"""
import json, os, re, ssl, sys, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
REC = os.path.join(ROOT, "records.json")
RES = os.path.join(ROOT, "results")
OUT = os.path.join(RES, "online_fill.json")
EXA_CACHE = os.path.join(RES, "exa_cache.json")
DISC_CACHE = os.path.join(RES, "discogs_cache.json")

CIRCLE = {
    "major": {"C": 1, "G": 2, "D": 3, "A": 4, "E": 5, "B": 6, "F#": 7,
              "C#": 8, "G#": 9, "D#": 10, "A#": 11, "F": 12},
}
CIRCLE["minor"] = dict(CIRCLE["major"])
ENHARMONIC = {"DB": "C#", "EB": "D#", "GB": "F#", "AB": "G#", "BB": "A#",
              "CB": "B", "FB": "E"}


def env(name):
    for p in (os.path.join(ROOT, ".env"), os.path.expanduser("~/.hermes/.env")):
        if os.path.exists(p):
            for line in open(p):
                m = re.match(rf'^\s*{name}\s*=\s*"?([^"\n]*)"?', line)
                if m and m.group(1).strip():
                    return m.group(1).strip()
    return None


def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    for p in ("/etc/ssl/cert.pem", "/opt/homebrew/etc/openssl@3/cert.pem"):
        if os.path.exists(p):
            try:
                return ssl.create_default_context(cafile=p)
            except Exception:
                pass
    return ssl._create_unverified_context()


CTX = _ctx()
EXA_KEY = env("EXA_API_KEY") or env("EXA_KEY")
DISCOGS_TOKEN = env("DISCOGS_TOKEN")


# ------------------------------------------------------------------ helpers
def camelot_to_open(camelot):
    """5A = C minor = 1m, 8B = C major = 1d. Open Key numbers C from 1."""
    m = re.match(r"^(\d{1,2})\s*([AB])$", (camelot or "").strip().upper())
    if not m:
        return None
    n, mode = int(m.group(1)), m.group(2)
    if not 1 <= n <= 12:
        return None
    if mode == "B":
        return f"{((n - 8) % 12) + 1}d"
    return f"{((n - 5) % 12) + 1}m"


def note_to_open(note, mode):
    """'A' + 'minor' -> 4m. Handles flats and 'min'/'maj' spellings."""
    if not note:
        return None
    note = note.strip().upper().replace("♯", "#").replace("♭", "b")
    note = ENHARMONIC.get(note, note)
    mode = "minor" if (mode or "").lower().startswith("m") and "maj" not in (mode or "").lower() else "major"
    n = CIRCLE[mode].get(note)
    return f"{n}{'d' if mode == 'major' else 'm'}" if n else None


def norm(s):
    s = (s or "").lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"\b(original|extended|radio|club|dub|vocal|instrumental)\s*(mix|edit)?\b", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def load(path, default):
    try:
        return json.load(open(path))
    except Exception:
        return default


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(obj, open(path, "w"), indent=1, ensure_ascii=False)


# ------------------------------------------------------------------ discogs
def discogs_tracklist(rid, cache):
    if rid in cache:
        return cache[rid]
    req = urllib.request.Request(
        f"https://api.discogs.com/releases/{rid}",
        headers={"User-Agent": "vinyl-tags/1.0 +https://vinyl.bonkdj.com",
                 "Authorization": f"Discogs token={DISCOGS_TOKEN}"})
    try:
        with urllib.request.urlopen(req, timeout=45, context=CTX) as r:
            d = json.load(r)
        out = []
        for t in d.get("tracklist", []):
            out.append({"pos": (t.get("position") or "").strip(),
                        "title": t.get("title", ""),
                        "artist": ", ".join(a["name"] for a in t.get("artists", []) or [])
                                  or ", ".join(a["name"] for a in d.get("artists", []))})
        cache[rid] = out
        return out
    except Exception as e:
        print(f"    ! discogs {rid}: {e}", flush=True)
        cache[rid] = []
        return []


# ------------------------------------------------------------------ exa
def exa_search(q, domains, n=5):
    body = {"query": q, "numResults": n, "includeDomains": domains,
            "type": "auto", "contents": {"text": {"maxCharacters": 1500}}}
    req = urllib.request.Request("https://api.exa.ai/search",
                                 data=json.dumps(body).encode(),
                                 headers={"x-api-key": EXA_KEY,
                                          "Content-Type": "application/json"})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
                return json.load(r).get("results", [])
        except Exception as e:
            if i == 2:
                print(f"    ! exa search: {e}", flush=True)
                return []
            time.sleep(1.5 * (i + 1))
    return []


def parse_page(text):
    """Tunebat prints '3B camelot' and '132 BPM'; SongBPM prints BPM + key."""
    text = text or ""
    bpm = None
    m = re.search(r"(\d{2,3}(?:\.\d+)?)\s*BPM", text, re.I)
    if m:
        bpm = float(m.group(1))
    key = None
    m = re.search(r"(\d{1,2})\s*([AB])\s*camelot", text, re.I)
    if m:
        key = camelot_to_open(f"{m.group(1)}{m.group(2)}")
    if not key:
        m = re.search(r"([A-G][#b♯♭]?)\s*(major|minor|maj|min)\s*(?:key)?", text, re.I)
        if m:
            key = note_to_open(m.group(1), m.group(2))
    return bpm, key


def lookup(artist, title, cache):
    """One cut -> (bpm, openkey, source) or (None, None, None)."""
    key = f"{artist}|{title}"
    if key in cache:
        return tuple(cache[key])
    q = f"{artist} {title} bpm key"
    results = exa_search(q, ["tunebat.com", "songbpm.com"], 5)
    na, nt = norm(artist), norm(title)
    a_tokens = set(na.split())
    t_tokens = set(nt.split())
    best = None
    for r in results:
        blob = norm(r.get("title", "") + " " + r.get("url", ""))
        toks = set(blob.split())
        if t_tokens and not t_tokens.issubset(toks):
            continue
        missing = a_tokens - toks
        if a_tokens and len(missing) > max(1, len(a_tokens) // 3):
            continue
        score = len(t_tokens & toks) + len(a_tokens & toks)
        if "tunebat" in (r.get("url") or ""):
            score += 2
        bpm, ok = parse_page(r.get("text") or "")
        if bpm and ok:
            cand = (bpm, ok, "tunebat" if "tunebat" in (r.get("url") or "") else "songbpm", score)
            if best is None or cand[3] > best[3]:
                best = cand
    if best:
        out = (best[0], best[1], best[2])
    else:
        out = (None, None, None)
    cache[key] = list(out)
    return out


def main():
    data = load(REC, None)
    if not data:
        sys.exit("no records.json")
    records = data["records"]

    if "--apply" in sys.argv:
        fill = load(OUT, {})
        n = 0
        for rec in records:
            for side, cuts in rec["sides"].items():
                for c in cuts:
                    k = f"{rec['id']}|{side}|{c['n']}"
                    got = fill.get(k)
                    if got and not c.get("bpm"):
                        c["bpm"] = got["bpm"]
                        c["key"] = got["key"]
                        c["key_source"] = got["source"]
                        c["bpm_source"] = got["source"]
                        n += 1
        if n:
            json.dump(data, open(REC, "w"), indent=1, ensure_ascii=False)
            import shutil
            shutil.copy(REC, REC + ".bak")
        tot = sum(len(c) for r in records for c in r["sides"].values())
        have = sum(1 for r in records for c in r["sides"].values() if c.get("bpm"))
        print(f"applied {n} · {have}/{tot} cuts now have bpm+key")
        return

    limit = None
    if "--test" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--test") + 1])

    exa_cache = load(EXA_CACHE, {})
    disc_cache = load(DISC_CACHE, {})
    fill = load(OUT, {})

    todo = []
    for rec in records:
        for side, cuts in rec["sides"].items():
            for c in cuts:
                k = f"{rec['id']}|{side}|{c['n']}"
                if not c.get("bpm") and k not in fill:
                    todo.append((rec, side, c, k))

    if limit:
        todo = todo[:limit]
    print(f"{len(todo)} cuts to look up (of {sum(len(c) for r in records for c in r['sides'].values())})",
          flush=True)

    for i, (rec, side, c, k) in enumerate(todo, 1):
        tl = discogs_tracklist(str(rec["id"]), disc_cache)
        artist = rec.get("artist", "")
        if (artist or "").lower() == "various":
            for t in tl:
                if norm(t["title"]) == norm(c["title"]) or t["pos"] == c["n"]:
                    artist = t.get("artist") or artist
                    break
        bpm, ok, src = lookup(artist, c["title"], exa_cache)
        mark = f"{bpm:g} {ok}" if bpm else "—"
        print(f"[{i}/{len(todo)}] {artist[:20]:20} {c['title'][:32]:32} {mark}", flush=True)
        if bpm:
            fill[k] = {"bpm": bpm, "key": ok, "source": src, "artist": artist}
        else:
            fill[k] = None
        if i % 10 == 0:
            save(OUT, fill)
            save(EXA_CACHE, exa_cache)
            save(DISC_CACHE, disc_cache)

    save(OUT, fill)
    save(EXA_CACHE, exa_cache)
    save(DISC_CACHE, disc_cache)
    got = sum(1 for v in fill.values() if v)
    print(f"\nresolved {got}/{len(fill)} -> {OUT}")
    print("now run: /usr/bin/python3 fill_online.py --apply && /usr/bin/python3 build.py")


if __name__ == "__main__":
    main()
