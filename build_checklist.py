#!/usr/bin/env python3
"""Rank what still needs a human ear.

Joins Essentia (local analysis) with Beatport (via Exa) per disc position and
sorts each cut into:

  CONFLICT   both sources have a number and they genuinely disagree
  OCTAVE     disagree by exactly 2x/0.5x - tempo is known, level isn't
  LOWCONF    Essentia unsure (or errored) and Beatport has nothing
  UNVERIFIED Beatport doesn't carry it - nothing external to check against
  AGREE      both present and consistent

    python3 build_checklist.py
"""
import csv, html, json, os, re

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "results")
SIDE_RE = re.compile(r"(?:^|[^A-Za-z0-9])([AB]\d{1,2})(?:[^0-9]|$)")
NUM_RE = re.compile(r"^(\d{1,2})[\s._-]+([AB]\d{1,2})?")
LOW_CONF = 1.0


def pos_of(name):
    stem = os.path.splitext(name)[0]
    m = SIDE_RE.search(stem.upper())
    if m:
        return m.group(1)
    m = NUM_RE.match(stem)
    if m:
        return (m.group(2) or f"#{int(m.group(1))}").upper()
    return ""


def close(a, b, tol=0.015):
    return abs(a - b) / max(a, b) <= tol


def zoom(a, b, factor=2.0, tol=0.03):
    return abs(a / b - factor) <= tol or abs(b / a - factor) <= tol


def key_class(e, b):
    """same / relative (harmonically compatible) / different."""
    if not e or not b:
        return "unknown"
    if e == b:
        return "same"
    if e.rstrip("dm") == b.rstrip("dm"):
        return "relative"
    return "different"


