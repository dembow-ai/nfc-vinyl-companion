#!/usr/bin/env python3
"""Static generator for the vinyl NFC shelf.

    records.json  ->  dist/index.html
                  ->  dist/r/<id>/index.html      (the page a tag opens)
                  ->  tags.csv                    (write sheet for the NFC writer)

No dependencies. Run:  python3 build.py
"""
import json, os, shutil, csv, sys, re, unicodedata

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
SRC = os.path.join(ROOT, "records.json")
ARTDIR = os.path.join(ROOT, "art")
MANIFEST = os.path.join(ROOT, "art_manifest.json")


def fnv(s: str) -> int:
    h = 2166136261
    for ch in s:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def art(rid: str) -> str:
    """Deterministic sleeve gradient from the record ID. Mirrors the JS in sleeve.html."""
    seed = fnv(rid)
    h1 = seed % 360
    h2 = (h1 + 40 + ((seed >> 7) % 150)) % 360
    h3 = (h1 + 185 + ((seed >> 13) % 60)) % 360
    x = 15 + ((seed >> 3) % 45)
    return (
        f"radial-gradient(105% 85% at {x}% {5 + ((seed >> 11) % 30)}%, hsl({h1} 62% 46%) 0%, transparent 58%),"
        f"radial-gradient(80% 70% at {100 - x + 10}% {25 + ((seed >> 5) % 35)}%, hsl({h2} 58% 40%) 0%, transparent 55%),"
        f"linear-gradient({(seed % 70) + 145}deg, hsl({h1} 30% 12%), hsl({h2} 34% 8%))"
    )


def fmt(b):
    return f"{b:.0f}" if float(b).is_integer() else f"{b:.1f}"


def bpm_range(rec):
    vals = [t["bpm"] for s in rec["sides"].values() for t in s if t.get("bpm")]
    if not vals:
        return ""
    lo, hi = min(vals), max(vals)
    return f"{fmt(lo)} BPM" if lo == hi else f"{fmt(lo)}–{fmt(hi)} BPM"


def art_info(rec, manifest):
    """Return (mode, url, lqip_b64). Full-bleed only when the source can carry it."""
    m = manifest.get(rec["id"]) or {}
    w = m.get("w", 0)
    if not w:
        return "full", "", ""
    lqip_path = os.path.join(ARTDIR, f'{rec["id"]}-lqip.txt')
    lqip = open(lqip_path).read().strip() if os.path.exists(lqip_path) else ""
    mode = "full" if w >= 1000 else "inset"
    # sleeve pages live at /r/<id>/ so the art sits two levels up
    return mode, f'../../art/{rec["id"]}.jpg', lqip


def render_sleeve(site, rec, tpl, manifest):
    title = f'{rec["artist"]} — {rec["title"]}'
    desc = " · ".join(filter(None, [rec.get("label"), str(rec.get("year") or ""),
                                    bpm_range(rec)]))
    mode, url, lqip = art_info(rec, manifest)
    base = site.get("base_url", "").rstrip("/")
    return (tpl
            .replace("__PAGE_TITLE__", title)
            .replace("__PAGE_DESC__", desc)
            .replace("__ART_MODE__", mode)
            .replace("__ART_URL__", url)
            .replace("__LQIP_B64__", lqip)
            .replace("__ART_ABS__", f"{base}/art/{rec['id']}.jpg" if url else "")
            .replace("__RECORD_JSON__", json.dumps(rec, ensure_ascii=False)))


