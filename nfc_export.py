#!/usr/bin/env python3
"""Emit per-tag payload files plus a printable label sheet.

Two low-tech automations that work today with no extra hardware:
  out/tag-<id>.txt   one file per record, just the URL (paste/AirDrop target)
  out/labels.html    printable sheet: artist, title, URL, tick box

    /usr/bin/python3 nfc_export.py
"""
import html, json, os, shutil

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "out")


def main():
    tags = json.load(open(os.path.join(ROOT, "dist", "tags.json")))
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)

    for t in tags:
        with open(os.path.join(OUT, f"tag-{t['id']}.txt"), "w") as f:
            f.write(t["url"] + "\n")

    rows = "\n".join(
        f'<tr><td class="n">{i:02}</td>'
        f'<td><div class="a">{html.escape(t["artist"])}</div>'
        f'<div class="t">{html.escape(t["title"])}</div></td>'
        f'<td class="u">{html.escape(t["url"].replace("https://vinyl.bonkdj.com", ""))}</td>'
        f'<td class="b">{html.escape(t.get("bpm_range") or "—")}</td>'
        f'<td class="k">☐</td></tr>'
        for i, t in enumerate(tags, 1))

    page = f"""<!doctype html><html><head><meta charset="utf-8">
<title>Vinyl tag sheet</title>
<style>
:root{{--ink:#111;--dim:#777;--line:#ddd}}
body{{font:13px/1.4 -apple-system,Helvetica,sans-serif;color:var(--ink);margin:28px}}
h1{{font-size:15px;letter-spacing:.08em;text-transform:uppercase;margin:0 0 4px}}
p.sub{{color:var(--dim);margin:0 0 16px;font-size:11px}}
table{{width:100%;border-collapse:collapse}}
th{{text-align:left;font:600 9px/1 -apple-system,sans-serif;letter-spacing:.1em;
text-transform:uppercase;color:var(--dim);padding:0 4px 6px;border-bottom:1px solid var(--ink)}}
td{{padding:7px 4px;border-bottom:1px solid var(--line);vertical-align:top}}
.n{{width:26px;color:var(--dim);font-variant-numeric:tabular-nums}}
.a{{font-weight:600}}
.t{{color:var(--dim)}}
.u{{font-family:ui-monospace,Menlo,monospace;font-size:10.5px;color:#444;white-space:nowrap}}
.b{{font-family:ui-monospace,Menlo,monospace;font-size:10.5px;white-space:nowrap}}
.k{{width:22px;font-size:15px}}
@media print{{body{{margin:0}} tr{{page-break-inside:avoid}}}}
</style></head><body>
<h1>Vinyl — NFC tag sheet</h1>
<p class="sub">{len(tags)} tags · write <b>https://vinyl.bonkdj.com</b> + the path shown
· NTAG215 · tick only after reading the tag back</p>
<table>
<thead><tr><th></th><th>Release</th><th>Path</th><th>BPM</th><th></th></tr></thead>
<tbody>{rows}</tbody></table>
</body></html>"""
    with open(os.path.join(OUT, "labels.html"), "w") as f:
        f.write(page)

    print(f"{len(tags)} payload files + labels.html -> {OUT}")
    print("open: open out/labels.html   (Cmd-P for the paper copy)")


if __name__ == "__main__":
    main()