def main():
    records = {r["id"]: r for r in json.load(open(os.path.join(ROOT, "records.json")))["records"]}

    # Essentia, deduped the same way the compare sheet does
    ess, seen = {}, set()
    for line in open(os.path.join(ROOT, "analysis.jsonl")):
        try:
            d = json.loads(line)
        except Exception:
            continue
        rid = d["record"]
        if not d.get("ok"):
            ess.setdefault(rid, {}).setdefault(pos_of(d["file"]), {
                "bpm": None, "openkey": None, "conf": None, "file": d["file"], "err": True})
            continue
        sig = (rid, d["bpm"], d["openkey"], d["bpm_conf"])
        if sig in seen:
            continue
        seen.add(sig)
        ess.setdefault(rid, {})[pos_of(d["file"])] = {
            "bpm": d["bpm"], "openkey": d["openkey"], "conf": d["bpm_conf"],
            "file": d["file"], "err": False}

    bp = {}
    bp_path = os.path.join(OUT, "beatport.json")
    if os.path.exists(bp_path):
        for r in json.load(open(bp_path)):
            for c in r.get("cuts", []):
                p = (c.get("pos") or "").upper()
                if p:
                    bp.setdefault(str(r["record"]), {})[p] = c

    def nz(s):
        s = re.sub(r"\(.*?\)|\[.*?\]", " ", s or "")
        return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()

    rows = []
    for rid, rec in records.items():
        e = ess.get(str(rid), {})
        b = bp.get(str(rid), {})

        b_by_title = {}
        for c in b.values():
            t = nz(c.get("disc_title", ""))
            if t:
                b_by_title[t] = c

        pairs, used_titles = [], set()
        for pos, ev in e.items():
            fname = nz(ev.get("file", ""))
            cands = [t for t in b_by_title if t and t in fname]
            bv = {}
            if cands:
                best = max(cands, key=len)      # "chasm pugilist remix" beats "chasm"
                bv = b_by_title[best]
                used_titles.add(best)
            pairs.append((pos, ev, bv))

        for t, c in b_by_title.items():          # Beatport-only cuts
            if t not in used_titles:
                pairs.append((c.get("pos", ""), {}, c))

        for pos, ev, bv in pairs:
            eb, bb = ev.get("bpm"), bv.get("bpm")
            ek, bk = ev.get("openkey"), bv.get("openkey")
            conf = ev.get("conf")
            kc = key_class(ek, bk)

            if ev.get("err"):
                cls, why = "LOWCONF", "Essentia failed on this file"
            elif eb and bb:
                if close(eb, bb):
                    cls = "AGREE" if kc in ("same", "relative") else "CONFLICT"
                    why = "tempo agrees" if cls == "AGREE" else f"tempo agrees, key {ek} vs {bk}"
                elif zoom(eb, bb):
                    cls, why = "OCTAVE", f"{eb} vs {bb} — 2x apart, tempo known"
                else:
                    cls, why = "CONFLICT", f"{eb} vs {bb}"
            elif eb and not bb:
                cls = "LOWCONF" if (conf is not None and conf < LOW_CONF) else "UNVERIFIED"
                why = f"Essentia only (conf {conf})" if cls == "LOWCONF" else "not on Beatport"
            elif bb and not eb:
                cls, why = "UNVERIFIED", "Beatport only"
            else:
                cls, why = "UNVERIFIED", "no data"

            rows.append({"record": f'{rec.get("artist")} — {rec.get("title")}',
                         "rid": rid, "pos": pos or bv.get("pos", ""), "cls": cls, "why": why,
                         "e_bpm": eb, "e_key": ek, "conf": conf,
                         "b_bpm": bb, "b_key": bk,
                         "title": bv.get("disc_title") or os.path.splitext(os.path.basename(ev.get("file", "")))[0],
                         "file": ev.get("file", "")})

    order = {"CONFLICT": 0, "OCTAVE": 1, "LOWCONF": 2, "UNVERIFIED": 3, "AGREE": 4}
    rows.sort(key=lambda r: (order[r["cls"]], r["record"].lower(), r["pos"]))
    need = [r for r in rows if r["cls"] != "AGREE"]

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "needs_check.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    counts = {k: sum(1 for r in rows if r["cls"] == k) for k in order}
    trs = []
    for r in need:
        trs.append(
            f"<tr class={r['cls'].lower()}><td class=rec>{html.escape(r['record'])}</td>"
            f"<td class=pos>{r['pos']}</td>"
            f"<td class=big>{r['e_bpm'] if r['e_bpm'] else '—'}</td><td class=big>{r['e_key'] or '—'}</td>"
            f"<td class=big>{r['b_bpm'] if r['b_bpm'] else '—'}</td><td class=big>{r['b_key'] or '—'}</td>"
            f"<td class=why>{html.escape(r['why'])}</td>"
            f"<td class=check>BPM ______  KEY ______</td></tr>")

    doc = f"""<!doctype html><meta charset=utf-8><title>Needs a check</title>
<style>
body{{margin:0;background:#0b0b0c;color:#f2f2f0;font:13px/1.5 ui-sans-serif,-apple-system,system-ui,sans-serif}}
header{{padding:26px 24px 16px;border-bottom:1px solid #1e1e20}}
h1{{margin:0 0 6px;font-size:20px;font-weight:600;letter-spacing:-.01em}}
.sub{{color:#7c7c78;font-size:12px}}
.stats{{display:flex;gap:22px;margin-top:14px;font-size:12px;color:#7c7c78;flex-wrap:wrap}}
.stats b{{color:#f2f2f0}}
table{{width:100%;border-collapse:collapse}}
th{{text-align:left;font-size:10.5px;letter-spacing:.09em;text-transform:uppercase;color:#7c7c78;
  font-weight:500;padding:10px;border-bottom:1px solid #1e1e20}}
td{{padding:9px 10px;border-bottom:1px solid #1e1e20;vertical-align:middle}}
.rec{{width:26%}}
.pos{{width:46px;font-variant-numeric:tabular-nums}}
.big{{font-size:15px;font-variant-numeric:tabular-nums;width:70px}}
.why{{color:#9a9a95;width:26%}}
.check{{color:#5f5f5b;width:16%;font-size:11.5px}}
tr.conflict td{{background:#1d1010}} tr.conflict td.big{{color:#ff8a80}}
tr.octave td{{background:#141208}} tr.octave td.big{{color:#e8b84b}}
tr.lowconf td{{background:#0f1418}} tr.lowconf td.big{{color:#7fc4ff}}
tr.unverified td.big{{color:#8a8a86}}
</style>
<header><h1>Needs your ear — {len(need)} of {len(rows)}</h1>
<div class=sub>Red = real conflict. Amber = octave only. Blue = Essentia unsure. Grey = Beatport doesn't carry it.</div>
<div class=stats>
<span><b>{counts['CONFLICT']}</b> conflicts</span><span><b>{counts['OCTAVE']}</b> octave</span>
<span><b>{counts['LOWCONF']}</b> low confidence</span><span><b>{counts['UNVERIFIED']}</b> unverifiable</span>
<span><b>{counts['AGREE']}</b> already agree</span></div></header>
<table><thead><tr><th>Record</th><th>Pos</th><th>Ess BPM</th><th>Ess Key</th>
<th>BP BPM</th><th>BP Key</th><th>Why</th><th>Write the truth</th></tr></thead><tbody>
{''.join(trs)}
</tbody></table>
"""
    open(os.path.join(OUT, "needs_check.html"), "w").write(doc)

    print(f"{len(rows)} cuts · {counts['AGREE']} agree · {len(need)} need checking")
    print(f"  CONFLICT {counts['CONFLICT']}  OCTAVE {counts['OCTAVE']}  "
          f"LOWCONF {counts['LOWCONF']}  UNVERIFIED {counts['UNVERIFIED']}")
    print(os.path.join(OUT, "needs_check.html"))


if __name__ == "__main__":
    main()
