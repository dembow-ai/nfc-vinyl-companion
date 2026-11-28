#!/usr/bin/env python3
"""Fetch HQ sleeve art for every record.

Cascade:
  1. Bandcamp autocomplete -> album page -> og:image with the _10 suffix  (1200x1200)
  2. Discogs release image                                                (600x600 ceiling)
  3. nothing -> the deterministic gradient stays

Writes art/<id>.jpg, art/<id>-lqip.txt and art_manifest.json.
"""
import base64, json, os, re, subprocess, sys, time, urllib.parse

ROOT = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(ROOT, "art")
MANIFEST = os.path.join(ROOT, "art_manifest.json")
os.makedirs(ART, exist_ok=True)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15"
# Discogs requires an identifying User-Agent per its API terms; a spoofed browser
# string gets apps silently blocked. Bandcamp page scraping keeps the browser UA.
DISCOGS_UA = "VinylTags/0.1 +https://github.com/interfluve-wav"


def curl(url, timeout=25, binary=False, post=None, ua=None):
    cmd = ["curl", "-sL", "--max-time", str(timeout), "-A", ua or UA]
    if post is not None:
        cmd += ["-X", "POST", "-H", "Content-Type: application/json", "-d", json.dumps(post)]
    cmd.append(url)
    out = subprocess.run(cmd, capture_output=True, timeout=timeout + 5).stdout
    return out if binary else out.decode("utf-8", "ignore")


def dims(path):
    r = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", path],
                       capture_output=True, text=True).stdout
    w = re.search(r"pixelWidth: (\d+)", r); h = re.search(r"pixelHeight: (\d+)", r)
    return (int(w.group(1)), int(h.group(1))) if w and h else (0, 0)


def toks(s):
    return set(re.findall(r"[a-z0-9]+", (s or "").lower()))


def similar(a, b):
    ta, tb = toks(a), toks(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def save(url, dest, ua=None):
    b = curl(url, binary=True, ua=ua)
    if len(b) < 8000:
        return None
    open(dest, "wb").write(b)
    w, h = dims(dest)
    if w < 300:
        os.remove(dest)
        return None
    tiny = dest.replace(".jpg", "-tiny.jpg")
    subprocess.run(["sips", "-Z", "20", dest, "--out", tiny], capture_output=True)
    b64 = base64.b64encode(open(tiny, "rb").read()).decode()
    os.remove(tiny)
    open(dest.replace(".jpg", "-lqip.txt"), "w").write(b64)
    return w, h


def bandcamp_album(artist, title):
    q = f"{artist} {title}"
    try:
        d = json.loads(curl("https://bandcamp.com/api/bcsearch_public_api/1/autocomplete_elastic",
                            post={"search_text": q, "search_filter": "",
                                  "full_page": False, "fan_id": None}))
    except Exception:
        return None
    best = None
    for r in d.get("auto", {}).get("results", []):
        if r.get("type") != "a":
            continue
        root = r.get("item_url_root") or ""
        path = r.get("item_url_path") or ""
        # path is usually already absolute; only join when it is a bare path
        url = path if path.startswith("http") else root.rstrip("/") + "/" + path.lstrip("/")
        if not url.startswith("http"):
            continue
        score = similar(r.get("name", ""), title)
        if score > 0.45 and (best is None or score > best[0]):
            best = (score, url, r.get("name"))
    return best[1] if best else None


def bandcamp_art(album_url):
    page = curl(album_url)
    m = re.search(r'<meta property="og:image" content="([^"]+)"', page)
    if not m:
        return None
    return re.sub(r"_\d+\.(jpg|png)$", "_10.jpg", m.group(1))


def main():
    recs = json.load(open(os.path.join(ROOT, "records.json")))["records"]
    coll = {str(r["id"]): r for r in json.load(open(os.path.join(ROOT, "discogs_collection.json")))["releases"]}
    manifest = json.load(open(MANIFEST)) if os.path.exists(MANIFEST) else {}
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else len(recs)

    for i, rec in enumerate(recs[:limit], 1):
        if rec["id"] in manifest and manifest[rec["id"]].get("w", 0) > 0:
            print(f"[{i:02d}] cached  {rec['id']}", flush=True)
            continue
        dest = os.path.join(ART, f'{rec["id"]}.jpg')
        got, source = None, None

        album = bandcamp_album(rec["artist"], rec["title"])
        if album:
            art = bandcamp_art(album)
            if art:
                got = save(art, dest)
                source = "bandcamp"
                rec.setdefault("links", {})["bandcamp"] = album
            time.sleep(0.8)

        if not got:
            imgs = (coll.get(rec["id"], {}).get("detail") or {}).get("images") or []
            if imgs and imgs[0].get("uri"):
                # Discogs image URLs are signed: fetch them verbatim, with our own UA
                got = save(imgs[0]["uri"], dest, ua=DISCOGS_UA)
                source = "discogs"

        if got:
            w, h = got
            manifest[rec["id"]] = {"file": f'art/{rec["id"]}.jpg', "source": source, "w": w, "h": h}
            rec["art"] = f'art/{rec["id"]}.jpg'
            print(f"[{i:02d}] {source:9s} {w}x{h}  {rec['artist'][:22]} — {rec['title'][:30]}", flush=True)
        else:
            manifest[rec["id"]] = {"file": None, "source": None, "w": 0, "h": 0}
            print(f"[{i:02d}] MISS      {rec['artist'][:22]} — {rec['title'][:30]}", flush=True)
        time.sleep(0.5)

    json.dump(manifest, open(MANIFEST, "w"), indent=1)
    json.dump({"site": json.load(open(os.path.join(ROOT, "records.json")))["site"],
               "records": recs}, open(os.path.join(ROOT, "records.json"), "w"),
              indent=1, ensure_ascii=False)
    hq = sum(1 for m in manifest.values() if m.get("w", 0) >= 1000)
    ok = sum(1 for m in manifest.values() if m.get("w", 0) > 0)
    print(f"\n{ok} with art, {hq} at >=1000px, {len(manifest)-ok} without")


if __name__ == "__main__":
    main()
