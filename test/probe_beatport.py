#!/usr/bin/env python3
"""Probe: can a stealth browser get BPM + key out of Beatport?

Beatport sits behind Cloudflare. Plain Playwright (and even the real Chrome
profile driven over CDP) gets the "Just a moment..." interstitial. This checks
whether patchright's patched Chromium clears it and whether the track page
carries the numbers we need.
"""
import sys
from patchright.sync_api import sync_playwright

QUERY = sys.argv[1] if len(sys.argv) > 1 else "rhyw mister melt"


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, channel="chrome",
                                    args=["--disable-blink-features=AutomationControlled"])
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 900},
            locale="en-US",
            timezone_id="America/New_York",
        )
        page = ctx.new_page()
        page.goto("https://www.beatport.com/search?q=" + QUERY.replace(" ", "%20"),
                  wait_until="domcontentloaded", timeout=60000)

        for _ in range(12):
            page.wait_for_timeout(2500)
            title = page.title()
            body = page.inner_text("body")[:300]
            if "moment" not in title.lower():
                break
        print("title:", page.title())
        print("url:", page.url)
        text = page.inner_text("body")
        print("chars:", len(text))
        print("--- head ---")
        print(text[:800])
        browser.close()


if __name__ == "__main__":
    main()
