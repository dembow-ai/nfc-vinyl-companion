#!/usr/bin/env python3
"""Emit a single self-contained crate index for Modulify (write_file target).

No build step, no binaries to upload: cover art is referenced from the existing
vinyl.bonkdj.com/art/ origin, so one HTML file carries the whole page.

    /usr/bin/python3 modulify_page.py   ->  out/modulify-index.html
"""
import html, json, os

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "out")
ART = "https://vinyl.bonkdj.com/art/{id}.jpg"


def bpm_range(rec):
    v = [c["bpm"] for s in rec["sides"].values() for c in s if c.get("bpm")]
    if not v:
        return ""
    lo, hi = min(v), max(v)
    return f"{lo:.0f}" if lo == hi else f"{lo:.0f}–{hi:.0f}"


def first_key(rec):
    for s in rec["sides"].values():
        for c in s:
            if c.get("openkey"):
                return c["openkey"]
    return ""


def build():
    data = json.load(open(os.path.join(ROOT, "records.json")))
    recs = data["records"]
    casts = [c for r in recs for s in r["sides"].values() for c in s]
    total, done = len(casts), sum(1 for c in casts if c.get("bpm"))

    cards = []
    for r in recs:
        bpm, key = bpm_range(r), first_key(r)
        meta = " · ".join(x for x in (f"{bpm} BPM" if bpm else "", key) if x) \
               or "not analysed"
        cards.append(f"""      <a class="card" href="https://vinyl.bonkdj.com/{r['id']}/">
        <div class="art" style="background-image:url('{ART.format(id=r['id'])}')"></div>
        <div class="who">{html.escape(r.get('artist',''))}</div>
        <div class="what">{html.escape(r.get('title',''))}</div>
        <div class="meta">{html.escape(meta)}</div>
      </a>""")

    page = f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#141110">
<title>Vinyl crate — {len(recs)} records</title>
<style>
:root{{--ground:#141110;--ink:#f0e9df;--dim:#8b8177;--accent:#b05a52;
  --mono:ui-monospace,"SF Mono",Menlo,monospace;
  --sans:"Helvetica Neue",Helvetica,Arial,sans-serif}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:var(--ground);color:var(--ink);font-family:var(--sans);
  -webkit-font-smoothing:antialiased;padding:34px 20px 60px}}
.wrap{{max-width:1040px;margin:0 auto}}
.top{{display:flex;justify-content:space-between;align-items:flex-end;gap:20px;
  border-bottom:1px solid #2a2522;padding-bottom:16px;margin-bottom:26px}}
h1{{font-size:44px;line-height:.92;letter-spacing:-.04em;font-weight:600}}
h1 em{{font-family:Georgia,serif;font-style:italic;font-weight:400;color:var(--accent)}}
.stat{{font-family:var(--mono);font-size:9px;letter-spacing:.18em;text-transform:uppercase;
  color:var(--dim);text-align:right;line-height:1.7}}
.stat b{{color:var(--ink);font-weight:500}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:26px 20px}}
.card{{text-decoration:none;color:inherit;display:block}}
.art{{aspect-ratio:1;background-size:cover;background-position:center;
  background-color:#1c1816;transition:transform .4s cubic-bezier(.22,1,.36,1),filter .4s}}
.card:hover .art{{transform:scale(1.025);filter:saturate(1.1)}}
.who{{font-family:var(--mono);font-size:8.5px;letter-spacing:.16em;text-transform:uppercase;
  color:var(--dim);margin-top:11px}}
.what{{font-size:14.5px;letter-spacing:-.012em;line-height:1.22;margin-top:5px}}
.meta{{font-family:var(--mono);font-size:9px;letter-spacing:.1em;color:var(--accent);
  margin-top:7px;font-variant-numeric:tabular-nums}}
.note{{margin-top:38px;font-family:var(--mono);font-size:8.5px;letter-spacing:.12em;
  color:#4d4641;text-transform:uppercase}}
@media (max-width:520px){{
  body{{padding:24px 16px 44px}}
  h1{{font-size:32px}}
  .grid{{grid-template-columns:repeat(2,1fr);gap:20px 14px}}
}}
</style></head><body>
<div class="wrap">
  <div class="top">
    <h1>the crate<br><em>{len(recs)} records</em></h1>
    <div class="stat">tap a sleeve<br><b>{done}/{total}</b> cuts analysed</div>
  </div>
  <div class="grid">
{chr(10).join(cards)}
  </div>
  <div class="note">sleeve pages · nfc · bpm + open key on vinyl.bonkdj.com</div>
</div>
</body></html>"""

    os.makedirs(OUT, exist_ok=True)
    p = os.path.join(OUT, "modulify-index.html")
    open(p, "w").write(page)
    print(f"{len(recs)} records -> {p} ({len(page)} bytes)")
    return p


if __name__ == "__main__":
    build()
