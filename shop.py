#!/usr/bin/env python3
"""Bake /shop/ — the seller shelf, straight from the Discogs inventory.

One authenticated pull per bake (the .env token, same as discogs_collect.py),
projected to the minimum: cover, title, artist, price, grading. Every card
links to the Discogs listing, where checkout happens — this page never takes
money, never holds stock, never touches a payment API. Zero backend kept:
the page is static until the next bake.

    python3 shop.py            # pull + bake dist/shop/index.html
    python3 shop.py --preview  # render with sample listings to /tmp, no fetch
"""
import html
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
USER = os.environ.get("DISCOGS_USER", "interfluve")
UA = "VinylTags/0.1 +https://github.com/interfluve-wav"
BASE = "https://vinyl.bonkdj.com"

with open(os.path.join(ROOT, ".env")) as f:
    TOKEN = f.read().split("=", 1)[1].strip()


def api(path, tries=3):
    url = path if path.startswith("http") else "https://api.discogs.com" + path
    for attempt in range(tries):
        r = subprocess.run(["curl", "-s", "--max-time", "30",
                            "-H", f"Authorization: Discogs token={TOKEN}",
                            "-H", f"User-Agent: {UA}", url],
                           capture_output=True, text=True)
        try:
            d = json.loads(r.stdout)
        except Exception:
            time.sleep(2 + attempt * 2)
            continue
        msg = d.get("message", "") if isinstance(d, dict) else ""
        if msg.lower().startswith("you are making requests too quickly"):
            time.sleep(10 * (attempt + 1))
            continue
        return d
    return None


def esc(s):
    return html.escape(str(s or ""))


def card(l):
    rel = l.get("release", {}) or {}
    img = esc(rel.get("thumb") or "")
    price = esc((l.get("price") or {}).get("formatted") or "")
    cond = " · ".join(p for p in (
        "media " + esc(l.get("condition")) if l.get("condition") else "",
        "sleeve " + esc(l.get("sleeve_condition")) if l.get("sleeve_condition") else "",
    ) if p)
    comment = (l.get("comments") or "").strip()
    href = f"https://www.discogs.com/sell/listing/{l.get('id')}"
    return f"""<a class="card" href="{href}" target="_blank" rel="noopener">
<div class="ar" style="background-image:url('{img}')"></div>
<div class="who">{esc(rel.get("artist"))}</div>
<div class="what">{esc(rel.get("description") or rel.get("title"))}</div>
<div class="tag">{esc(rel.get("label"))}{(" · " + esc(rel.get("year"))) if rel.get("year") else ""}</div>
<div class="meta"><span class="price">{price}</span>{('<span class="cond">' + cond + "</span>") if cond else ""}</div>
{('<div class="note">' + esc(comment[:90]) + "</div>") if comment else ""}
</a>"""


PAGE = """<!doctype html>
<html lang="en"><head>
<link rel="icon" href="data:,">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#08080b">
<title>the shop — __USER__</title>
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
.kicker a{color:var(--ink3);text-decoration:none;position:relative}
.kicker a::after{content:"";position:absolute;inset:-8px}
h1{font-size:34px;line-height:1.02;letter-spacing:-.035em;font-weight:600;margin-bottom:8px}
h1 em{font-style:italic;font-weight:400}
.count{font:500 9.5px/1 var(--mono);letter-spacing:.14em;color:var(--ink3);margin-bottom:34px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:22px 16px}
a.card{text-decoration:none;color:inherit;display:block}
a.card .ar{aspect-ratio:1;border-radius:10px;position:relative;overflow:hidden;background:#131318;
background-size:cover;background-position:center;
box-shadow:0 18px 40px -22px #000,0 0 0 1px rgba(255,255,255,.07)}
a.card .who{font:500 9px/1.5 var(--mono);letter-spacing:.14em;text-transform:uppercase;
color:var(--ink3);margin:11px 0 3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
a.card .what{font-size:13.5px;font-weight:500;letter-spacing:-.01em;line-height:1.25;margin-bottom:4px}
a.card .tag{font:500 9.5px/1 var(--mono);letter-spacing:.06em;color:var(--ink3);margin-bottom:6px}
.meta{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.price{font:600 15px/1 var(--mono);letter-spacing:-.03em;color:#6de3a8;font-variant-numeric:tabular-nums}
.cond{font:500 8.5px/1 var(--mono);letter-spacing:.08em;color:var(--ink3);text-transform:uppercase}
.note{font:500 9px/1.5 var(--mono);color:var(--ink3);margin-top:6px;letter-spacing:.04em}
.empty{border:1px dashed rgba(255,255,255,.14);border-radius:14px;padding:34px 24px;text-align:center}
.empty .t{font-size:15px;font-weight:600;margin-bottom:6px}
.empty .s{font:500 9.5px/1.7 var(--mono);letter-spacing:.08em;color:var(--ink3);text-transform:uppercase}
</style></head>
<body><div class="wrap">
<div class="kicker"><a href="/">← crate</a> · __USER__ · SHOP</div>
<h1>the <em>shop</em></h1>
<div class="count">__COUNT__</div>
__BODY__
</div></body></html>
"""


def render(user, listings):
    if listings:
        count = f"{len(listings)} RECORDS FOR SALE · CHECKOUT ON DISCOGS"
        body = '<div class="grid">\n' + "\n".join(card(l) for l in listings) + "\n</div>"
    else:
        count = "NOTHING ON THE SHELF RIGHT NOW"
        body = ('<div class="empty"><div class="t">the shelf is bare</div>'
                '<div class="s">records appear here the moment they are listed on discogs — '
                f"browse the crate meanwhile at {BASE}</div></div>")
    return (PAGE.replace("__USER__", esc(user)).replace("__COUNT__", count)
                .replace("__BODY__", body))


def fetch():
    items, page, pages = [], 1, 1
    while page <= pages:
        d = api(f"/users/{USER}/inventory?per_page=100&page={page}&status=for%20sale")
        if not d:
            break
        pages = (d.get("pagination") or {}).get("pages", 1)
        items += d.get("listings", [])
        page += 1
    return items


def main():
    if "--preview" in sys.argv:
        sample = [
            {"id": 3000001, "price": {"formatted": "$34.00"}, "condition": "Near Mint (NM or M-)",
             "sleeve_condition": "Very Good Plus (VG+)", "comments": "played twice, stored upright since",
             "release": {"id": 111, "description": "Fourier Dust", "artist": "Arkajo",
                         "label": "Upstairs//Downstairs", "year": 2026, "thumb": ""}},
            {"id": 3000002, "price": {"formatted": "$52.00"}, "condition": "Mint (M)",
             "sleeve_condition": "Mint (M)", "comments": "",
             "release": {"id": 222, "description": "Salt Echoes", "artist": "Aedis",
                         "label": "On Edge", "year": 2026, "thumb": ""}},
        ]
        out = "/tmp/shop_preview"
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "index.html"), "w") as f:
            f.write(render(USER, sample))
        print("preview -> /tmp/shop_preview/index.html")
        return
    listings = fetch()
    os.makedirs(os.path.join(DIST, "shop"), exist_ok=True)
    with open(os.path.join(DIST, "shop", "index.html"), "w") as f:
        f.write(render(USER, listings))
    print(f"shop baked: {len(listings)} listings -> dist/shop/index.html")


if __name__ == "__main__":
    main()