INDEX = """<!doctype html>
<html lang="en"><head>
<link rel="icon" href="data:,">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#08080b">
<title>__TITLE__</title>
<style>
:root{--bg:#08080b;--ink:#f3f1eb;--ink2:rgba(243,241,235,.55);--ink3:rgba(243,241,235,.3);
--mono:ui-monospace,"SF Mono",SFMono-Regular,Menlo,monospace}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--ink);min-height:100dvh;
font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",Arial,sans-serif;
-webkit-font-smoothing:antialiased;padding:34px 20px 60px;
padding-top:calc(34px + env(safe-area-inset-top))}
.wrap{max-width:820px;margin:0 auto}
.kicker{font:500 9.5px/1 var(--mono);letter-spacing:.2em;color:var(--ink3);margin-bottom:14px}
h1{font-size:34px;line-height:1.02;letter-spacing:-.035em;font-weight:600;margin-bottom:8px}
h1 em{font-style:italic;font-weight:400}
.count{font:500 9.5px/1 var(--mono);letter-spacing:.14em;color:var(--ink3);margin-bottom:34px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:22px 16px}
a.card{text-decoration:none;color:inherit;display:block}
a.card .ar{aspect-ratio:1;border-radius:10px;position:relative;overflow:hidden;
box-shadow:0 18px 40px -22px #000,0 0 0 1px rgba(255,255,255,.07);
transition:transform .22s cubic-bezier(.2,.7,.3,1)}
a.card:hover .ar{transform:translateY(-3px)}
a.card .ar::after{content:"";position:absolute;inset:0;
background:radial-gradient(120% 90% at 50% 120%,rgba(0,0,0,.6),transparent 60%)}
.card .who{font:500 9px/1.5 var(--mono);letter-spacing:.14em;text-transform:uppercase;
color:var(--ink3);margin:11px 0 3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card .what{font-size:13.5px;font-weight:500;letter-spacing:-.01em;line-height:1.25;
margin-bottom:4px}
.card .tag{font:500 9.5px/1 var(--mono);letter-spacing:.06em;color:var(--ink3)}
.card .tag .na{color:var(--ink3);opacity:.5;font-style:italic;letter-spacing:.02em}
.launch{position:fixed;inset:0;z-index:50;display:flex;align-items:center;justify-content:center;
background:rgba(6,6,9,.82);-webkit-backdrop-filter:blur(6px);backdrop-filter:blur(6px);
opacity:0;transition:opacity .25s;padding:20px}
.launch.on{opacity:1}
.lcard{width:100%;max-width:380px;background:#0c0c11;border-radius:18px;padding:26px 24px 18px;
box-shadow:0 40px 100px -40px #000,0 0 0 1px rgba(255,255,255,.07)}
.lkick{font:500 9px/1 var(--mono);letter-spacing:.18em;color:var(--ink3);margin-bottom:14px}
.ltitle{font-size:19px;line-height:1.15;font-weight:600;letter-spacing:-.02em;margin-bottom:10px}
.lbody{font-size:12.5px;line-height:1.6;color:var(--ink2);margin-bottom:20px}
.lbtn{width:100%;min-height:44px;border:0;border-radius:999px;background:#6de3a8;color:#06120c;
font:500 10px/1 var(--mono);letter-spacing:.16em;text-transform:uppercase;cursor:pointer}
.lbtn:active{transform:scale(.985)}
.lnote{font:500 8.5px/1.4 var(--mono);letter-spacing:.1em;color:var(--ink3);margin-top:12px;
text-align:center;text-transform:uppercase}
</style></head>
<body><div class="wrap">
<div class="kicker">__OWNER__ · NFC SHELF</div>
<h1>__TITLE_HTML__</h1>
<div class="count">__COUNT__ RECORDS · TAP ANY SLEEVE</div>
<div class="grid">
__CARDS__
</div></div>
<div class="launch" id="launch" hidden>
  <div class="lcard">
    <div class="lkick">FIRST VISIT</div>
    <div class="ltitle" id="ltitle"></div>
    <div class="lbody" id="lbody"></div>
    <button class="lbtn" id="lbtn">got it</button>
    <div class="lnote">shown once per browser · tap any sleeve to start</div>
  </div>
</div>
<script>
(function(){
  var l = document.getElementById('launch');
  if (!l) return;
  var seen = false;
  try { seen = !!localStorage.getItem('vinyl_seen'); } catch (e) {}
  if (seen) return;
  /* capability first, agent second: fingerprint browsers that spoof an
     iPhone get judged by what they can actually do, not what they claim */
  var canWrite = typeof window.NDEFReader !== 'undefined';
  var isIOS = /iPhone|iPad|iPod/i.test(navigator.userAgent) ||
              (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  var t = canWrite
    ? {h:"this site writes the tags too",
       b:"open any sleeve and hit write — hold an NTAG sticker to the back of the phone when it asks. iphones can't write from a browser (apple's wall), but they read everything in the background, so a tag written here plays on every phone."}
    : isIOS
    ? {h:"hold a sleeve's sticker to the top of your phone",
       b:"ios reads it in the background — a notification appears, tap it, and the record opens. nothing to install, nothing to sign up for. every sleeve page also has a tempo counter: hold the phone toward the speaker while it plays and it counts the beat with you."}
    : {h:"the crate lives here, the tags live in the world",
       b:"browse the crate, open a sleeve, and put its url on a sticker with any nfc writer. after that, any phone that taps the sleeve lands on its page — no app, no account."};
  document.getElementById('ltitle').textContent = t.h;
  document.getElementById('lbody').textContent = t.b;
  l.hidden = false;
  requestAnimationFrame(function(){ l.classList.add('on'); });
  function dismiss(){
    l.classList.remove('on');
    try { localStorage.setItem('vinyl_seen', '1'); } catch (e) {}
    setTimeout(function(){ l.hidden = true; }, 260);
  }
  document.getElementById('lbtn').addEventListener('click', dismiss);
  l.addEventListener('click', function(e){ if (e.target === l) dismiss(); });
})();
</script>
</body></html>
"""

