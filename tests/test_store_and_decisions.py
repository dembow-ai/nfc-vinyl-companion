"""Tests for the atomic writer, and for the decision rules that gate data entry.

The store tests matter more than they look: six scripts used to truncate
records.json before writing it, so a crash mid-write lost the whole crate.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import store                                   # noqa: E402
from enrich import decide                      # noqa: E402


def sample_doc():
    return {"site": {"title": "crate"}, "records": [
        {"id": 1, "artist": "A", "title": "One", "sides": {"A": [
            {"n": "A1", "title": "first", "bpm": 128.04, "bpm_source": "rekordbox",
             "key": 5, "mode": "A", "key_source": "rekordbox"},
        ]}},
    ]}


class TestStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "records.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_save_normalises_on_the_way_out(self):
        store.save(sample_doc(), path=self.path)
        cut = json.load(open(self.path))["records"][0]["sides"]["A"][0]
        self.assertEqual(cut["bpm"], 128.0)          # rounded to one decimal
        self.assertEqual(cut["key"], "10m")          # 5A -> C minor -> 10m
        self.assertEqual(cut["camelot"], "5A")

    def test_backup_is_written(self):
        store.save(sample_doc(), path=self.path)
        store.save(sample_doc(), path=self.path)
        self.assertTrue(os.path.exists(self.path + ".bak"))

    def test_no_temp_files_left_behind(self):
        store.save(sample_doc(), path=self.path)
        leftovers = [f for f in os.listdir(self.dir) if f.startswith(".records-")]
        self.assertEqual(leftovers, [])

    def test_invalid_document_is_refused(self):
        bad = sample_doc()
        bad["records"][0]["sides"]["A"][0]["bpm"] = 900
        with self.assertRaises(store.StoreError):
            store.save(bad, path=self.path)
        self.assertFalse(os.path.exists(self.path))

    def test_load_reports_bad_json_clearly(self):
        open(self.path, "w").write("{not json")
        with self.assertRaises(store.StoreError):
            store.load(self.path)


class TestDecide(unittest.TestCase):
    """The committee rule, which is what keeps a coin flip off a sleeve."""

    def ans(self, **bpm):
        return {k: {"bpm": v, "key": None, "note": ""} for k, v in bpm.items()}

    def test_two_agreeing_sources_confirm(self):
        v = decide(self.ans(yoyaku=128.0, beatport=128.0), [])
        self.assertEqual(v["decision"], "confirmed")
        self.assertEqual(v["bpm"], 128.0)

    def test_single_source_never_confirms(self):
        v = decide(self.ans(beatport=86.0), [])
        self.assertEqual(v["decision"], "single")
        self.assertNotEqual(v["decision"], "confirmed")

    def test_octave_pair_counts_as_agreement(self):
        v = decide(self.ans(beatport=69.0, tunebat=138.0), [])
        self.assertEqual(v["decision"], "confirmed")
        self.assertIn(v["bpm"], (69.0, 138.0))

    def test_weak_source_alone_is_held(self):
        v = decide(self.ans(tunebat=174.0), [])
        self.assertEqual(v["decision"], "held")

    def test_strong_disagreement_is_a_conflict(self):
        v = decide(self.ans(beatport=140.0, deezer=100.0), [])
        self.assertIn(v["decision"], ("conflict", "held"))
        self.assertNotEqual(v["decision"], "confirmed")

    def test_neighbours_settle_the_octave(self):
        # 69 vs 138: the record sits around 140, so 138 is the right reading
        v = decide(self.ans(beatport=69.0, deezer=138.0), [140.0, 141.0])
        self.assertEqual(v["bpm"], 138.0)

    def test_nothing_found(self):
        v = decide(self.ans(), [])
        self.assertEqual(v["decision"], "unknown")
        self.assertIsNone(v["bpm"])


if __name__ == "__main__":
    unittest.main()
