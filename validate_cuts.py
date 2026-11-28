#!/usr/bin/env python3
"""Resolve + corroborate BPM/key per cut, spending as few Exa calls as possible.

Authority ladder
  Beatport  curated, usually right, but carries maybe a third of an underground crate
  Tunebat   Camelot key natively + BPM  (Cloudflare-walled to curl, open to Exa)
  SongBPM   BPM + key name
  MB        no BPM/key field at all - identity anchor only, never a measurement

Adaptive, so we don't pay for searches that cannot help:
  * records Beatport has never shown any coverage for -> skip Beatport, go straight
    to Tunebat/SongBPM
  * a second opinion is only bought when it would change the verdict: Essentia
    disagrees, or Essentia was unsure, or we have no number at all

Verdict per cut:
  CONFIRMED   two independent sources agree
  BEATPORT    single source, but it is the curated one
  ESSENTIA    only local analysis, unopposed
  CONFLICT    sources disagree and Essentia is one of them
  NONE        nothing anywhere

    python3 validate_cuts.py [--resume]
"""
import json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import beatport_lookup as bp
import cuts_lookup as cl

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "results")
LOG = os.path.join(OUT, "validated.jsonl")

# records where the record-level sweep found zero Beatport presence
NO_BEATPORT = {"Pugilist", "Silat Beksi", "Allen Wootton", "Various", "Kosh",
               "Ghia", "Squarewave & Sukh Knight et al.", "Skee Mask & North Americans"}

BPM_PRE = re.compile(r"(?:BPM|Tempo)\s*[:\s]\s*(\d{2,3}(?:\.\d+)?)", re.I)
BPM_POST = re.compile(r"(\d{2,3}(?:\.\d+)?)\s*BPM", re.I)
CAMELOT = re.compile(r"(\d{1,2})\s*([AB])\b")
KEYWORD = re.compile(r"\b([A-G][#b]?)\s*(major|minor)\b", re.I)


def parse_alt(text):
    """Tunebat / SongBPM -> (bpm, openkey)."""
    bpm = BPM_POST.search(text) or BPM_PRE.search(text)
    bpm = float(bpm.group(1)) if bpm else None

    key = None
    m = CAMELOT.search(text)
    if m:
        key = f"{m.group(1)}{'d' if m.group(2) == 'B' else 'm'}"
    else:
        m = KEYWORD.search(text)
        if m:
            key = cl.to_openkey(f"{m.group(1)} {m.group(2)}")
    return bpm, key


def alt_lookup(artist, title):
    """One call across both corroboration sites."""
    res = cl.search_one(f"{artist} {title} BPM key", ["tunebat.com", "songbpm.com"], n=6)
    hit, score = cl.best_hit(res, artist, title, want_track=False)
    if not hit:
        return None
    bpm, key = parse_alt(hit.get("text", ""))
    if not bpm and not key:
        return None
    return {"src": ("tunebat" if "tunebat" in hit.get("url", "") else "songbpm"),
            "url": hit.get("url", ""), "bpm": bpm, "openkey": key, "score": score}


def essentia_map():
    """(record, normalized title) -> essentia row."""
    m = {}
    for line in open(os.path.join(ROOT, "analysis.jsonl")):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if not d.get("ok"):
            continue
        fname = cl.nz(os.path.splitext(os.path.basename(d["file"]))[0])
        m.setdefault(str(d["record"]), []).append((fname, d))
    return m


def match_essentia(emap, rid, title):
    best = None
    toks = cl.sig_tokens(title)
    for fname, d in emap.get(rid, []):
        if toks and all(t in fname for t in toks):
            if best is None or len(fname) < len(best[0]):
                best = (fname, d)
    return best[1] if best else None


def agree(a, b, tol=0.015):
    if not a or not b:
        return False
    if abs(a - b) / max(a, b) <= tol:
        return True
    return abs(a / b - 2) <= 0.03 or abs(b / a - 2) <= 0.03   # octave = same tempo


def need_second(ebpm, bepm):
    """Only pay for corroboration when it could change the answer."""
    if not bepm:
        return True
    if not ebpm:
        return True
    return not agree(ebpm, bepm)


def main():
    resume = "--resume" in sys.argv
    records = {str(r["id"]): r for r in json.load(open(os.path.join(ROOT, "records.json")))["records"]}
    have = set(json.load(open("/tmp/rip_hits.json")).keys())
    emap = essentia_map()

    done = {}
    if resume and os.path.exists(LOG):
        for line in open(LOG):
            try:
                d = json.loads(line)
                done[(d["record"], d["pos"])] = d
            except Exception:
                pass

    cuts = []
    for rid, rec in records.items():
        if rid not in have:
            continue
        for side, group in (rec.get("sides") or {}).items():
            for c in group:
                cuts.append((rid, rec, c))

    print(f"{len(cuts)} cuts · {len(done)} cached", flush=True)
    fh = open(LOG, "a")
    calls = 0

    for i, (rid, rec, c) in enumerate(cuts, 1):
        if resume and (rid, c["n"]) in done:
            continue
        artist, title = rec.get("artist", ""), c.get("title", "")
        e = match_essentia(emap, rid, title)
        row = {"record": rid, "pos": c["n"], "title": title, "artist": artist,
               "e_bpm": e["bpm"] if e else None, "e_key": e["openkey"] if e else None,
               "e_conf": e.get("bpm_conf") if e else None,
               "bp_bpm": None, "bp_key": None, "bp_url": None,
               "alt": None, "verdict": "NONE"}

        # --- Beatport, unless this artist has never shown up there
        if artist not in NO_BEATPORT:
            res = cl.search_one(f"{artist} {title} beatport track", ["beatport.com"])
            calls += 1
            hit, score = cl.best_hit(res, artist, title)
            if hit:
                row["bp_bpm"], row["bp_key"] = cl.parse_page(hit.get("text", ""))
                row["bp_url"] = hit.get("url", "")

        # --- second opinion only when it matters
        if need_second(row["e_bpm"], row["bp_bpm"]):
            alt = alt_lookup(artist, title)
            calls += 1
            if alt:
                row["alt"] = alt

        eb, bb = row["e_bpm"], row["bp_bpm"]
        ab = row["alt"]["bpm"] if row["alt"] else None
        two = [x for x in (bb, ab) if x]
        if bb and ab and agree(bb, ab):
            row["verdict"] = "CONFIRMED"
        elif bb and eb and not agree(bb, eb):
            row["verdict"] = "CONFLICT"
        elif ab and eb and not agree(ab, eb):
            row["verdict"] = "CONFLICT"
        elif bb:
            row["verdict"] = "BEATPORT"
        elif ab:
            row["verdict"] = "CONFIRMED" if eb and agree(ab, eb) else "CONFLICT" if eb else "BEATPORT"
        elif eb:
            row["verdict"] = "ESSENTIA"
        else:
            row["verdict"] = "NONE"

        fh.write(json.dumps(row) + "\n")
        fh.flush()
        show = row["bp_bpm"] or ab or eb
        print(f"[{i}/{len(cuts)}] {row['verdict']:9} {artist[:18]:18} {title[:24]:24} "
              f"{str(show):>6}  (calls {calls})", flush=True)
        time.sleep(0.25)

    print(f"\n-> {LOG}", flush=True)


if __name__ == "__main__":
    main()
