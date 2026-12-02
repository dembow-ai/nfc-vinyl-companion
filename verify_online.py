#!/usr/bin/env python3
"""Verify BPM/key for crate cuts against catalogues that actually publish them.

Source ranking for a vinyl crate, best first:

  yoyaku      record-shop API, public JSON, no browser and no Cloudflare. Every
              release carries per-track audio_features — bpm, bpm_confidence,
              camelot, key, energy — *and* the vinyl position (A1/B2), so a cut
              maps by pressing position rather than by fuzzy title. Their numbers
              come from Essentia on the preview, the same tool family as our own
              analysis, which makes agreement a real second opinion.
  beatport    per-track BPM + key, the DJ-facing authority. Reached through Exa
              because beatport.com blocks browser automation with Cloudflare.
  tunebat     catalog BPM + key (Spotify-derived). Last resort: it returns the
              same-named track by another artist often enough that a lone tunebat
              hit is never treated as settled.

Nothing here writes records.json — it produces evidence in
results/online_verify.json. Merging is apply_online.py's job.

    python3 verify_online.py --missing        # only cuts without a BPM
    python3 verify_online.py --only <id>      # one release
    python3 verify_online.py --all            # cross-check existing values too
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
REC = os.path.join(ROOT, "records.json")
RES = os.path.join(ROOT, "results")
OUT = os.path.join(RES, "online_verify.json")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"}

from openkey import camelot_to_open, note_to_open   # noqa: E402

FIFTHS = {"C": 1, "G": 2, "D": 3, "A": 4, "E": 5, "B": 6, "F#": 7,
          "C#": 8, "G#": 9, "D#": 10, "A#": 11, "F": 12}
ALIAS = {"DB": "C#", "EB": "D#", "GB": "F#", "AB": "G#", "BB": "A#"}


def to_openkey(root, scale):
    """Delegates to openkey.py — one converter, no second opinion."""
    return note_to_open(root, scale)


def norm(s):
    s = (s or "").lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def load(p, default):
    try:
        return json.load(open(p))
    except Exception:
        return default


def save(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    json.dump(obj, open(tmp, "w"), indent=1, ensure_ascii=False)
    os.replace(tmp, p)


def http_json(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


# ------------------------------------------------------------------ yoyaku
def yoyaku_find(artist, album):
    """Product for a release, via the shop's own WP search endpoint.

    Compilations are recorded as 'Various', which the shop does not index as an
    artist — those have to be found by album title alone.
    """
    queries = [f"{artist} {album}"]
    if artist.lower() in ("various", "va", ""):
        queries = [album]
    else:
        queries.append(album)          # artist naming drifts between shops

    for q in queries:
        url = ("https://yoyaku.io/wp-json/wp/v2/search?subtype=product&per_page=5&search="
               + urllib.parse.quote(q))
        try:
            rows = http_json(url)
        except Exception:
            continue
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            if norm(album) and norm(album) not in norm(row.get("title") or ""):
                continue
            return {"id": row.get("id"), "url": row.get("url"), "title": row.get("title")}
    return None


def yoyaku_tracks(product_id):
    url = f"https://yoyaku.io/wp-json/fwap/v1/track/{product_id}"
    try:
        d = http_json(url)
    except Exception:
        return []
    out = []
    for t in d.get("data", []) or []:
        f = t.get("audio_features") or {}
        if not f.get("bpm"):
            continue
        out.append({
            "title": t.get("title"),
            "artist": t.get("artist"),
            "position": t.get("position"),
            "bpm": round(float(f["bpm"]), 1),
            "confidence": f.get("bpm_confidence"),
            "camelot": f.get("camelot"),
            # The shop's own 'openkey' field is a fifths index from C, not Open
            # Key (E minor reads 5m where Beatport says 2m). Camelot is trustworthy.
            "openkey": camelot_to_open(f.get("camelot")) or to_openkey(f.get("key"), f.get("scale")),
            "energy": f.get("energy"),
        })
    return out


def pick_yoyaku_track(tracks, title, side, n):
    """Position first: the shop knows which cut sits at B1, and the crate's
    numbering came from Discogs positions, so A1/B1 line up exactly."""
    # Discogs positions already read "A1"; only compose one when the cut is
    # numbered within a side.
    want = str(n).upper() if str(n)[:1].isalpha() else f"{side}{n}".upper()
    for t in tracks:
        if (t.get("position") or "").upper() == want:
            return t
    wt = norm(title)
    for t in tracks:
        if norm(t.get("title")) == wt:
            return t
    for t in tracks:
        if wt and wt in norm(t.get("title")):
            return t
    return None


# ------------------------------------------------------------- exa fallbacks
def env(name):
    v = os.environ.get(name)
    if v:
        return v.strip()
    for path in (os.path.join(ROOT, ".env"), os.path.expanduser("~/.hermes/.env")):
        try:
            for line in open(path):
                if line.startswith(name):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            pass
    return None


EXA_KEY = env("EXA_API_KEY") or env("EXA_KEY")
BPM_RE = re.compile(r"\bBPM[:\s]*(\d{2,3})\b", re.I)
KEY_RE = re.compile(r"\bKey[:\s]*([A-G][#b♯♭]?\s?(?:Major|Minor|maj|min))", re.I)


def exa(query, domains, n=5, chars=1400, retries=2):
    if not EXA_KEY:
        return []
    body = {"query": query, "numResults": n, "includeDomains": domains,
            "contents": {"text": {"maxCharacters": chars}}}
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            "https://api.exa.ai/search", data=json.dumps(body).encode(),
            headers={"x-api-key": EXA_KEY, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                return json.load(r).get("results", [])
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries:
                time.sleep(3 * (attempt + 1))
                continue
            return []
        except Exception:
            if attempt < retries:
                time.sleep(2)
                continue
            return []
    return []


def slug_words(url):
    """Whatever the URL says, minus punctuation. Beatport uses /track/<slug>/<id>,
    songbpm /@artist/<slug>, tunebat /Info/<Title-Artist>/<id> — all of them carry
    the words, just at different depths."""
    path = re.sub(r"^https?://[^/]+", "", url or "")
    return norm(path.replace("-", " ").replace("/", " "))


def _tokens(s):
    return [t for t in norm(s).split() if len(t) > 1]


def title_score(cut, hay):
    """Share of a cut's title tokens present in the haystack.

    Catalogues spell titles differently — Discogs prints 'Gazzillion Ear',
    Spotify-derived sites 'Gazillion Ear' — so an exact string test rejects the
    right answer. Scoring tolerates a typo or an extra word but still refuses a
    result that merely shares one common word.
    """
    toks = _tokens(cut)
    if not toks:
        return 0.0
    return sum(1 for t in toks if t in hay) / len(toks)


def exa_track_hit(source, domains, artist, title, label=None, catno=None):
    """Accept a result only when the title scores high AND the artist is present.
    A loose search happily returns another artist's same-named track, which is
    how a wrong BPM ends up printed on a sleeve."""
    for res in exa(f'{artist} "{title}" BPM key', domains, chars=2600):
        url = res.get("url") or ""
        # Chart, genre and bestseller pages list many titles; matching one of
        # them answers with another record's tempo. Only real item pages count.
        if re.search(r"/(charts?|bestsellers?|top-?\d+|genre|labels?|releases)/", url, re.I):
            continue
        text = (res.get("text") or "").replace("\n", " ")
        hay = slug_words(url) + " " + norm(text)
        if title_score(title, hay) < 0.6:
            continue
        at = _tokens(artist)
        if at and not any(t in hay for t in at):
            continue

        # Release identity, not just a matching title. Three different records
        # every year contain a track called "Choices" or "Walk" — a title match
        # picked whichever came first, and that is how 77 BPM landed on a 140
        # BPM dubstep record. The Discogs label and catalog number are printed on
        # Beatport pages, so they settle identity exactly.
        if catno and norm(catno).replace(" ", "") in norm(text).replace(" ", ""):
            pass                                  # catalog number is conclusive
        elif label:
            # Only a contradiction counts. Beatport prints "Label: ..." on track
            # pages; tunebat prints none at all, and some pages omit it — an
            # absent label is not evidence against, so it must not reject.
            printed = re.search(r"Label:?\s*([^|]{2,60})", text)
            if printed:
                lab_tokens = [t for t in norm(label).split() if len(t) > 2]
                page = norm(printed.group(1))
                if lab_tokens and not any(t in page for t in lab_tokens):
                    continue
        m = BPM_RE.search(text)
        bpm = int(m.group(1)) if m and 60 <= int(m.group(1)) <= 200 else None
        k = KEY_RE.search(text)
        key = re.sub(r"\s+", " ", k.group(1)).title() if k else None
        if not bpm:
            # tunebat/songbpm put the number in the body, not near 'BPM:' labels
            m2 = re.search(r"(\d{2,3})\s*BPM", text, re.I)
            if m2 and 60 <= int(m2.group(1)) <= 200:
                bpm = int(m2.group(1))
        if bpm or key:
            return {"source": source, "url": url, "bpm": bpm, "key": key,
                    "snippet": text[:180]}
    return None


# ------------------------------------------------------------------- main
def main():
    data = load(REC, None)
    if not data:
        sys.exit("no records.json")

    only = limit = None
    for i, a in enumerate(sys.argv):
        if a == "--only" and i + 1 < len(sys.argv):
            only = str(sys.argv[i + 1])
        if a == "--limit" and i + 1 < len(sys.argv):
            limit = int(sys.argv[i + 1])
    want_all = "--all" in sys.argv
    crosscheck = "--crosscheck" in sys.argv

    out = load(OUT, {})
    records = [r for r in data["records"] if not only or str(r.get("id")) == only]
    if limit:
        records = records[:limit]

    for rec in records:
        artist = rec.get("artist") or ""
        album = rec.get("title") or ""
        pending = [(side, c) for side, cuts in rec["sides"].items() for c in cuts
                   if want_all or not c.get("bpm")]
        if not pending:
            continue

        print(f"\n{artist} — {album}  ({len(pending)} cuts)", flush=True)

        ytracks, yurl = [], None
        found = yoyaku_find(artist, album)
        if found:
            ytracks = yoyaku_tracks(found["id"])
            if ytracks:
                who = norm(ytracks[0].get("artist") or "")
                if who and norm(artist) and who not in norm(artist) and norm(artist) not in who:
                    print(f"  yoyaku: rejected {found['title']!r} (artist {who!r})", flush=True)
                    ytracks = []
                else:
                    yurl = found["url"]
                    print(f"  yoyaku: {str(found['title'])[:40]} · {len(ytracks)} tracks", flush=True)

        for side, c in pending:
            key = f"{rec['id']}|{side}|{c['n']}"
            use_artist = c.get("artist") if (artist.lower() == "various" and c.get("artist")) else artist
            hits = []
            yt = pick_yoyaku_track(ytracks, c["title"], side, c["n"])
            if yt:
                hits.append({"source": "yoyaku", "url": yurl, "bpm": yt["bpm"],
                             "key": yt["openkey"], "camelot": yt["camelot"],
                             "position": yt["position"], "confidence": yt["confidence"]})

            if not hits and not crosscheck:
                h = exa_track_hit("beatport", ["beatport.com"], use_artist, c["title"])
                if h:
                    hits.append(h)
            if not hits and not crosscheck:
                h = exa_track_hit("tunebat", ["tunebat.com", "songbpm.com"], use_artist, c["title"])
                if h:
                    hits.append(h)

            if not hits and out.get(key, {}).get("bpm"):
                print(f"  ·  {str(c['n']):<4} {str(c['title'])[:30]:30s} kept earlier result "
                      f"{out[key]['bpm']}", flush=True)
                continue

            bpms = sorted(h["bpm"] for h in hits if h.get("bpm"))
            med = bpms[len(bpms) // 2] if bpms else None
            state = "none"
            if bpms:
                state = ("agree" if len(bpms) > 1 and max(bpms) - min(bpms) <= 1
                         else "single" if len(bpms) == 1 else "disagree")

            prev = c.get("bpm")
            conflict = None
            if prev and med and abs(prev - med) > 2:
                conflict = {"existing": prev, "existing_source": c.get("bpm_source"),
                            "online": med, "delta": round(prev - med, 1)}

            out[key] = {
                "artist": use_artist, "title": c["title"],
                "record": f"{artist} — {album}",
                "existing_bpm": prev, "existing_key": c.get("key"),
                "existing_source": c.get("bpm_source"),
                "bpm": med, "state": state, "conflict": conflict, "hits": hits,
            }
            flag = "⚠" if conflict else {"agree": "✓", "single": "·", "disagree": "!"}.get(state, " ")
            srcs = ",".join(h["source"] for h in hits) or "none"
            print(f"  {flag} {str(c['n']):<4} {str(c['title'])[:30]:30s} {str(med or '—'):>5}  [{srcs}]"
                  + (f"  vs {prev}" if conflict else ""), flush=True)
        save(OUT, out)

    save(OUT, out)
    filled = sum(1 for v in out.values() if v["bpm"] and not v["existing_bpm"])
    conflicts = [v for v in out.values() if v["conflict"]]
    print(f"\n{len(out)} cuts verified · {filled} new BPM available · {len(conflicts)} conflicts")
    print(f"-> {OUT}")


if __name__ == "__main__":
    main()
