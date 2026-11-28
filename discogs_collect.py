#!/usr/bin/env python3
"""Collect a user's Discogs collection with per-release detail.

Collection list gives title/label/year/cover.
Per-release detail gives the real tracklist (positions A1, A2, B1...) and full-size images.

Rate limit is 60 req/min authenticated, so calls are spaced ~1.1 s and 429s back off.
Output: discogs_collection.json
"""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "discogs_collection.json")
TOKEN = os.environ.get("DISCOGS_TOKEN") or open(os.path.join(ROOT, ".env")).read().split("=", 1)[1].strip()
UA = "VinylTags/0.1 +https://github.com/interfluve-wav"
USER = os.environ.get("DISCOGS_USER", "interfluve")


def api(path, tries=3):
    url = path if path.startswith("http") else "https://api.discogs.com" + path
    for attempt in range(tries):
        r = subprocess.run(["curl", "-s", "--max-time", "30",
                            "-H", f"Authorization: Discogs token={TOKEN}",
                            "-H", f"User-Agent: {UA}", url],
                           capture_output=True, text=True)
        try:
            data = json.loads(r.stdout)
        except Exception:
            time.sleep(2 + attempt * 2)
            continue
        if isinstance(data, dict) and data.get("message", "").lower().startswith("you are making requests too quickly"):
            wait = 10 * (attempt + 1)
            print(f"    rate limited, sleeping {wait}s", flush=True)
            time.sleep(wait)
            continue
        return data
    return None


def main():
    print(f"collecting {USER}", flush=True)
    items, page = [], 1
    while True:
        d = api(f"/users/{USER}/collection/folders/0/releases"
                f"?per_page=100&page={page}&sort=added&sort_order=desc")
        if not d or "releases" not in d:
            print("  collection fetch failed:", str(d)[:200], flush=True)
            break
        items += d["releases"]
        if page >= d["pagination"]["pages"]:
            break
        page += 1
        time.sleep(1.1)
    print(f"  {len(items)} releases in collection", flush=True)

    out = []
    for i, item in enumerate(items, 1):
        rid = item["id"]
        basic = item["basic_information"]
        detail = api(f"/releases/{rid}")
        if not detail:
            print(f"[{i:02d}/{len(items)}] {rid} DETAIL FAILED", flush=True)
            out.append({"id": rid, "basic": basic, "detail": None})
            time.sleep(1.1)
            continue
        tracks = [t for t in detail.get("tracklist", []) if t.get("type_") == "track"]
        imgs = [{"uri": im.get("uri"), "w": im.get("width"), "h": im.get("height"),
                 "type": im.get("type")} for im in detail.get("images", [])]
        out.append({"id": rid, "basic": basic, "detail": {
            "title": detail.get("title"),
            "artists": [a["name"] for a in detail.get("artists", [])],
            "labels": [{"name": l["name"], "catno": l.get("catno")}
                       for l in detail.get("labels", [])],
            "year": detail.get("year"),
            "formats": detail.get("formats", []),
            "genres": detail.get("genres", []),
            "styles": detail.get("styles", []),
            "images": imgs,
            "tracklist": [{"pos": t.get("position", ""), "title": t.get("title", ""),
                           "dur": t.get("duration", "")} for t in tracks],
        }})
        n = len(tracks)
        big = max((im["w"] or 0) for im in imgs) if imgs else 0
        print(f"[{i:02d}/{len(items)}] {rid}  {n:2d} cuts  art {big}px  "
              f"{basic['artists'][0]['name'][:26]} - {basic['title'][:32]}", flush=True)
        time.sleep(1.1)

    json.dump({"user": USER, "count": len(out), "releases": out}, open(OUT, "w"),
              indent=1, ensure_ascii=False)
    print(f"wrote {OUT} ({os.path.getsize(OUT)//1024} KB)")


if __name__ == "__main__":
    main()
