"""Read and write records.json without ever leaving it half-written.

Six scripts used to call `json.dump(data, open(REC, "w"))` directly. That
truncates the file first: a crash, a full disk or a Ctrl-C between truncate and
finish leaves an empty or half-written crate, and there is no backup unless a
script happened to make one. This module is the only writer:

    load()        parse, with a clear error instead of a traceback in main()
    save()        normalise -> validate -> write temp -> fsync -> atomic replace
                  previous file is kept as records.json.bak

Normalising on write means the canonical schema (see schema.py) is enforced at
the boundary rather than trusted from six different call sites.
"""
import json
import os
import shutil
import tempfile

import schema

ROOT = os.path.dirname(os.path.abspath(__file__))
REC = os.path.join(ROOT, "records.json")


class StoreError(RuntimeError):
    pass


def load(path=None):
    path = path or REC
    if not os.path.exists(path):
        raise StoreError(f"{path} does not exist")
    try:
        with open(path) as f:
            doc = json.load(f)
    except json.JSONDecodeError as exc:
        raise StoreError(f"{path} is not valid JSON: {exc}") from exc
    if "records" not in doc:
        raise StoreError(f"{path} has no 'records' key")
    return doc


def save(doc, path=None, strict=True, keep_backup=True):
    """Atomic, validated write. Returns (warnings, problems)."""
    path = path or REC
    doc, warnings = schema.normalize_doc(doc)
    problems = schema.validate(doc)
    if problems and strict:
        raise StoreError("refusing to write: " + "; ".join(problems[:5]))

    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".records-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f, indent=1, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        if keep_backup and os.path.exists(path):
            shutil.copy2(path, path + ".bak")
        os.replace(tmp, path)          # atomic on the same filesystem
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return warnings, problems


if __name__ == "__main__":
    d = load()
    cuts = [c for r in d["records"] for s in r["sides"].values() for c in s]
    print(f"{len(d['records'])} records · {len(cuts)} cuts · "
          f"{sum(1 for c in cuts if c.get('bpm'))} with bpm · "
          f"{sum(1 for c in cuts if c.get('key'))} with key")
    print("structural problems:", schema.validate(d) or "none")
