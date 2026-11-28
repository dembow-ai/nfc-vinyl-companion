#!/usr/bin/env python3
"""Point vinyl.bonkdj.com at the Cloudflare Pages deployment, via the Modulify HTTP API.

Every Modulify MCP tool is also a plain method: POST https://api.modulify.ai/v1/<tool>.

    python3 modulify_dns.py             # dry run: shows current records + the exact payload
    python3 modulify_dns.py --apply     # creates the CNAME

Needs MODULIFY_TOKEN in .env (scopes: domains:read, domains:write, scoped to the
workspace that owns the domain).
"""
import json, os, subprocess, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
API = "https://api.modulify.ai/v1/"
DOMAIN = os.environ.get("TARGET_DOMAIN", "bonkdj.com")
HOST = os.environ.get("TARGET_HOST", "vinyl")
VALUE = os.environ.get("TARGET_VALUE", "vinyl-c28.pages.dev")
TTL = 300


def token():
    t = os.environ.get("MODULIFY_TOKEN")
    if t:
        return t
    p = os.path.join(ROOT, ".env")
    if os.path.exists(p):
        for line in open(p):
            if line.startswith("MODULIFY_TOKEN="):
                return line.split("=", 1)[1].strip()
    sys.exit("MODULIFY_TOKEN missing — add it to .env")


def call(method, body, tok):
    # curl, not urllib: Cloudflare fronts this API and 1010-blocks Python's TLS fingerprint
    cmd = ["curl", "-sS", "--max-time", "45", "-X", "POST", API + method,
           "-H", f"Authorization: Bearer {tok}",
           "-H", "Content-Type: application/json",
           "-H", "User-Agent: vinyl-tags/1.0",
           "-d", json.dumps(body)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"curl failed: {r.stderr[:300]}")
    try:
        data = json.loads(r.stdout)
    except Exception:
        sys.exit(f"{method} returned non-JSON: {r.stdout[:400]}")
    if isinstance(data, dict) and data.get("error"):
        sys.exit(f"{method}: {json.dumps(data)[:400]}")
    return data


def main():
    apply_ = "--apply" in sys.argv
    tok = token()

    ws = call("list_workspaces", {}, tok)
    spaces = ws.get("workspaces") or ws.get("data") or []
    if not spaces:
        sys.exit(f"no workspaces returned: {json.dumps(ws)[:300]}")
    print(f"workspaces: {[w.get('Name') or w.get('name') for w in spaces]}")

    found = None
    for w in spaces:
        wid = w.get("_id") or w.get("Id") or w.get("id")
        doms = call("list_bought_domains", {"workspaceId": wid, "term": DOMAIN}, tok)
        rows = doms.get("domains") or doms.get("data") or []
        for d in rows:
            if (d.get("Name") or "").lower() == DOMAIN.lower():
                found = (wid, w, d)
                break
        if found:
            break
    if not found:
        sys.exit(f"{DOMAIN} not found in any workspace")

    wid, w, d = found
    did = d.get("_id")
    print(f"domain: {d.get('Name')} state={d.get('State')} lock={d.get('Locked')} "
          f"providerDns={d.get('UsesProviderDns')} managedRecords={d.get('ManagedRecordCount')}")

    recs = call("list_dns_records", {"workspaceId": wid, "domainId": did}, tok)
    rows = recs.get("records") or recs.get("data") or []
    print(f"\n{len(rows)} existing record(s):")
    for r in rows:
        lock = " [LOCKED]" if r.get("Locked") else ""
        print(f"  {r.get('Type',''):6s} {r.get('Host',''):8s} {str(r.get('Value',''))[:52]:52s} "
              f"ttl={r.get('Ttl')}{lock}")

    clash = [r for r in rows if (r.get("Host") or "").lower() == HOST.lower()]
    if clash:
        sys.exit(f"\nrefusing: '{HOST}' already has {len(clash)} record(s) — a CNAME cannot share a name")

    payload = {"workspaceId": wid, "domainId": did, "type": "CNAME",
               "host": HOST, "value": VALUE, "ttl": TTL}
    print("\nwould POST create_dns_record:")
    print("  " + json.dumps(payload, indent=2).replace("\n", "\n  "))

    if not apply_:
        print("\ndry run — re-run with --apply to write it")
        return

    res = call("create_dns_record", payload, tok)
    print("\ncreated:", json.dumps(res)[:400])


if __name__ == "__main__":
    main()