CARD = ('<a class="card" href="{href}">'
        '<div class="ar" style="{style}"></div>'
        '<div class="who">{artist}</div>'
        '<div class="what">{title}</div>'
        '<div class="tag">{tag}</div></a>')


def card_tag(rec):
    """Never render a dangling separator. A record with no analysis says so
    instead of showing a lone '·' that reads like a bug."""
    bpm = bpm_range(rec)
    first = next(iter(rec["sides"].values()), [])
    k = first[0] if first else {}
    key = cut_key(k)
    parts = [p for p in (bpm, key) if p]
    if not parts:
        return '<span class="na">not analysed</span>'
    return " · ".join(parts)


def openkey(k, m):
    """Camelot number + Camelot letter -> Open Key. Never paste the number through:
    11A is 4m, and a bare '11m' would be a different key entirely."""
    from openkey import camelot_to_open
    return (camelot_to_open(f"{k}{m}") if k and m else "") or ""


def cut_key(cut):
    """Whatever the row's shape, one spelling for the page."""
    from openkey import display
    return display(cut)


def card_style(rec, manifest):
    if (manifest.get(rec["id"]) or {}).get("w", 0):
        return (f'background-image:url(art/{rec["id"]}.jpg);'
                'background-size:cover;background-position:center')
    return f'background:{art(rec["id"])}'


def slugify(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-zA-Z0-9]+", "-", s.lower()).strip("-")


def slug_for(rec, taken):
    """artist-title, readable and shareable. Collisions get the id's tail so a
    self-titled record never silently overwrites another."""
    slug = rec.get("slug") or "-".join(
        p for p in (slugify(rec.get("artist")), slugify(rec.get("title"))) if p) or "record"
    if slug in taken:
        slug = f"{slug}-{str(rec['id'])[-4:]}"
        n = 2
        while slug in taken:
            slug = f"{slug_for(rec, taken)}-{n}"
            n += 1
    taken.add(slug)
    return slug


