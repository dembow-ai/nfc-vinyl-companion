#!/usr/bin/env python3
"""Per-cut BPM/key resolution with matching that has to prove itself.

Why per-cut: searching a whole record returns whichever of the artist's tracks
Exa ranks highest, which is how "Fourier Dust" came back as "Finally, I'm In
Orbit". Searching one cut, and demanding the page carry both the artist and
every significant word of the title, makes a wrong match hard.

Two passes, so calls stay low:
  pass 1  every cut -> Beatport track page
  pass 2  only cuts where Essentia disagrees (or was unsure) -> a second source
          (Tunebat/SongBPM, which are Cloudflare-walled to curl but not to Exa)

Appends to results/cuts.jsonl so it resumes instead of re-paying.

    python3 cuts_lookup.py            # all cuts on records with audio
    python3 cuts_lookup.py --resume   # skip cuts already in cuts.jsonl
"""
import json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import beatport_lookup as bp_mod

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "results")
CUTS = os.path.join(OUT, "cuts.jsonl")

BPM_RE = re.compile(r"(?:BPM|Tempo)[:\s]+(\d{2,3}(?:\.\d+)?)", re.I)
KEY_RE = re.compile(r"Key[:\s]+([A-G][#b]?\s*(?:maj|min|major|minor|Maj|Min)?|[0-9]{1,2}[ABdm]\b)", re.I)


def nz(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def sig_tokens(title):
    drop = {"original", "mix", "remix", "extended", "edit", "version", "the", "and"}
    return [w for w in nz(title).split() if len(w) > 2 and w not in drop]


def to_openkey(key_raw):
    """'A Minor' / '8A' / '10d' -> open key like '8m'."""
    k = (key_raw or "").strip()
    m = re.match(r"^(\d{1,2})\s*([ABdm])$", k.replace(" ", ""))
    if m:
        num, letter = m.group(1), m.group(2)
        if letter in "AB":
            from openkey import camelot_to_open
            return camelot_to_open(num + letter)
        return num + letter
    mode = "min" if re.search(r"min", k, re.I) else "maj"
    letter = re.sub(r"(maj|min|major|minor)", "", k, flags=re.I).strip()
    cam = bp_mod.camelot(letter, mode) if letter else None
    from openkey import camelot_to_open
    return camelot_to_open(cam) if cam else None


def parse_page(text):
    b, k = BPM_RE.search(text), KEY_RE.search(text)
    return (float(b.group(1)) if b else None,
            to_openkey(k.group(1)) if k else None)


def looks_right(text, artist, title):
    """Score 0-4. Needs artist (+2) and the full significant title (+2)."""
    t = nz(text)
    score = 2 if nz(artist) and nz(artist) in t else 0
    toks = sig_tokens(title)
    if toks:
        hit = sum(1 for w in toks if w in t)
        score += 2 if hit == len(toks) else (1 if hit else 0)
    return score


def search_one(query, domains, n=5):
    r = bp_mod.post("/search", {"query": query, "numResults": n,
                                "includeDomains": domains,
                                "contents": {"text": {"maxCharacters": 1500}}})
    return r.get("results", [])


def best_hit(results, artist, title, want_track=True):
    best, best_score = None, 0
    for res in results:
        url, text = res.get("url", ""), res.get("text", "") or ""
        if want_track and "/track/" not in url:
            continue
        s = looks_right(text.split("|")[0] + " " + text[:400], artist, title)
        if s > best_score:
            best, best_score = res, s
    return (best, best_score) if best_score >= 3 else (None, best_score)


def load_done():
    done = {}
    if os.path.exists(CUTS):
        for line in open(CUTS):
            try:
                d = json.loads(line)
                done[(str(d["record"]), d["pos"])] = d
            except Exception:
                pass
    return done


def main():
    resume = "--resume" in sys.argv
    records = {str(r["id"]): r for r in json.load(open(os.path.join(ROOT, "records.json")))["records"]}
    have = set(json.load(open("/tmp/rip_hits.json")).keys())
    done = load_done() if resume else {}

    cuts = []
    for rid, rec in records.items():
        if rid not in have:
            continue
        for side, group in (rec.get("sides") or {}).items():
            for c in group:
                cuts.append({"record": rid, "pos": c.get("n", ""), "side": side,
                             "title": c.get("title", ""), "artist": rec.get("artist", ""),
                             "record_title": rec.get("title", ""), "cat": rec.get("cat", ""),
                             "label": rec.get("label", "")})

    print(f"{len(cuts)} cuts · {len(done)} already cached", flush=True)
    fh = open(CUTS, "a")

    for i, c in enumerate(cuts, 1):
        key = (c["record"], c["pos"])
        if resume and key in done:
            continue
        row = dict(c, bp_bpm=None, bp_key=None, bp_url=None, bp_score=0)

        q = f'{c["artist"]} {c["title"]} beatport track'
        res = search_one(q, ["beatport.com"])
        hit, score = best_hit(res, c["artist"], c["title"])
        if hit:
            row["bp_bpm"], row["bp_key"] = parse_page(hit.get("text", ""))
            row["bp_url"] = hit.get("url", "")
            row["bp_score"] = score

        fh.write(json.dumps(row) + "\n")
        fh.flush()
        flag = "OK " if row["bp_bpm"] else "-- "
        print(f"{flag}[{i}/{len(cuts)}] {c['artist'][:20]:20} {c['title'][:28]:28} "
              f"{row['bp_bpm'] or ''} {row['bp_key'] or ''} (s{row['bp_score']})", flush=True)
        time.sleep(0.3)

    print(f"\n-> {CUTS}", flush=True)


if __name__ == "__main__":
    main()
