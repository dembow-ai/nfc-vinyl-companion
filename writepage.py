#!/usr/bin/env python3
"""Emits /write/ - a one-tag-at-a-time writer page for the phone.

Shortcuts cannot write NFC; only third-party apps can. This page removes the
fumbling instead: it shows exactly one tag, copies the URL, and remembers which
record you already wrote so you can't double-write or skip one.

Colours are CSS custom properties so the page can be retinted without touching JS.
"""

HTML = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#111110">
<title>Write tags</title>
<style>
:root{
  --bg:#111110; --panel:#191918; --line:#262624;
  --ink:#f3f1eb; --ink2:#a8a49b; --ink3:#6f6b64;
  --accent:#d8ff3e; --done:#5ec98a;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%}
body{
  background:var(--bg); color:var(--ink);
  font:400 16px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,sans-serif;
  padding:calc(env(safe-area-inset-top) + 18px) 20px calc(env(safe-area-inset-bottom) + 24px);
  display:flex; flex-direction:column; min-height:100%;
}
.bar{display:flex;justify-content:space-between;align-items:baseline;
  font:600 10px/1 ui-monospace,SFMono-Regular,Menlo,monospace;
  letter-spacing:.14em;text-transform:uppercase;color:var(--ink3)}
.bar b{color:var(--accent);font-weight:600}
.art{width:100%;aspect-ratio:1;border-radius:14px;margin:22px 0 20px;
  background-size:cover;background-position:center;background-color:var(--panel)}
.who{font:600 11px/1 ui-monospace,monospace;letter-spacing:.16em;
  text-transform:uppercase;color:var(--ink2)}
.what{font-size:27px;font-weight:600;letter-spacing:-.02em;margin:7px 0 4px}
.meta{color:var(--ink3);font-size:13px}
.url{margin:20px 0 0;padding:15px 16px;border-radius:12px;background:var(--panel);
  font:400 13px/1.5 ui-monospace,monospace;color:var(--accent);word-break:break-all}
.hint{margin:12px 0 0;color:var(--ink3);font-size:12px}
.spacer{flex:1;min-height:16px}
.acts{display:flex;gap:10px}
.acts2{display:flex;gap:10px;margin-top:10px}
button{font:600 13px/1 -apple-system,sans-serif;letter-spacing:.02em;
  border:0;border-radius:13px;padding:17px 14px;flex:1;cursor:pointer;
  background:var(--panel);color:var(--ink)}
button.primary{background:var(--ink);color:#111110;flex:2}
button.ghost{background:transparent;color:var(--ink3);font-weight:500;
  border:1px solid var(--line);padding:13px 14px;font-size:12px}
button:active{transform:scale(.985)}
button[disabled]{opacity:.45}
.tiny{flex:0 0 46px;font-size:16px;color:var(--ink2)}
.done{color:var(--done)}
.status{margin:10px 0 0;font:500 11px/1.4 ui-monospace,monospace;letter-spacing:.06em;
  text-transform:uppercase;color:var(--ink3);min-height:15px}
.status.ok{color:var(--done)}
.status.err{color:#ff8a7a}
</style></head>
<body>
<div class="bar"><span>write <b id="count">–</b></span><span id="prog">–</span></div>

<div class="art" id="art"></div>
<div class="who" id="who">loading</div>
<div class="what" id="what">&nbsp;</div>
<div class="meta" id="meta"></div>
<div class="url" id="url">…</div>
<p class="hint" id="hint">NFC Tools → Write → Add a Record → URL → paste → Write → hold to tag.</p>

<div class="spacer"></div>
<p class="status" id="status"></p>
<div class="acts">
  <button class="tiny" id="prev" aria-label="previous">‹</button>
  <button class="primary" id="copy">Copy URL</button>
  <button id="next">Wrote it ✓</button>
</div>
<div class="acts2">
  <button class="ghost" id="read">Read a tag</button>
  <button class="ghost" id="copyghost" hidden>Copy URL</button>
  <button class="ghost" id="stop" hidden>Stop reading</button>
</div>

<script>
const KEY = 'vinyl.written.v1';
const HAS_NFC = 'NDEFReader' in window;
let tags = [], i = 0, written = new Set(), scanCtl = null;

const $ = id => document.getElementById(id);

function setStatus(msg, kind) {
  const el = $('status');
  el.textContent = msg || '';
  el.className = 'status' + (kind ? ' ' + kind : '');
}

function load() {
  try { written = new Set(JSON.parse(localStorage.getItem(KEY) || '[]')); } catch (e) {}
}

function save() {
  localStorage.setItem(KEY, JSON.stringify([...written]));
}

function firstUnwritten() {
  const k = tags.findIndex(t => !written.has(String(t.id)));
  return k === -1 ? 0 : k;
}

function render() {
  if (!tags.length) { $('who').textContent = 'no tags'; return; }
  const t = tags[i];
  const isDone = written.has(String(t.id));
  $('art').style.backgroundImage = `url("/art/${t.id}.jpg")`;
  $('who').textContent = t.artist || '';
  $('what').textContent = t.title || '';
  $('meta').textContent = [t.bpm_range, (t.tracks || 0) + ' cuts'].filter(Boolean).join(' · ');
  $('url').textContent = t.url;
  $('count').textContent = (i + 1) + '/' + tags.length;
  $('prog').textContent = written.size + ' written';
  $('prog').className = written.size === tags.length ? 'done' : '';
  $('next').textContent = isDone ? 'Written ✓' : 'Wrote it ✓';
  $('next').className = isDone ? 'done' : '';
}

function markWritten(t) {
  written.add(String(t.id));
  save();
  const k = tags.findIndex(x => !written.has(String(x.id)));
  if (k !== -1) i = k;
  render();
}

function nfcError(e) {
  switch (e && e.name) {
    case 'NotAllowedError':  return 'nfc permission denied — allow nfc for this site';
    case 'NotSupportedError': return 'no nfc hardware or browser support';
    case 'NotReadableError':  return 'tag slipped — hold still and retry';
    case 'NetworkError':      return 'tag is read-only or not ndef formatted';
    case 'TimeoutError':
    case 'AbortError':        return 'no tag detected — tap again';
    case 'InvalidStateError': return 'another nfc scan is running — stop it first';
    default:                  return 'nfc failed: ' + ((e && e.name) || 'unknown');
  }
}

async function writeTag(t) {
  if (!t) return;
  if (!HAS_NFC) return copy(t.url);
  setStatus('hold the top of the phone to the sticker…');
  try {
    const ndef = new NDEFReader();
    await ndef.write(
      { records: [{ recordType: 'url', data: t.url }] },
      { signal: AbortSignal.timeout(20000) }
    );
    setStatus('written ✓ ' + (t.artist || '') + ' — ' + (t.title || ''), 'ok');
    markWritten(t);
  } catch (e) {
    setStatus(nfcError(e), 'err');
  }
}

function stopRead() {
  if (scanCtl) { try { scanCtl.abort(); } catch (e) {} scanCtl = null; }
  $('read').hidden = false;
  $('stop').hidden = true;
}

async function startRead() {
  if (!HAS_NFC) { setStatus('this browser has no web nfc', 'err'); return; }
  stopRead();
  scanCtl = new AbortController();
  try {
    const ndef = new NDEFReader();
    await ndef.scan({ signal: scanCtl.signal });
    $('read').hidden = true;
    $('stop').hidden = false;
    setStatus('hold a tag to the phone…');
    ndef.addEventListener('reading', ({ message, serialNumber }) => {
      let out = [], url = null;
      for (const rec of message.records) {
        if (rec.recordType === 'url') {
          url = new TextDecoder().decode(rec.data);
          out.push(url);
        } else {
          out.push(rec.recordType);
        }
      }
      const match = url && tags.find(t => t.url === url);
      if (match) { i = tags.indexOf(match); render(); }
      setStatus(
        (serialNumber ? serialNumber + ' → ' : '') +
        (match ? (match.artist || '') + ' — ' + (match.title || '') : (out.join(' · ') || 'empty tag')),
        'ok'
      );
      stopRead();
    });
    ndef.addEventListener('readingerror', () => {
      setStatus('could not read that tag — try again', 'err');
      stopRead();
    });
  } catch (e) {
    setStatus(nfcError(e), 'err');
    stopRead();
  }
}

async function copy(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch (e) {
    const ta = document.createElement('textarea');
    ta.value = text; document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); } catch (e2) {}
    ta.remove(); return false;
  }
}

$('copy').onclick = () => {
  const t = tags[i]; if (!t) return;
  writeTag(t);
};

$('copyghost').onclick = async () => {
  const t = tags[i]; if (!t) return;
  const ok = await copy(t.url);
  setStatus(ok ? 'url copied' : 'copy failed', ok ? 'ok' : 'err');
};

$('next').onclick = () => {
  const t = tags[i]; if (!t) return;
  markWritten(t);
};

$('prev').onclick = () => { i = (i - 1 + tags.length) % tags.length; render(); };
$('read').onclick = startRead;
$('stop').onclick = () => { stopRead(); setStatus('stopped'); };

function setPlatform() {
  if (HAS_NFC) {
    $('copy').textContent = 'Write to tag';
    $('copyghost').hidden = false;
    $('hint').textContent = 'Hold the top of the phone flat to the sticker. Android Chrome only — iOS has no Web NFC.';
    setStatus('web nfc ready');
  } else {
    $('read').hidden = true;
    $('hint').textContent = 'No Web NFC here (iOS has none). NFC Tools → Write → Add a Record → URL → paste → Write.';
    setStatus('copy mode — use nfc tools');
  }
}

setPlatform();
fetch('/tags.json').then(r => r.json()).then(d => {
  tags = d; load(); i = firstUnwritten(); render();
}).catch(() => { $('who').textContent = 'could not load tags'; });
</script>
</body></html>
"""


def build(dist):
    import os
    os.makedirs(os.path.join(dist, "write"), exist_ok=True)
    with open(os.path.join(dist, "write", "index.html"), "w") as f:
        f.write(HTML)
    return os.path.join(dist, "write", "index.html")
