#!/usr/bin/env python3
"""Second-opinion scrapers for shops the Exa index does not serve well.

Runs on a boxd machine, not the Mac. Traxsource and Juno Download both publish
per-track BPM and key, and both sit behind bot protection that Exa's cache only
partly covers — which is what scrapling's stealth browser is for.

Writes results/scraped_verify.json, keyed the same way as online_verify.json
("<discogs_id>|<side>|<n>"), so apply_online.py-style merging stays simple.

    python3 verify_scrape.py --missing          # cuts with no bpm
    python3 verify_scrape.py --only <id>
    python3 verify_scrape.py --limit 5          # smoke test
"""
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
REC = os.path.join(ROOT, "records.json")
RES = os.path.join(ROOT, "results")
OUT = os.path.join(RES, "scraped_verify.json")

BPM_LABEL = re.compile(r"BPM[:\s]*(\d{2,3})", re.I)
KEY_LABEL = re.compile(r"Key[:\s]*([A-G][#b]?\s?(?:maj|min|major|minor))", re.I)


def norm(s):
    s = (s or "").lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def tokens(s):
    return [t for t in norm(s).split() if len(t) > 1]


def title_score(cut, hay):
    toks = tokens(cut)
    return (sum(1 for t in toks if t in hay) / len(toks)) if toks else 0.0


def fetch(url, wait_selector=None):
    """Stealth fetch — Traxsource and Juno both challenge plain requests."""
    from scrapling.fetchers import StealthyFetcher
    kwargs = dict(headless=True, solve_cloudflare=True, block_webrtc=True,
                  hide_canvas=True, network_idle=False, timeout=60000)
    if wait_selector:
        kwargs["wait_selector"] = (wait_selector, "visible")
    return StealthyFetcher.fetch(url, **kwargs)


def parse_rows(page, artist, title):
    """Scan every text node once and keep the block where the title scores."""
    try:
        text = page.get_all_text(ignore_tags=("script", "style"))
    except Exception:
        text = str(page)
    lines = [l.strip() for l in re.split(r"\n+", text) if l.strip()]

    best = None
    for i, line in enumerate(lines):
        hay = norm(line)
        score = title_score(title, hay)
        if score < 0.6:
            continue
        at = tokens(artist)
        window = " ".join(lines[i:i + 8])
        if at and not any(t in norm(window) for t in at):
            continue
        m = BPM_LABEL.search(window) or re.search(r"\b(\d{2,3})\s*BPM\b", window, re.I)
        if not m:
            continue
        bpm = int(m.group(1))
        if not (60 <= bpm <= 200):
            continue
        k = KEY_LABEL.search(window)
        key = re.sub(r"\s+", " ", k.group(1)).title() if k else None
        best = {"bpm": bpm, "key": key, "snippet": window[:160]}
        break
    return best


def lookup(source, url_tmpl, wait_sel, artist, title):
    q = (artist + " " + title).replace(" ", "+")
    url = url_tmpl.format(q=q)
    try:
        page = fetch(url, wait_sel)
    except Exception as exc:
        return {"source": source, "url": url, "error": str(exc)[:120]}
    hit = parse_rows(page, artist, title)
    if not hit:
        return None
    hit.update(source=source, url=url)
    return hit


SOURCES = [
    ("traxsource", "https://www.traxsource.com/search?term={q}&type=tracks", "a[href*='/track/']"),
    ("junodownload", "https://www.junodownload.com/search/?q%5B0%5D={q}", None),
]


def main():
    data = json.load(open(REC))
    only = None
    limit = None
    for i, a in enumerate(sys.argv):
        if a == "--only" and i + 1 < len(sys.argv):
            only = str(sys.argv[i + 1])
        if a == "--limit" and i + 1 < len(sys.argv):
            limit = int(sys.argv[i + 1])
    want_all = "--all" in sys.argv

    out = {}
    if os.path.exists(OUT):
        try:
            out = json.load(open(OUT))
        except Exception:
            out = {}

    targets = []
    for rec in data["records"]:
        if only and str(rec.get("id")) != only:
            continue
        for side, cuts in rec["sides"].items():
            for c in cuts:
                if want_all or not c.get("bpm"):
                    targets.append((rec, side, c))
    if limit:
        targets = targets[:limit]

    print(f"{len(targets)} cuts to scrape", flush=True)
    for rec, side, c in targets:
        artist = rec.get("artist") or ""
        if artist.lower() == "various":
            # compilations: the cut title usually carries the artist nowhere,
            # so drop to a title-only query rather than searching "Various"
            artist = ""
        key = f"{rec['id']}|{side}|{c['n']}"
        hits = []
        for name, tmpl, sel in SOURCES:
            h = lookup(name, tmpl, sel, artist, c["title"])
            if h and h.get("bpm"):
                hits.append(h)
                break               # one credible shop is enough for evidence
        if hits:
            out[key] = {"artist": artist, "title": c["title"], "hits": hits}
            print(f"  · {str(c['n']):4s} {str(c['title'])[:32]:32s} {hits[0]['bpm']} "
                  f"[{hits[0]['source']}]", flush=True)
        else:
            print(f"    {str(c['n']):4s} {str(c['title'])[:32]:32s} —", flush=True)
        os.makedirs(RES, exist_ok=True)
        json.dump(out, open(OUT, "w"), indent=1, ensure_ascii=False)
        time.sleep(1.0)

    got = sum(1 for v in out.values() if v["hits"])
    print(f"\n{got} of {len(out)} cuts got a shop hit -> {OUT}")


if __name__ == "__main__":
    main()
