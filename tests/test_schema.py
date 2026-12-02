"""Tests for the key conversion and the canonical cut shape.

These exist because the same conversion was written four times, three of them
wrong, and nothing caught it: every stage was internally consistent, so a batch
of 182 cuts looked fine while printing the wrong key on every page.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openkey import camelot_to_open, note_to_open, display   # noqa: E402
import schema                                                 # noqa: E402


class TestCamelot(unittest.TestCase):
    def test_anchors(self):
        # 8A/8B are the relative pair the whole numbering hangs off.
        self.assertEqual(camelot_to_open("8A"), "1m")
        self.assertEqual(camelot_to_open("8B"), "1d")

    def test_minor_counts_from_a(self):
        self.assertEqual(camelot_to_open("5A"), "10m")   # C minor
        self.assertEqual(camelot_to_open("6A"), "11m")   # G minor
        self.assertEqual(camelot_to_open("11A"), "4m")   # F# minor
        self.assertEqual(camelot_to_open("1A"), "6m")    # Ab minor

    def test_major_counts_from_c(self):
        self.assertEqual(camelot_to_open("6B"), "11d")   # Bb major
        self.assertEqual(camelot_to_open("12B"), "5d")   # E major
        self.assertEqual(camelot_to_open("9B"), "2d")    # G major

    def test_junk(self):
        self.assertIsNone(camelot_to_open(""))
        self.assertIsNone(camelot_to_open("13A"))
        self.assertIsNone(camelot_to_open("H"))


class TestNotes(unittest.TestCase):
    def test_minor(self):
        self.assertEqual(note_to_open("A", "minor"), "1m")
        self.assertEqual(note_to_open("C", "minor"), "10m")
        self.assertEqual(note_to_open("F", "minor"), "9m")

    def test_major(self):
        self.assertEqual(note_to_open("C", "major"), "1d")
        self.assertEqual(note_to_open("G", "major"), "2d")
        self.assertEqual(note_to_open("Eb", "major"), "10d")

    def test_enharmonics(self):
        self.assertEqual(note_to_open("Db", "major"), note_to_open("C#", "major"))
        self.assertEqual(note_to_open("Bb", "major"), "11d")


class TestDisplay(unittest.TestCase):
    def test_every_shape(self):
        self.assertEqual(display({"key": 11, "mode": "A"}), "4m")
        self.assertEqual(display({"key": "F Minor"}), "9m")
        self.assertEqual(display({"key": "4m"}), "4m")
        self.assertEqual(display({"camelot": "11A"}), "4m")
        self.assertEqual(display({"key": None}), "")
        self.assertEqual(display({}), "")

    def test_camelot_wins_over_stale_key(self):
        # a row mid-migration can hold both; camelot is the source of truth
        self.assertEqual(display({"camelot": "5A", "key": "1m"}), "10m")


class TestNormalize(unittest.TestCase):
    def test_legacy_rekordbox(self):
        cut, warn = schema.normalize_cut({"n": "A1", "title": "x", "key": 11,
                                          "mode": "A", "key_source": "rekordbox"})
        self.assertEqual(cut["key"], "4m")
        self.assertEqual(cut["camelot"], "11A")
        self.assertNotIn("mode", cut)
        self.assertEqual(warn, [])

    def test_note_name(self):
        cut, _ = schema.normalize_cut({"n": "A1", "title": "x", "key": "F Minor",
                                       "key_source": "beatport"})
        self.assertEqual(cut["key"], "9m")

    def test_bpm_coercion(self):
        self.assertEqual(schema.normalize_cut({"bpm": "128"})[0]["bpm"], 128.0)
        self.assertIsNone(schema.normalize_cut({"bpm": "fast"})[0]["bpm"])

    def test_unknown_source_is_flagged(self):
        _, warn = schema.normalize_cut({"bpm": 128, "bpm_source": "vibes"})
        self.assertTrue(any("unknown source" in w for w in warn))

    def test_validate_catches_bad_rows(self):
        doc = {"records": [{"id": 1, "artist": "a", "title": "t",
                            "sides": {"A": [{"n": "A1", "title": "x", "bpm": 400}]}}]}
        problems = schema.validate(doc)
        self.assertTrue(any("out of range" in p for p in problems))

    def test_validate_catches_duplicate_ids(self):
        doc = {"records": [{"id": 1, "artist": "a", "title": "t", "sides": {}},
                           {"id": 1, "artist": "b", "title": "u", "sides": {}}]}
        self.assertTrue(any("duplicate" in p for p in schema.validate(doc)))


if __name__ == "__main__":
    unittest.main()
