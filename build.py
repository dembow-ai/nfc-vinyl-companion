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

# NFC features (the /write/ writer, the sleeve chip label, the sticker guide)
# are backstage. Admin unlocks per browser with a one-time visit to /#nfc-on.
# Rollout = flip this to True and rebuild.
NFC_PUBLIC = False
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
            .replace("__RECORD_JSON__", json.dumps(rec, ensure_ascii=False))
            .replace("__NFC__", "1" if NFC_PUBLIC else "0"))


INDEX = """<!doctype html>
<html lang="en"><head>
<link rel="icon" href="data:,">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#08080b">
<script>window.__NFC=__NFC__;</script>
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
.lstep .lkick{margin-bottom:12px}
.lin{width:100%;min-height:44px;border:1px solid rgba(255,255,255,.14);border-radius:11px;
background:rgba(255,255,255,.04);color:var(--ink);padding:0 14px;margin-bottom:12px;
font:500 13px/1 var(--mono);letter-spacing:.04em;outline:none;-webkit-appearance:none;appearance:none}
.lin:focus{border-color:rgba(109,227,168,.5)}
.lerr{font:500 9.5px/1.5 var(--mono);letter-spacing:.06em;color:#e3a86d;margin-top:10px;display:none}
.lerr.on{display:block}
.llink{display:block;font:500 10px/1 var(--mono);letter-spacing:.1em;color:#6de3a8;
text-decoration:none;margin-bottom:14px}
.dashrow{display:flex;gap:8px;margin:-18px 0 30px}
.dashrow button{min-height:34px;border:1px solid rgba(255,255,255,.12);border-radius:999px;
background:none;color:var(--ink2);padding:0 16px;cursor:pointer;
font:500 9px/1 var(--mono);letter-spacing:.12em;text-transform:uppercase}
.dashrow button:hover{color:var(--ink);border-color:rgba(255,255,255,.25)}
</style></head>
<body><div class="wrap">
<div class="kicker">__OWNER__ · NFC SHELF</div>
<h1 id="h1">__TITLE_HTML__</h1>
<div class="count" id="count">__COUNT__ RECORDS · TAP ANY SLEEVE</div>
<div class="grid" id="grid">
__CARDS__
</div></div>
<div class="launch" id="launch" hidden>
  <div class="lcard">
    <div class="lstep" id="sguide">
      <div class="lkick">FIRST VISIT</div>
      <div class="ltitle" id="ltitle"></div>
      <div class="lbody" id="lbody"></div>
      <button class="lbtn" id="lbtn">next</button>
      <div class="lnote">tap any sleeve to start</div>
    </div>
    <div class="lstep" id="sname" hidden>
      <div class="lkick">STEP 1 OF 2</div>
      <div class="ltitle">who is this crate for?</div>
      <div class="lbody">your discogs username — the crate pulls straight from your collection, record by record.</div>
      <input class="lin" id="luser" placeholder="discogs username" autocomplete="off" spellcheck="false">
      <button class="lbtn" id="luserbtn">next</button>
      <div class="lerr" id="lerr1"></div>
    </div>
    <div class="lstep" id="stoken" hidden>
      <div class="lkick">STEP 2 OF 2</div>
      <div class="ltitle">one discogs key, yours only</div>
      <div class="lbody">discogs.com → tap your avatar → settings → developers → personal access token → generate. paste it here. it never leaves this browser — the crate travels straight from discogs to you, no server in between.</div>
      <a class="llink" href="https://www.discogs.com/settings/developers" target="_blank" rel="noopener">open discogs developer settings ↗</a>
      <input class="lin" id="ltoken" type="password" placeholder="personal access token" autocomplete="off">
      <button class="lbtn" id="ltokenbtn">pull my records</button>
      <div class="lerr" id="lerr2"></div>
    </div>
    <div class="lstep" id="sprog" hidden>
      <div class="lkick">SYNCING</div>
      <div class="ltitle" id="lprog">pulling your crate…</div>
      <div class="lbody" id="lprogsub">page 1</div>
    </div>
  </div>
</div>
<script>
(function(){
  "use strict";
  var l = document.getElementById("launch");
  if (!l) return;
  function ls(k, v){
    try {
      if (v === null){ localStorage.removeItem(k); return null; }
      if (v === undefined) return localStorage.getItem(k);
      localStorage.setItem(k, v);
    } catch (e) {}
    return null;
  }
  /* nfc is backstage: __NFC__ bakes the rollout flag. /#nfc-on unlocks this
     browser as admin (one visit, remembered), /#nfc-off revokes. */
  if (location.hash === "#nfc-on"){ ls("vinyl_admin", "1"); history.replaceState(null, "", location.pathname); }
  if (location.hash === "#nfc-off"){ ls("vinyl_admin", null); history.replaceState(null, "", location.pathname); }
  var nfcOn = window.__NFC === 1 || ls("vinyl_admin") === "1";
  function el(id){ return document.getElementById(id); }
  function show(id){ ["sguide","sname","stoken","sprog"].forEach(function(s){ el(s).hidden = (s !== id); }); }
  function openL(){ l.hidden = false; requestAnimationFrame(function(){ l.classList.add("on"); }); }
  function closeL(){ l.classList.remove("on"); setTimeout(function(){ l.hidden = true; }, 260); }
  function err(id, msg){ var e = el(id); e.textContent = msg; e.classList.toggle("on", !!msg); }

  /* ---- dashboard path: vinyl.bonkdj.com/@name (also /u/name and #name) ---- */
  function pathUser(){
    var m = location.pathname.match(/^\/@([^\/]+)/) || location.pathname.match(/^\/u\/([^\/]+)/);
    if (m) return decodeURIComponent(m[1]);
    if (location.hash.length > 1) return decodeURIComponent(location.hash.slice(1));
    return null;
  }

  function card(a, t, tag, href, img){
    var a1 = document.createElement("a"); a1.className = "card"; a1.href = href; a1.target = "_blank"; a1.rel = "noopener";
    var ar = document.createElement("div"); ar.className = "ar";
    if (img) ar.style.backgroundImage = "url(" + img + ")"; else ar.style.background = "#16161c";
    var w = document.createElement("div"); w.className = "who"; w.textContent = a || "";
    var wh = document.createElement("div"); wh.className = "what"; wh.textContent = t || "";
    var tg = document.createElement("div"); tg.className = "tag"; tg.textContent = tag || "";
    a1.appendChild(ar); a1.appendChild(w); a1.appendChild(wh); a1.appendChild(tg);
    return a1;
  }

  function renderDash(){
    var user = ls("vinyl_user"), when = ls("vinyl_when");
    var recs = [];
    try { recs = JSON.parse(ls("vinyl_recs") || "[]"); } catch (e) {}
    if (!user || !recs.length) return false;
    var h1 = el("h1"), count = el("count"), grid = el("grid");
    h1.textContent = "";
    h1.appendChild(document.createTextNode(user));
    var em = document.createElement("em"); em.textContent = "'s crate"; h1.appendChild(em);
    count.textContent = recs.length + " RECORDS · SYNCED " + (when || "").slice(0, 10);
    grid.textContent = "";
    recs.forEach(function(r){
      grid.appendChild(card(r.a, r.t, [r.l, r.y].filter(Boolean).join(" · "),
        "https://www.discogs.com/release/" + r.id, r.c));
    });
    var row = document.createElement("div"); row.className = "dashrow";
    var sync = document.createElement("button"); sync.textContent = "sync again";
    sync.addEventListener("click", function(){ openL(); begin(el("ltoken").value || ls("vinyl_token")); });
    var out = document.createElement("button"); out.textContent = "sign out";
    out.addEventListener("click", function(){
      ["vinyl_user","vinyl_token","vinyl_recs","vinyl_when"].forEach(function(k){ ls(k, null); });
      location.reload();
    });
    row.appendChild(sync); row.appendChild(out);
    count.parentNode.insertBefore(row, count.nextSibling);
    return true;
  }

  async function pull(user, token, onp){
    var items = [], page = 1, pages = 1;
    while (page <= pages){
      var r = await fetch("https://api.discogs.com/users/" + encodeURIComponent(user)
        + "/collection/folders/0/releases?per_page=100&page=" + page,
        { headers: { Authorization: "Discogs token=" + token } });
      if (r.status === 401) throw new Error("token rejected — generate a fresh one at discogs.com/settings/developers");
      if (r.status === 404) throw new Error("no discogs user named " + user);
      if (!r.ok) throw new Error("discogs said " + r.status);
      var d = await r.json();
      pages = (d.pagination && d.pagination.pages) || 1;
      onp(page, pages);
      (d.releases || []).forEach(function(it){
        var b = it.basic_information || {};
        items.push({ id: b.id, t: b.title || "", a: (b.artists || []).map(function(x){ return x.name; }).join(", "),
                     y: b.year || "", c: b.thumb || "", l: (b.labels || []).map(function(x){ return x.name; }).join(", ") });
      });
      page++;
    }
    return items;
  }

  var pulling = false;
  async function begin(token){
    var user = ls("vinyl_user");
    if (!user || !token || pulling) return;
    pulling = true;
    show("sprog"); openL();
    el("lprogsub").textContent = "page 1";
    try {
      var recs = await pull(user, token, function(p, n){
        el("lprogsub").textContent = "page " + p + " of " + n;
      });
      ls("vinyl_token", token);
      ls("vinyl_recs", JSON.stringify(recs));
      ls("vinyl_when", new Date().toISOString());
      closeL(); pulling = false;
      renderDash();
    } catch (e) {
      pulling = false;
      show("stoken");
      err("lerr2", e.message || "something went wrong — try again");
    }
  }

  /* ---- flow wiring ---- */
  var deviceGuideShown = false;
  var seen = ls("vinyl_seen");
  var hasSetup = ls("vinyl_user") && ls("vinyl_token") && ls("vinyl_recs");

  function deviceText(){
    if (!nfcOn) return {
      h: "a crate with its own pages",
      b: "browse the records, open any sleeve for its tempo, key and art. connect your discogs and your own collection travels with you — no app, no account on our side."
    };
    var canWrite = typeof window.NDEFReader !== "undefined";
    var isIOS = /iPhone|iPad|iPod/i.test(navigator.userAgent) ||
                (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    return canWrite
      ? { h: "this site writes the tags too",
          b: "open any sleeve and hit write — hold an NTAG sticker to the back of the phone when it asks. iphones can't write from a browser (apple's wall), but they read everything in the background, so a tag written here plays on every phone." }
      : isIOS
      ? { h: "hold a sleeve's sticker to the top of your phone",
          b: "ios reads it in the background — a notification appears, tap it, and the record opens. nothing to install, nothing to sign up for. every sleeve page also has a tempo counter: hold the phone toward the speaker while it plays and it counts the beat with you." }
      : { h: "the crate lives here, the tags live in the world",
          b: "browse the crate, open a sleeve, and put its url on a sticker with any nfc writer. after that, any phone that taps the sleeve lands on its page — no app, no account." };
  }

  var first = !hasSetup;
  if (first){
    var t = deviceText();
    el("ltitle").textContent = t.h; el("lbody").textContent = t.b;
    show("sguide"); openL();
  } else if (!renderDash()){
    openL(); show("sname");
  }

  el("lbtn").addEventListener("click", function(){
    ls("vinyl_seen", "1");
    var user = ls("vinyl_user");
    if (user && ls("vinyl_token")) { closeL(); return; }
    el("luser").value = user || el("luser").value;
    show("sname");
  });
  el("luserbtn").addEventListener("click", function(){
    var u = el("luser").value.trim();
    if (!u) { err("lerr1", "type your discogs username first"); return; }
    err("lerr1", "");
    ls("vinyl_user", u);
    el("ltoken").value = ls("vinyl_token") || "";
    show("stoken");
  });
  el("luser").addEventListener("keydown", function(e){ if (e.key === "Enter") el("luserbtn").click(); });
  el("ltokenbtn").addEventListener("click", function(){
    var tok = el("ltoken").value.trim();
    if (!tok) { err("lerr2", "paste the personal access token from discogs"); return; }
    err("lerr2", "");
    begin(tok);
  });
  el("ltoken").addEventListener("keydown", function(e){ if (e.key === "Enter") el("ltokenbtn").click(); });
  l.addEventListener("click", function(e){ if (e.target === l && deviceGuideShown) closeL(); });
  deviceGuideShown = true;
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
            .replace("__NFC__", "1" if NFC_PUBLIC else "0")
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
        # personal crates: vinyl.bonkdj.com/@username serves the index, whose
        # client reads the @name and renders that visitor's discogs pull.
        # The @ prefix cannot collide with /bpm, /art or the numeric sleeve ids.
        f.write("/@* /index.html 200\n")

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
    writepage.build(DIST, payload, nfc=NFC_PUBLIC)
    tempo.build(DIST)
    for rec in records[:3]:
        print(f"  {base}/{rec['id']}/")
    print(f"write sheet -> {os.path.join(ROOT, 'tags.csv')}")


if __name__ == "__main__":
    main()
