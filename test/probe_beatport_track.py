#!/usr/bin/env python3
"""Probe 2: what does a Beatport TRACK page expose for BPM and key, and how do
we get from a search hit to that page reliably?"""
import sys
from patchright.sync_api import sync_playwright

QUERY = sys.argv[1] if len(sys.argv) > 1 else "rhyw mister melt"

with sync_playwright() as p:
    b = p.chromium.launch(headless=False, channel="chrome",
                          args=["--disable-blink-features=AutomationControlled"])
    page = b.new_context(viewport={"width": 1280, "height": 950},
                         locale="en-US").new_page()
    page.goto("https://www.beatport.com/search?q=" + QUERY.replace(" ", "%20"),
              wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(5000)

    links = page.eval_on_selector_all(
        "a[href*='/track/']",
        "els => els.map(e => [e.getAttribute('href'), e.innerText.trim().slice(0,80)])")
    print("track links:", len(links))
    for h, t in links[:6]:
        print(" ", h, "|", t)

    if links:
        page.goto("https://www.beatport.com" + links[0][0],
                  wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        text = page.inner_text("body")
        keep = [l.strip() for l in text.split("\n")
                if any(k in l for k in ("BPM", "Key", "Camelot", "Open Key"))]
        print("--- details lines ---")
        for l in keep[:12]:
            print(" ", l)
        import re
        m = re.search(r"BPM\s*(\d{2,3})", text)
        k = re.search(r"Key\s*([A-G][#b]?\s*(?:maj|min|major|minor|sharp|flat)?)", text)
        print("regex bpm:", m.group(1) if m else None, "| regex key:", k.group(1) if k else None)
    b.close()
