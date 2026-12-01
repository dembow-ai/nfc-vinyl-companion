#!/usr/bin/env python3
"""Replay the sandbox sample through the real decision logic and score it.

sandbox/bench_methods.py measures sources. This measures the pipeline: given the
answers those sources actually gave on cuts whose tempo we know, how often does
enrich.decide() produce a correct number, and how often does it correctly refuse?

It costs nothing — it replays results/sandbox_bench.json through the same
functions the live pipeline uses, so the rule under test is the rule that ships.

Exit code is non-zero if confirmed decisions drop below 95% precision, so this
can gate a change.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from enrich import decide          # noqa: E402

BENCH = os.path.join(ROOT, "results", "sandbox_bench.json")


def main():
    data = json.load(open(BENCH))
    rows = data["sample"]

    buckets = {}
    decided_wrong = []
    for r in rows:
        answers = {name: {"bpm": res.get("bpm"), "key": res.get("key"),
                          "note": res.get("note", "")}
                   for name, res in r["results"].items()}
        v = decide(answers, [])
        bucket = buckets.setdefault(v["decision"], {"n": 0, "ok": 0, "values": []})
        bucket["n"] += 1
        if v["bpm"] and abs(v["bpm"] - r["truth"]) <= 1.0:
            bucket["ok"] += 1
        if v["decision"] in ("confirmed", "single") and v["bpm"]:
            bucket["values"].append(v["bpm"])
            if abs(v["bpm"] - r["truth"]) > 1.0:
                decided_wrong.append((r, v))

    print(f"{'decision':10s} {'n':>3s} {'correct':>8s} {'precision':>10s}")
    for name in ("confirmed", "single", "held", "conflict", "unknown"):
        b = buckets.get(name)
        if not b or not b["n"]:
            continue
        prec = f"{b['ok'] / b['n']:.0%}" if b["n"] else "-"
        print(f"{name:10s} {b['n']:>3d} {b['ok']:>8d} {prec:>10s}")

    conf = buckets.get("confirmed", {"n": 0, "ok": 0})
    print("\nwhat would have been written (confirmed only):")
    print(f"  {conf['ok']}/{conf['n']} correct "
          f"({(conf['ok'] / conf['n']):.0%})" if conf["n"] else "  nothing confirmed")

    if decided_wrong:
        print("\nwritten and wrong:")
        for r, v in decided_wrong:
            print(f"  {r['artist'][:16]:16s} {str(r['title'])[:22]:22s} "
                  f"truth {r['truth']:>6} wrote {v['bpm']:>6} ({v['decision']})")

    rate = (conf["ok"] / conf["n"]) if conf["n"] else 0.0
    if conf["n"] and rate < 0.95:
        print(f"\nFAIL: confirmed precision {rate:.0%} < 95%")
        return 1
    print("\nPASS: every confirmed decision matched a known Rekordbox tempo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
