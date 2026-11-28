#!/usr/bin/env python3
"""Vinyl capture bot - send a Discogs link, a cover photo, or "artist title".

Each path ends in the same place: add_record.py, which appends the record to
records.json, pulls art, rebuilds and deploys, then hands back the sleeve URL
that goes on the NFC tag.

    python3 vinyl_bot.py            # long-poll
    python3 vinyl_bot.py --check    # verify token + config, touch nothing else

No third-party packages: raw Bot API over urllib.
"""
import base64, json, os, re, subprocess, sys, threading, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
API = "https://api.telegram.org/bot"
GMI = "https://api.gmi-serving.com/v1/chat/completions"
VISION_MODEL = "zai-org/GLM-5.3-Flash"
ALLOWED_DEFAULT = "1716946703"


def env(name, default=None):
    for path in (os.path.join(ROOT, ".env"), os.path.expanduser("~/.hermes/.env")):
        if not os.path.exists(path):
            continue
        for line in open(path):
            m = re.match(rf'^\s*{name}\s*=\s*"?([^"\n]*)"?', line)
            if m and m.group(1).strip():
                return m.group(1).strip()
    return default


def pick_token():
    for name in ("VINYL_BOT_TOKEN", "TELEGRAM_BOT_TOKEN"):
        v = env(name) or os.environ.get(name)
        if v:
            return v, name
    return None, None


TOKEN, TOKEN_SRC = pick_token()
ALLOWED = {i.strip() for i in env("VINYL_ALLOWED_IDS", ALLOWED_DEFAULT).split(",") if i.strip()}


# ---------------------------------------------------------------- bot api
def call(method, **params):
    data = urllib.parse.urlencode(
        {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in params.items()}
    ).encode()
    req = urllib.request.Request(f"{API}{TOKEN}/{method}", data=data)
    try:
        with urllib.request.urlopen(req, timeout=70) as r:
            return json.load(r)
    except Exception as e:
        body = getattr(e, "read", lambda: b"")()
        print(f"  ! {method}: {e} {body[:200]!r}", flush=True)
        return {"ok": False}


def send(chat, text, kb=None, preview=False):
    p = dict(chat_id=chat, text=text, parse_mode="HTML",
             disable_web_page_preview=not preview)
    if kb:
        p["reply_markup"] = {"inline_keyboard": kb}
    return call("sendMessage", **p)


def typing(chat):
    call("sendChatAction", chat_id=chat, action="typing")


# ---------------------------------------------------------------- discogs
def discogs(path):
    tok = env("DISCOGS_TOKEN")
    req = urllib.request.Request(
        f"https://api.discogs.com{path}",
        headers={"User-Agent": "vinyl-tags/1.0 +https://vinyl.bonkdj.com",
                 "Authorization": f"Discogs token={tok}"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.load(r)
    except Exception as e:
        print(f"  ! discogs {path}: {e}", flush=True)
        return {}


def search(q, limit=4):
    d = discogs(f"/database/search?q={urllib.parse.quote(q)}&type=release&per_page={limit}")
    return _hits(d)


def search_fields(artist="", catno="", barcode="", title="", limit=4):
    """Discogs matches artist/catno/barcode as separate fields - far more
    precise than gluing them into one query string."""
    p = ["type=release", f"per_page={limit}"]
    for k, v in (("artist", artist), ("catno", catno), ("barcode", barcode), ("release_title", title)):
        if v:
            p.append(f"{k}={urllib.parse.quote(v)}")
    return _hits(discogs("/database/search?" + "&".join(p)))


def _hits(d):
    out = []
    for r in d.get("results", [])[:8]:
        rid = r.get("id")
        if rid:
            lbl = r.get("label") or [""]
            out.append({"id": str(rid),
                        "label": f"{r.get('title','')} · {r.get('year') or '—'} · {lbl[0]}"[:64],
                        "thumb": r.get("thumb", "")})
    return out


def search_multi(queries, limit=4):
    """Try several queries in order; first with hits wins. Catno alone often
    returns nothing, artist+title usually does."""
    for q in queries:
        if not q:
            continue
        hits = search(q, limit)
        if hits:
            return q, hits
    return None, []


def keyboard(hits):
    return [[{"text": h["label"], "callback_data": f"add:{h['id']}"}] for h in hits]


# ---------------------------------------------------------------- vision
def read_cover(img_bytes):
    """Cover photo -> search string. GMI vision, JSON out.

    Shelled out to curl: GMI returns 403 to Python's TLS fingerprint but 200 to
    curl with the identical key, which cost an hour once already."""
    key = env("GMI_API_KEY")
    if not key:
        return None
    b64 = base64.b64encode(img_bytes).decode()
    payload = {
        "model": VISION_MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text":
                    "This is a vinyl record sleeve. Reply with JSON only, no prose, no reasoning: "
                    '{"artist":"","title":"","label":"","catno":"","barcode":""}. '
                    "Use empty strings for anything you cannot read. "
                    "catno looks like UD002 or BPC151."},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ]}],
        "temperature": 0,
        "max_tokens": 600,
    }
    tmp = "/tmp/vinyl_vision.json"
    open(tmp, "w").write(json.dumps(payload))
    r = subprocess.run(
        ["curl", "-s", "-X", "POST", GMI,
         "-H", f"Authorization: Bearer {key}",
         "-H", "Content-Type: application/json",
         "--data-binary", f"@{tmp}"],
        capture_output=True, text=True, timeout=120)
    try:
        txt = json.loads(r.stdout)["choices"][0]["message"].get("content") or ""
        m = re.search(r"\{.*?\}", txt, re.S)
        return json.loads(m.group(0)) if m else None
    except Exception as e:
        print(f"  ! vision: {e} :: {r.stdout[:200]}", flush=True)
        return None


