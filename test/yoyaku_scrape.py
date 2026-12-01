#!/usr/bin/env python3
"""Render a Yoyaku release page and pull per-track BPM + Camelot.

The numbers are not in the static HTML — they are injected client-side — so Exa's
cached text stops at the tracklist and the page has to be rendered. Yoyaku is not
behind Cloudflare, so plain Chromium is enough and one page load covers every cut
on the record.
"""
import json
import re
import sys
from patchright.sync_api import sync_playwright

LINE_RE = re.compile(r"^(?P<title>.+?)\s*(?P<bpm>\d{2,3})\s*BPM\s*[·\-]\s*(?P<cam>\d{1,2}[AB])\s*$")


def parse_lines(text, titles):
    """Match rendered lines to the record's cut titles.

    Yoyaku prints the title flush against the tempo ('dr. willis129 BPM · 8A'),
    so the cut title anchors the left side and everything after is numbers.
    """
    wanted = {t.lower().strip(): t for t in titles}
    out = {}
    for raw in text.split("\n"):
        line = " ".join(raw.split())
        m = LINE_RE.match(line)
        if not m:
            continue
        label = m.group("title").strip().lower()
        for key, title in wanted.items():
            if key and (key in label or label.endswith(key)):
                out[title] = {"bpm": int(m.group("bpm")), "camelot": m.group("cam").upper()}
                break
    return out


def scrape(url, titles):
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, channel="chrome")
        page = b.new_context(viewport={"width": 1300, "height": 1000}, locale="en-US").new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3500)
        try:
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(1200)
        except Exception:
            pass
        text = page.inner_text("body")
        b.close()
    return parse_lines(text, titles), text


if __name__ == "__main__":
    url = sys.argv[1]
    titles = sys.argv[2:] or ["dr. willis", "lapse", "city fiction", "salt echoes"]
    found, text = scrape(url, titles)
    print(json.dumps(found, indent=1))
    if not found:
        print("--- page text tail ---")
        print(text[-1200:])
