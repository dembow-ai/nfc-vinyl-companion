# NFC Vinyl Companion

A phone-first page for every record in the crate, reachable by tapping the sleeve
against a phone. One NTAG215 sticker per sleeve carries `https://vinyl.bonkdj.com/<discogs_id>/`,
and that page shows the pressing, the cover, every cut with its side, track number,
BPM and Open Key — plus a live microphone tempo counter for records that have no
metadata yet.

The numeric Discogs id is the canonical URL by design: `/r/<id>/` and
`<artist>-<album>` slugs 301 to it, so a tag written years ago never breaks.

## What is in here

| path | role |
|---|---|
| `discogs_collect.py`, `add_record.py` | pull a release from Discogs into `records.json` |
| `build.py` | render `dist/` — index, one page per record, `/write/`, `/bpm/` |
| `templates/` | the sleeve page and index templates |
| `static/tempo.js`, `static/tempo-worklet.js` | microphone tempo estimator (shared by every page) |
| `tempo.py` | builds the standalone `/bpm/` page |
| `nfc_export.py` | one URL per tag, plus a printable `out/labels.html` |
| `writepage.py` | the phone-side writer at `/write/` |
| `test/lock_suite.py` | end-to-end lock behaviour suite (12 cases) |
| `art/` | cover art fetched per release |

## Build and deploy

```
python3 build.py
npx wrangler pages deploy dist --project-name vinyl --commit-dirty=true
```

`build.py` wipes `dist/` on every run, so anything placed there by hand is gone
afterwards. It also emits `/tags.json` for the writer page and `/bpm/`.

## Tempo estimation

Every sleeve carries a `TEMPO` button in the footer; `/bpm/` is the same estimator
standalone. It samples the microphone in an AudioWorklet, estimates tempo from a
spectral-flux tempogram with a tempo prior, and locks onto a reading only when
several windows agree. Details, including the lock rules and why they are shaped
that way, are in [TEMPO.md](TEMPO.md).

## Metadata honesty

BPM and key are never guessed. Values carry `bpm_source` / `key_source` so a wrong
number is attributable — Rekordbox first, local Essentia analysis second, online
catalogues last. A cut with no reliable source stays blank and the page says how
many are unanalysed rather than filling the gap with a plausible-looking number.