def download(file_id):
    info = call("getFile", file_id=file_id)
    if not info.get("ok"):
        return None
    path = info["result"]["file_path"]
    with urllib.request.urlopen(f"https://api.telegram.org/file/bot{TOKEN}/{path}", timeout=60) as r:
        return r.read()


# ---------------------------------------------------------------- pipeline
def sleeve_url(rid):
    return f"https://vinyl.bonkdj.com/{rid}/", None


def add_and_report(chat, rid):
    typing(chat)
    send(chat, f"Adding <b>{rid}</b> — fetching release, art, build, deploy…")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "add_record.py"), str(rid)],
                       cwd=ROOT, capture_output=True, text=True, timeout=420)
    out = (r.stdout or "") + (r.stderr or "")
    url, _ = sleeve_url(rid)
    if "already in collection" in out:
        send(chat, f"Already in your crate — {url}", preview=True)
        return
    if "sleeve :" in out:
        rec = discogs(f"/releases/{rid}")
        cuts = len(rec.get("tracklist", []))
        send(chat,
             f"<b>Added</b> — {rec.get('artists',[{}])[0].get('name','')} · {rec.get('title','')}\n"
             f"{cuts} cuts\n\n"
             f"sleeve <a href=\"{url}\">{url}</a>\n"
             f"nfc — write this URL, NTAG215",
             preview=True)
    else:
        tail = out.strip().splitlines()[-6:]
        send(chat, "Failed:\n<pre>" + "\n".join(tail)[-800:] + "</pre>")


# ---------------------------------------------------------------- handlers
COMMANDS = [
    ("start",    "what this does"),
    ("add",      "add a record — link, id, or search"),
    ("find",     "search discogs"),
    ("tag",      "sleeve URL + NFC payload"),
    ("last",     "recently added"),
    ("stats",    "crate coverage"),
    ("help",     "list commands"),
]

HELP = ("<b>Vinyl</b>\n\n"
        "<b>/add</b> &lt;discogs link, id, or search&gt;\n"
        "<b>/find</b> &lt;artist title&gt;\n"
        "<b>/tag</b> [release id] — sleeve URL + NFC payload\n"
        "<b>/last</b> — recently added\n"
        "<b>/stats</b> — how much of the crate is analysed\n\n"
        "Or just send a <b>photo of the sleeve</b>, or paste a link.")


def set_commands():
    r = call("setMyCommands", commands=json.dumps(
        [{"command": c, "description": d} for c, d in COMMANDS]))
    print(f"setMyCommands: {'ok' if r.get('ok') else r}", flush=True)
    return r.get("ok")


def do_search(chat, q):
    if not q:
        send(chat, "Give me something to search: <code>/find actor title</code>")
        return
    hits = search(q)
    if not hits:
        send(chat, f"Nothing on Discogs for <i>{q}</i>.")
        return
    send(chat, "Which one?", kb=keyboard(hits))


def crate_stats(chat):
    doc = json.load(open(os.path.join(ROOT, "records.json")))["records"]
    cuts = [c for r in doc for s in (r.get("sides") or {}).values() for c in s]
    have = [c for c in cuts if c.get("bpm")]
    withaudio = len([r for r in doc if any(c.get("bpm") for s in (r.get("sides") or {}).values() for c in s)])
    send(chat, f"<b>{len(doc)}</b> records · <b>{len(cuts)}</b> cuts\n"
               f"analysed <b>{len(have)}</b> · blank <b>{len(cuts)-len(have)}</b>\n"
               f"records with data <b>{withaudio}</b>")


def last_added(chat, n=5):
    doc = json.load(open(os.path.join(ROOT, "records.json")))["records"][-n:]
    if not doc:
        send(chat, "Nothing yet.")
        return
    lines = [f"• {r.get('artist')} — {r.get('title')}\n  https://vinyl.bonkdj.com/{r['id']}/"
             for r in reversed(doc)]
    send(chat, "\n".join(lines), preview=False)


