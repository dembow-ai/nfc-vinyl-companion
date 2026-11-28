# NFC tagging — vinyl shelf

Everything here is grounded in what this repository actually emits. Nothing is
aspirational.

## 1. What you are writing

An **NTAG215** sticker carries an **NDEF URI record** — nothing more. The phone
reads that URI and opens it. There is no app, no pairing, no battery in the tag.

```
NDEF record: URI  →  https://vinyl.bonkdj.com/38978342/
```

Capacity is irrelevant at this size:

```
NTAG215 usable        504 bytes
URI record overhead   ~5 bytes
your longest URL      34 chars
```

So one URL record, formatted NDEF, finished. A tag holds this and 460 spare bytes.

**Do not lock the tag.** Locking (making it permanently read-only) is offered by
every writer app and is irreversible. If a sleeve is re-catalogued, a slug changes,
or the domain moves, a locked tag is landfill. Leave it writable.

**Do not password-protect it** (NTAG215 PWD/PACK) for this use. Password protection
stops *other people* rewriting your tag, but it also stops your own phone's Shortcuts
and any future tooling, and iOS surfaces nothing useful when it fails — the tag just
stops responding. This is a shelf, not a locker.

## 2. The tutorial — iPhone + NFC Tools

Per tag, four interactions:

1. Open **NFC Tools** → **Write** tab
2. **Add a Record** → **URL / URI**
3. Paste the sleeve URL → **OK**
4. **Write** → hold the top of the iPhone against the sticker until it confirms

The NFC antenna on an iPhone is the **top edge**, near the camera. Flat contact,
2 cm, hold still for about a second. Loose hovering is the single most common
cause of "write failed".

Then **verify** before moving on: lock the phone, tap the finished tag to the top
edge, and watch for the notification. If the banner appears and the page opens,
that tag is done. If nothing happens, the tag was never formatted NDEF — erase it
in NFC Tools and try again rather than writing on top of it.

## 3. Reading — what to expect

| Phone state | What happens on tap |
|---|---|
| Locked | Banner appears; tap it to open Safari |
| Unlocked, home screen | Banner appears; tap to open |
| Inside another app | Banner appears at the top |

iOS will not silently open a URL from a background tap — that one extra tap is a
security property of the platform, not something a tag can avoid.

## 4. Automation, in order of how much it actually saves

**Tier 0 — a spreadsheet.** `tags.csv` already exists: id, url, artist, title.
Workable, but you copy-paste 33 times on a phone.

**Tier 1 — the writer page (`/write/`).** One record on screen: art, artist, title,
BPM range, and a Copy button. Tap *Wrote it* and it advances, remembering progress
in localStorage so a reload doesn't lose your place. This is what the crate uses.

```
/write/  →  art · artist · title · 132–138 BPM · 4 cuts
            https://vinyl.bonkdj.com/38978342/
            [ ‹ ]  [ Copy URL ]  [ Wrote it ✓ ]     3/33 · 2 written
```

**Tier 2 — a USB reader and a script.** An ACR122U (~$30) plus `nfcpy` writes tags
from the Mac with zero phone taps — faster than four touches each, but *untested
here*: no reader is attached and `nfcpy` is not installed on this machine. Treat
any script for it as unverified until it runs once on real hardware.

**Not a tier — iOS Shortcuts.** Shortcuts can *read* NFC tags (an NFC automation
can run a shortcut on tap) but it cannot *write* one. Writing needs a third-party
app's entitlements. Any guide claiming a pure-Shortcuts write flow is wrong.

## 5. Order to write them in

Collection order is not shelf order. Sort by how the records physically sit, or
you will hunt. `/write/` follows the crate; if you want a different order, reorder
`records.json` before building.

Write **one tag first**, top of the list, and tap it end to end. Finding a systematic
mistake on tag one costs a URL; finding it on tag thirty costs thirty stickers.