def main():
    data = json.load(open(SRC))
    site, records = data["site"], data["records"]
    casts = [c for r in records for s in r["sides"].values() for c in s]
    total = len(casts)
    analysed = sum(1 for c in casts if c.get("bpm"))
    tpl = open(os.path.join(ROOT, "templates", "sleeve.html")).read()
    manifest = json.load(open(MANIFEST)) if os.path.exists(MANIFEST) else {}

    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    os.makedirs(DIST)
    if os.path.isdir(ARTDIR):
        shutil.copytree(ARTDIR, os.path.join(DIST, "art"))

    cards, slugs, taken = [], {}, set()
    for rec in records:
        slug = slug_for(rec, taken)
        slugs[rec["id"]] = slug
        d = os.path.join(DIST, str(rec["id"]))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w") as f:
            f.write(render_sleeve(site, rec, tpl, manifest))

        first = next(iter(rec["sides"].values()), [])
        k = first[0] if first else {}
        cards.append(CARD.format(
            href=f"/{rec['id']}/", style=card_style(rec, manifest),
            artist=rec.get("artist", ""), title=rec.get("title", ""),
            tag=card_tag(rec)))

    # persist slugs so the bot, add_record and tags.csv all agree on one URL
    changed = False
    for rec in records:
        if rec.get("slug") != slugs[rec["id"]]:
            rec["slug"] = slugs[rec["id"]]
            changed = True
    if changed:
        json.dump(data, open(SRC, "w"), indent=1, ensure_ascii=False)
        shutil.copy(SRC, SRC + ".bak")

    html = (INDEX
            .replace("__TITLE__", site.get("title", "Records"))
            .replace("__TITLE_HTML__", site.get("title_html", site.get("title", "Records")))
            .replace("__OWNER__", site.get("owner", ""))
            .replace("__COUNT__", str(len(records)))
            .replace("TAP ANY SLEEVE", f"{analysed}/{total} CUTS ANALYSED")
            .replace("__CARDS__", "\n".join(cards)))
    open(os.path.join(DIST, "index.html"), "w").write(html)

    # Pages honours _headers: art rarely changes and never inline-mutates, pages must not be cached
    with open(os.path.join(DIST, "_headers"), "w") as f:
        f.write("/art/*\n  Cache-Control: public, max-age=604800\n\n"
                "/*.html\n  Cache-Control: public, max-age=0, must-revalidate\n")

    # id is canonical. /r/<id>/ and the artist-title slug both 301 to it, so any
    # tag already written or link already shared still lands on the page.
    with open(os.path.join(DIST, "_redirects"), "w") as f:
        for rec in records:
            s = slugs[rec["id"]]
            for old in (f"/r/{rec['id']}/", f"/r/{rec['id']}", f"/{s}/", f"/{s}"):
                f.write(f"{old} /{rec['id']}/ 301\n")

    base = site.get("base_url", "").rstrip("/")
    with open(os.path.join(ROOT, "tags.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tag_id", "url", "artist", "title", "bpm_range", "tracks"])
        for rec in records:
            w.writerow([rec["id"], f"{base}/{rec['id']}/", rec.get("artist", ""),
                        rec.get("title", ""), bpm_range(rec),
                        sum(len(s) for s in rec["sides"].values())])

    print(f"{len(records)} records -> {DIST}")

    # /write/ - the phone-side writer. One tag on screen at a time, so writing 33
    # doesn't mean squinting at a spreadsheet on a phone.
    import writepage, tempo
    sd = os.path.join(ROOT, "static")
    if os.path.isdir(sd):
        for f in os.listdir(sd):
            shutil.copy(os.path.join(sd, f), os.path.join(DIST, f))
    payload = [{"id": rec["id"], "url": f"{base}/{rec['id']}/",
                "artist": rec.get("artist", ""), "title": rec.get("title", ""),
                "bpm_range": bpm_range(rec),
                "tracks": sum(len(s) for s in rec["sides"].values())}
               for rec in records]
    with open(os.path.join(DIST, "tags.json"), "w") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    writepage.build(DIST, payload)
    tempo.build(DIST)
    for rec in records[:3]:
        print(f"  {base}/{rec['id']}/")
    print(f"write sheet -> {os.path.join(ROOT, 'tags.csv')}")


if __name__ == "__main__":
    main()
