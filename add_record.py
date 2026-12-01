#!/usr/bin/env python3
"""Add one record to the crate and publish it - the whole pipeline in one call.

    python3 add_record.py https://www.discogs.com/release/123456
    python3 add_record.py 123456
    python3 add_record.py --image ~/Desktop/cover.jpg      (Discogs lookup by photo)

Steps: resolve -> fetch Discogs release -> append records.json -> art -> build ->
deploy -> print the sleeve URL and the exact NFC payload.

This is the function a Telegram bot would call. Everything it needs is here, so
the bot layer stays a thin wrapper: parse a URL or photo, shell out to this,
reply with the result.
"""
import json, os, re, subprocess, sys, time
from urllib.parse import quote

ROOT = os.path.dirname(os.path.abspath(__file__))
REC = os.path.join(ROOT, "records.json")
UA = "vinyl-tags/1.0 +https://vinyl.bonkdj.com"


def env(key):
    for line in open(os.path.join(ROOT, ".env")):
        m = re.match(rf'^\s*{key}\s*=\s*"?([^"\n]+)"?', line)
        if m:
            return m.group(1).strip()
    return None


TOKEN = env("DISCOGS_TOKEN")


def api(path, params=""):
    url = f"https://api.discogs.com{path}"
    if params:
        url += ("&" if "?" in url else "?") + params
    out = subprocess.run(
        ["curl", "-s", "-H", f"User-Agent: {UA}",
         "-H", f"Authorization: Discogs token={TOKEN}", url],
        capture_output=True, text=True, timeout=40).stdout
    try:
        return json.loads(out)
    except Exception:
        raise SystemExit(f"discogs returned non-JSON: {out[:200]}")


def release_id(arg):
    m = re.search(r"/release/(\d+)", arg) or re.match(r"^(\d+)$", arg.strip())
    if not m:
        raise SystemExit("expected a discogs release url or id")
    return m.group(1)


def sides_from(release):
    """Discogs tracklist -> {side: [{n, title}]}, dropping non-vinyl positions."""
    sides, cur = {}, None
    for t in release.get("tracklist", []):
        pos = (t.get("position") or "").strip()
        if not pos or t.get("type_") == "heading":
            continue
        side = pos[0].upper()
        if not re.match(r"^[A-Z]$", side):
            side = "A"
        sides.setdefault(side, []).append({"n": pos, "title": t.get("title", "").strip()})
    return sides


def deploy():
    """Push dist/ to Cloudflare Pages using wrangler's stored OAuth token."""
    import glob
    tok = None
    for p in glob.glob(os.path.expanduser("~/Library/Preferences/.wrangler/config/default.toml")):
        m = re.search(r'oauth_token\s*=\s*"([^"]+)"', open(p).read())
        if m:
            tok = m.group(1)
    if not tok:
        print("  deploy: no wrangler oauth token found")
        return False
    r = subprocess.run(
        ["npx", "--yes", "wrangler", "pages", "deploy", "dist",
         "--project-name", "vinyl", "--commit-dirty=true"],
        cwd=ROOT, capture_output=True, text=True,
        env={**os.environ, "CLOUDFLARE_API_TOKEN": tok}, timeout=300)
    ok = "Deployment complete" in r.stdout
    print(f"  deploy: {'ok' if ok else 'FAILED'}")
    return ok


def main():
    args = [a for a in sys.argv[1:]]
    if not args:
        raise SystemExit(__doc__)

    if args[0] == "--image":
        # cover photo -> Discogs search. Text search on the label/catno works
        # better than image similarity; the bot supplies whichever it has.
        raise SystemExit("image path: run with a discogs url for now - see pipeline notes")

    rid = release_id(args[0])
    rel = api(f"/releases/{rid}")
    if rel.get("message"):
        raise SystemExit(f"discogs: {rel['message']}")

    doc = json.load(open(REC))
    if any(str(r["id"]) == rid for r in doc["records"]):
        print(f"already in collection: {rid}")
        return
    dry = "--dry" in sys.argv

    artist = ", ".join(a.get("name", "") for a in rel.get("artists", []) if a.get("name"))
    labels = rel.get("labels") or [{}]
    fmts = rel.get("formats") or [{}]
    fmt = "Vinyl"
    if fmts:
        bits = [fmts[0].get("name")] + fmts[0].get("descriptions", [])
        fmt = " · ".join(b for b in bits if b)

    rec = {
        "id": rid,
        "artist": artist,
        "title": rel.get("title", ""),
        "label": labels[0].get("name", ""),
        "cat": labels[0].get("catno", ""),
        "year": int(rel.get("year") or 0),
        "format": fmt,
        "crate": "",
        "links": {"discogs": f"https://www.discogs.com/release/{rid}"},
        "sides": sides_from(rel),
        "art": f"art/{rid}.jpg",
    }
    if dry:
        print(json.dumps(rec, indent=1, ensure_ascii=False)[:900])
        print("\n[dry run - nothing written]")
        return

    doc["records"].append(rec)
    json.dump(doc, open(REC, "w"), indent=1, ensure_ascii=False)
    print(f"added: {artist} — {rec['title']} ({len(sum(rec['sides'].values(), []))} cuts)")

    # art, build, deploy — unless the caller is batching several imports, in
    # which case one build and one deploy at the end is far cheaper
    if "--no-post" in sys.argv:
        print("  [batched] skipped art/build/deploy")
        return

    for step in (["fetch_art.py"], ["build.py"]):
        r = subprocess.run([sys.executable, *step], cwd=ROOT, capture_output=True, text=True)
        print(f"  {step[0]}: exit {r.returncode} {r.stdout.strip().splitlines()[-1:] or ''}")
    deploy()

    url = f"https://vinyl.bonkdj.com/{rid}/"
    print(f"\nsleeve : {url}")
    print(f"nfc    : {url}")
    print(f"tag id : {rid}")


if __name__ == "__main__":
    main()
