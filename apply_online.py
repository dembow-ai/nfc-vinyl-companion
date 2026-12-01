#!/usr/bin/env python3
"""Merge verified online values into records.json — carefully.

Two different jobs, and they must never be confused:

  fill     a cut with no BPM gets the catalogue value, tagged with the source
           and the URL it came from. Nothing that already has a value is touched.
  report   a cut that already has a BPM and disagrees with the catalogue by more
           than 2 BPM is a *conflict*, not an error. It is written to
           results/conflicts.json for a human to settle: either the model counted
           half-time, or the catalogue lists a different mix.

Rekordbox values are never overwritten. A catalogue is a second opinion, not an
authority over what the CDJ shows.

    python3 apply_online.py            # report only
    python3 apply_online.py --apply    # write the fills
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
REC = os.path.join(ROOT, "records.json")
RES = os.path.join(ROOT, "results")
VERIFY = os.path.join(RES, "online_verify.json")
CONFLICTS = os.path.join(RES, "conflicts.json")

# most authoritative first — Beatport is what DJs cue against
# Beatport is what DJs cue against; Yoyaku second because its numbers are
# Essentia-measured per pressing position, which is closer to our own analysis
# than a Spotify-derived catalog value.
RANK = {"beatport": 4, "yoyaku": 3, "traxsource": 2, "tunebat": 1, "songbpm": 1}


def load(p, default):
    try:
        return json.load(open(p))
    except Exception:
        return default


def best_hit(entry):
    hits = [h for h in entry.get("hits", []) if h.get("bpm") or h.get("key")]
    if not hits:
        return None
    return sorted(hits, key=lambda h: RANK.get(h["source"], 0), reverse=True)[0]


WEAK = {"tunebat", "songbpm"}


def main():
    apply = "--apply" in sys.argv
    include_weak = "--include-weak" in sys.argv
    data = load(REC, None)
    verified = load(VERIFY, {})
    if not data:
        sys.exit("no records.json")
    if not verified:
        sys.exit("no results/online_verify.json — run verify_online.py first")

    filled = skipped = 0
    conflicts = []
    held = []
    for rec in data["records"]:
        for side, cuts in rec["sides"].items():
            for c in cuts:
                key = f"{rec['id']}|{side}|{c['n']}"
                entry = verified.get(key)
                if not entry:
                    continue
                hit = best_hit(entry)
                if not hit:
                    continue

                if c.get("bpm"):
                    if entry.get("conflict"):
                        conflicts.append({
                            "id": rec["id"], "record": f"{rec.get('artist')} — {rec.get('title')}",
                            "cut": f"{side}{c['n']}", "title": c["title"],
                            "existing_bpm": c.get("bpm"),
                            "existing_source": c.get("bpm_source"),
                            "online_bpm": entry["conflict"]["online"],
                            "online_source": hit["source"],
                            "online_url": hit["url"],
                            "delta": entry["conflict"]["delta"],
                        })
                    skipped += 1
                    continue

                if not hit.get("bpm"):
                    continue
                # A lone Spotify-derived number is a lead, not a fact. Hold it
                # for review unless explicitly asked for.
                if hit["source"] in WEAK and not include_weak:
                    held.append({"id": rec["id"], "cut": str(c["n"]), "title": c["title"],
                                 "record": f"{rec.get('artist')} — {rec.get('title')}",
                                 "bpm": hit["bpm"], "key": hit.get("key"),
                                 "source": hit["source"], "url": hit.get("url")})
                    continue

                if apply:
                    c["bpm"] = hit["bpm"]
                    c["bpm_source"] = hit["source"]
                    c["bpm_url"] = hit["url"]
                    if hit.get("key") and not c.get("key"):
                        c["key"] = hit["key"]
                        c["key_source"] = hit["source"]
                filled += 1

    if apply and filled:
        import shutil
        shutil.copy(REC, REC + ".bak")
        json.dump(data, open(REC, "w"), indent=1, ensure_ascii=False)

    os.makedirs(RES, exist_ok=True)
    json.dump(conflicts, open(CONFLICTS, "w"), indent=1, ensure_ascii=False)
    json.dump(held, open(os.path.join(RES, "pending_review.json"), "w"),
              indent=1, ensure_ascii=False)

    verb = "filled" if apply else "would fill"
    print(f"{verb} {filled} cuts · left {skipped} existing values alone · "
          f"{len(conflicts)} conflicts · {len(held)} held for review")
    if held:
        print("  held (single Spotify-derived source — run with --include-weak to accept):")
        for h in held[:10]:
            print(f"    {h['record'][:26]:26s} {h['cut']:3s} {h['title'][:22]:22s} {h['bpm']} [{h['source']}]")
    for cf in conflicts[:12]:
        print(f"  ⚠ {cf['record'][:28]:28s} {cf['cut']:3s} {cf['title'][:24]:24s} "
              f"{cf['existing_bpm']} ({cf['existing_source']}) vs {cf['online_bpm']} "
              f"({cf['online_source']})")
    if not apply and filled:
        print("re-run with --apply to write the fills")


if __name__ == "__main__":
    main()
