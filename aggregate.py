#!/usr/bin/env python3
"""Essentia results -> a comparison sheet you can hold next to Rekordbox.

Dedupes the same audio matched under several folders (identical analysis = same
file), parses side/track off the filename, and writes:

    results/essentia_bpm_key.csv    spreadsheet / diffable
    results/essentia_compare.html   open in a browser, Rekordbox column blank

    .venv/bin/python aggregate.py
"""
import csv, html, json, os, re
from collections import defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "results")
LOW_CONF = 1.0          # Essentia multifeature confidence; below this, don't trust it
SIDE_RE = re.compile(r"(?:^|[^A-Za-z0-9])([AB]\d{1,2})(?:[^0-9]|$)")
NUM_RE = re.compile(r"^(\d{1,2})[\s._-]+([AB]\d{1,2})?")


def pos_of(name):
    stem = os.path.splitext(name)[0]
    m = SIDE_RE.search(stem.upper())
    if m:
        return m.group(1)
    m = NUM_RE.match(stem)
    if m:
        return (m.group(2) or f"#{int(m.group(1))}").upper()
    return ""


def main():
    records = {r["id"]: r for r in json.load(open(os.path.join(ROOT, "records.json")))["records"]}
    rows, seen, errors = [], set(), []

    for line in open(os.path.join(ROOT, "analysis.jsonl")):
        try:
            d = json.loads(line)
        except Exception:
            continue
        rid = d["record"]
        if not d.get("ok"):
            errors.append(d)
            continue
        sig = (rid, d["bpm"], d["openkey"], d["bpm_conf"], d["key_strength"])
        if sig in seen:                      # same audio via another folder
            continue
        seen.add(sig)
        rec = records.get(rid, {})
        rows.append({
            "record": f'{rec.get("artist","?")} — {rec.get("title","?")}',
            "pos": pos_of(d["file"]),
            "file": d["file"],
            "bpm": d["bpm"],
            "openkey": d["openkey"],
            "camelot": d["camelot"],
            "musical": d["musical"],
            "bpm_conf": d["bpm_conf"],
            "key_strength": d["key_strength"],
            "low": d["bpm_conf"] < LOW_CONF,
            "path": d["path"],
        })

    rows.sort(key=lambda r: (r["record"].lower(), r["pos"]))
    os.makedirs(OUT, exist_ok=True)

    csv_path = os.path.join(OUT, "essentia_bpm_key.csv")
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["record", "pos", "file", "bpm", "openkey",
                                          "camelot", "musical", "bpm_conf", "key_strength",
                                          "path"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    low = sum(1 for r in rows if r["low"])
    by_rec = defaultdict(int)
    for r in rows:
        by_rec[r["record"]] += 1

    trs = []
    for r in rows:
        cls = ' class="lo"' if r["low"] else ""
        trs.append(
            f"<tr{cls}><td class=rec>{html.escape(r['record'])}</td><td class=pos>{r['pos']}</td>"
            f"<td class=file>{html.escape(r['file'][:62])}</td>"
            f"<td class=big>{r['bpm']}</td><td class=big>{r['openkey']}</td>"
            f"<td class=dim>{r['camelot']} · {html.escape(r['musical'])}</td>"
            f"<td class=dim>{r['bpm_conf']}</td><td class=rb></td></tr>")

    doc = f"""<!doctype html><meta charset=utf-8><title>Essentia — BPM / key</title>
<style>
:root{{--bg:#0b0b0c;--fg:#f2f2f0;--dim:#7c7c78;--line:#1e1e20;--hi:#d8f26a}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:13px/1.45 ui-sans-serif,-apple-system,system-ui,sans-serif}}
header{{padding:26px 24px 14px;border-bottom:1px solid var(--line)}}
h1{{margin:0 0 6px;font-size:19px;font-weight:600;letter-spacing:-.01em}}
.sub{{color:var(--dim);font-size:12px}}
.stats{{display:flex;gap:26px;margin-top:14px;font-size:12px;color:var(--dim)}}
.stats b{{color:var(--fg);font-weight:600}}
table{{width:100%;border-collapse:collapse}}
th{{text-align:left;font-size:10.5px;letter-spacing:.09em;text-transform:uppercase;color:var(--dim);
   font-weight:500;padding:11px 10px;border-bottom:1px solid var(--line);position:sticky;top:0;background:var(--bg)}}
td{{padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}}
tr.lo td{{background:#161208}}
tr.lo td.big{{color:#e8b84b}}
.rec{{width:22%;color:var(--dim)}}
.pos{{width:44px;color:var(--fg);font-variant-numeric:tabular-nums}}
.file{{width:32%;color:#b9b9b4}}
.big{{font-size:15px;font-variant-numeric:tabular-nums}}
.dim{{color:var(--dim);font-variant-numeric:tabular-nums}}
.rb{{width:15%;border-left:1px dashed #2a2a2e}}
footer{{padding:16px 24px 40px;color:var(--dim);font-size:11.5px}}
</style>
<header>
<h1>Essentia — 109 files, deduped</h1>
<div class=sub>Independent of Rekordbox. Amber rows = low tempo confidence, treat as suspect.</div>
<div class=stats>
<span><b>{len(rows)}</b> unique tracks</span><span><b>{len(by_rec)}</b> records</span>
<span><b>{low}</b> low-confidence</span><span><b>{len(errors)}</b> failed</span>
</div>
</header>
<table><thead><tr><th>Record</th><th>Side</th><th>File</th><th>BPM</th><th>Open&nbsp;Key</th>
<th>Camelot · musical</th><th>Conf</th><th>Rekordbox</th></tr></thead><tbody>
{''.join(trs)}
</tbody></table>
<footer>Threshold: BPM confidence &lt; {LOW_CONF} flagged. Right column is blank on purpose — read Rekordbox's values across.</footer>
"""
    html_path = os.path.join(OUT, "essentia_compare.html")
    open(html_path, "w").write(doc)

    print(f"{len(rows)} unique tracks across {len(by_rec)} records ({low} low-conf, {len(errors)} failed)")
    print(csv_path)
    print(html_path)


if __name__ == "__main__":
    main()
