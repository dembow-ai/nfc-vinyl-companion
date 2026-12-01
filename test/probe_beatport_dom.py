#!/usr/bin/env python3
"""Probe 3: locate the actual BPM/Key values on a Beatport track page."""
import re
import sys
from patchright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "https://www.beatport.com/track/mister-melt/18224941"

with sync_playwright() as p:
    b = p.chromium.launch(headless=False, channel="chrome",
                          args=["--disable-blink-features=AutomationControlled"])
    page = b.new_context(viewport={"width": 1280, "height": 950}, locale="en-US").new_page()
    page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(6000)

    html = page.content()
    idx = html.find("BPM")
    print("--- around first BPM ---")
    print(re.sub(r"\s+", " ", html[max(0, idx - 400):idx + 600]))

    # try structured grabs
    for sel in ["li.interior-track-bpm", "[class*=bpm]", "[class*=key]",
                "div[data-testid*=bpm]", "span[title*='BPM']"]:
        try:
            vals = page.eval_on_selector_all(
                sel, "els => els.slice(0,4).map(e => e.className + ' :: ' + e.innerText.trim())")
            if vals:
                print(f"{sel}: {vals}")
        except Exception:
            pass
    b.close()
