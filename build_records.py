#!/usr/bin/env python3
"""discogs_collection.json -> records.json

Maps a Discogs release into the record model, groups tracks into sides by their
position prefix (A1 -> side A), strips Discogs disambiguation suffixes, and merges
BPM/key from the local Essentia analysis where a rip exists.
"""
import json, os, re, unicodedata

ROOT = os.path.dirname(os.path.abspath(__file__))
COLL = os.path.join(ROOT, "discogs_collection.json")
ANALYSIS = "/Users/suhaas/.hermes/cache/scratch/vinyl-analysis.jsonl"
OUT = os.path.join(ROOT, "records.json")


def tidy(s):
    s = re.sub(r"\s*\(\d+\)$", "", s or "")          # "Mosca (2)" -> "Mosca"
    return re.sub(r"\s+", " ", s).strip()


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s.lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def load_analysis():
    rows = []
    if os.path.exists(ANALYSIS):
        for line in open(ANALYSIS):
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    return rows


def match_analysis(title, rows):
    key = norm(title)
    if not key:
        return None
    for r in rows:
        fname = norm(os.path.splitext(r["file"])[0])
        if key in fname:
            return r
    return None


def main():
    d = json.load(open(COLL))
    an = load_analysis()
    out = []

    for item in d["releases"]:
        det = item.get("detail") or {}
        basic = item["basic"]
        artists = [tidy(a) for a in (det.get("artists") or [b["name"] for b in basic["artists"]])]
        title = tidy(det.get("title") or basic["title"])
        labels = det.get("labels") or [{"name": l["name"], "catno": l["catno"]} for l in basic["labels"]]
        lab = labels[0] if labels else {"name": "", "catno": ""}
        fmts = det.get("formats") or basic["formats"]
        f0 = fmts[0] if fmts else {}
        fmt_parts = [f0.get("name", "")]
        if f0.get("descriptions"):
            fmt_parts.append(", ".join(f0["descriptions"]))
        fmt = " \u00b7 ".join(p for p in fmt_parts if p)

        sides = {}
        for t in det.get("tracklist", []):
            pos = (t.get("pos") or "").strip()
            m = re.match(r"^([A-Za-z])\D*(\d+)?", pos)
            side = m.group(1).upper() if m and m.group(1).isalpha() else "A"
            rec = match_analysis(t.get("title", ""), an)
            row = {"n": pos or t.get("title", "")[:2], "title": tidy(t.get("title", ""))}
            if t.get("dur"):
                row["dur"] = t["dur"]
            if rec:
                row["bpm"] = rec["bpm"]
                row["key"] = int(rec["camelot"][:-1])
                row["mode"] = rec["camelot"][-1]
                row["conf"] = rec["bpm_conf"]
            sides.setdefault(side, []).append(row)

        artist = artists[0] if len(artists) == 1 else (
            " & ".join(artists[:2]) + (" et al." if len(artists) > 2 else ""))
        if artist.lower() == "various":
            artist = "Various"

        out.append({
            "id": str(item["id"]),
            "artist": artist,
            "title": title,
            "label": tidy(lab.get("name", "")),
            "cat": (lab.get("catno") or "").strip(),
            "year": det.get("year") or basic.get("year") or "",
            "format": fmt,
            "crate": "",
            "links": {"discogs": f'https://www.discogs.com/release/{item["id"]}'},
            "sides": sides,
            "art": "",
        })

    site = {"base_url": "https://records.example.com", "title": "Records", "owner": "Suhaas"}
    json.dump({"site": site, "records": out}, open(OUT, "w"), indent=1, ensure_ascii=False)

    cuts = sum(len(s) for r in out for s in r["sides"].values())
    have = sum(1 for r in out for s in r["sides"].values() for t in s if t.get("bpm"))
    print(f"{len(out)} records, {cuts} cuts, {have} with bpm/key from rips -> {OUT}")


if __name__ == "__main__":
    main()