def tag_payload(chat, rid=None):
    doc = json.load(open(os.path.join(ROOT, "records.json")))["records"]
    if rid:
        rec = next((r for r in doc if str(r["id"]) == str(rid)), None)
        if not rec:
            send(chat, f"{rid} isn't in the crate yet.")
            return
    else:
        rec = doc[-1]
    cuts = [c for s in (rec.get("sides") or {}).values() for c in s]
    done = [c for c in cuts if c.get("bpm")]
    url = f"https://vinyl.bonkdj.com/{rec['id']}/"
    send(chat,
         f"<b>{rec.get('artist')} — {rec.get('title')}</b>\n"
         f"{len(cuts)} cuts · {len(done)} analysed\n\n"
         f"<b>Record 1 (URL)</b>\n<code>{url}</code>\n\n"
         f"<b>Record 2 (optional, JSON)</b>\n"
         f"<code>{{\"v\":1,\"t\":\"{rec.get('artist')} - {rec.get('title')}\"}}</code>",
         preview=False)


def handle_update(u):
    if "callback_query" in u:
        cq = u["callback_query"]
        chat = str(cq["message"]["chat"]["id"])
        if chat not in ALLOWED and str(cq["from"]["id"]) not in ALLOWED:
            return
        call("answerCallbackQuery", callback_query_id=cq["id"], text="working")
        data = cq.get("data", "")
        if data.startswith("add:"):
            add_and_report(chat, data.split(":", 1)[1])
        return

    msg = u.get("message") or {}
    chat = str((msg.get("chat") or {}).get("id", ""))
    if not chat:
        return
    if chat not in ALLOWED:
        send(chat, "Not authorised.")
        return

    text = (msg.get("text") or "").strip()
    if msg.get("photo"):
        photos = sorted(msg["photo"], key=lambda p: p.get("file_size", 0))
        raw = download(photos[-1]["file_id"])
        if not raw:
            send(chat, "Couldn't download that photo.")
            return
        send(chat, "Reading the sleeve…")
        info = read_cover(raw) or {}
        artist, title = info.get("artist", ""), info.get("title", "")
        catno, label = info.get("catno", ""), info.get("label", "")
        barcode = re.sub(r"\D", "", info.get("barcode", "") or "")

        hits, how = [], ""
        for howtry, fn in (
            ("barcode", lambda: search_fields(barcode=barcode) if len(barcode) >= 8 else []),
            ("catno+artist", lambda: search_fields(artist=artist, catno=catno) if catno else []),
            ("artist+title", lambda: search_fields(artist=artist, title=title) if artist and title else []),
            ("text", lambda: search(" ".join(x for x in (artist, title, catno) if x))),
            ("catno", lambda: search_fields(catno=catno) if catno else []),
        ):
            hits = fn()
            if hits:
                how = howtry
                break

        if not hits:
            send(chat, "Couldn't find it on Discogs. Send the link instead.")
            return
        send(chat, f"Read: <i>{artist} — {title}</i> ({catno})\nMatched on <i>{how}</i>\nWhich one?",
             kb=keyboard(hits))
        return

    # ---- slash commands
    if text.startswith("/"):
        cmd, _, args = text[1:].partition(" ")
        cmd = cmd.split("@")[0].lower()
        args = args.strip()

        if cmd in ("start", "help"):
            send(chat, HELP)
        elif cmd == "add":
            m = re.search(r"/release/(\d+)", args) or re.match(r"^(\d{6,})$", args)
            if m:
                add_and_report(chat, m.group(1))
            else:
                do_search(chat, args)
        elif cmd == "find":
            do_search(chat, args)
        elif cmd == "tag":
            tag_payload(chat, args or None)
        elif cmd == "last":
            last_added(chat)
        elif cmd == "stats":
            crate_stats(chat)
        else:
            send(chat, "Unknown command.\n\n" + HELP)
        return

    # ---- bare text: a link adds, anything else searches
    if not text:
        send(chat, HELP)
        return

    m = re.search(r"/release/(\d+)", text) or re.match(r"^(\d{6,})$", text)
    if m:
        add_and_report(chat, m.group(1))
        return

    do_search(chat, text)


def main():
    if "--check" in sys.argv:
        print(f"token source : {TOKEN_SRC or 'NONE'}")
        if not TOKEN:
            sys.exit("no bot token: set VINYL_BOT_TOKEN in .env")
        me = call("getMe")
        print(f"identity     : @{me.get('result',{}).get('username')} (ok={me.get('ok')})")
        print(f"allowed ids  : {sorted(ALLOWED)}")
        print(f"discogs      : {'ok' if env('DISCOGS_TOKEN') else 'MISSING'}")
        print(f"vision (GMI) : {'ok' if env('GMI_API_KEY') else 'MISSING'}")
        return

    if not TOKEN:
        sys.exit("no bot token: set VINYL_BOT_TOKEN in vinyl-tags/.env")
    if "--set-commands" in sys.argv:
        set_commands()
        return
    set_commands()
    print(f"[{time.strftime('%H:%M:%S')}] vinyl bot up as {call('getMe').get('result',{}).get('username')}",
          flush=True)
    offset = None
    while True:
        try:
            r = call("getUpdates", offset=offset or "", timeout=50,
                     allowed_updates=json.dumps(["message", "callback_query"]))
            for u in r.get("result", []):
                offset = u["update_id"] + 1
                threading.Thread(target=handle_update, args=(u,), daemon=True).start()
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"  ! poll: {e}", flush=True)
            time.sleep(3)


if __name__ == "__main__":
    main()
