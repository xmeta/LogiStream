"""Local regression controls, not an evaluation split or an independent annotation."""
from hashlib import sha256
import unittest

from logistream.core.faithfulness import UNIQUE, UNSUPPORTED, translate
from reproduction.temporal_frame_dev import PEOPLE, frame


FORWARD = ("prami", "lin", "ken")
REVERSE = ("prami", "ken", "lin")

# Bare, converse, past. The third frame must not lose its temporal restriction.
FRAMES = {
    "japanese": ("リンがケンを愛する。", "ケンがリンを愛する。", "リンがケンを愛した。"),
    "english": ("Lin loves Ken.", "Ken loves Lin.", "Lin loved Ken."),
    "lojban": ("la .lin. prami la .ken.", "la .lin. se prami la .ken.",
               "la .lin. pu prami la .ken."),
    "json": ('{"prami":["lin","ken"]}', '{"prami":["ken","lin"]}',
             '{"prami":["lin","ken"],"tense":"past"}'),
    "datalog": ("prami(lin,ken).", "prami(ken,lin).", "prami(lin,ken,past)."),
}


class TemporalFrames(unittest.TestCase):
    def test_roles_and_explicit_abstention(self):
        for language, (bare, converse, past) in FRAMES.items():
            for text, expected in ((bare, FORWARD), (converse, REVERSE), (past, None)):
                with self.subTest(language=language, text=text):
                    raw = text.encode()
                    rec = frame(language, raw, REVERSE)
                    self.assertEqual(rec.provenance.source_sha256, sha256(raw).hexdigest())
                    self.assertEqual(rec.provenance.language, language)
                    self.assertEqual(rec.provenance.query_origin, "caller")
                    if expected is None:
                        self.assertEqual((rec.status, rec.readings), (UNSUPPORTED, ()))
                    else:
                        self.assertEqual((rec.status, len(rec.readings)), (UNIQUE, 1))
                        self.assertEqual(rec.readings[0].premises, frozenset({expected}))
                        self.assertEqual(rec.readings[0].query, REVERSE)

    def test_passive_and_existing_gap(self):
        raw = "ケンがリンに愛される。".encode()
        self.assertEqual(translate("japanese", raw, PEOPLE, REVERSE).status, UNSUPPORTED)
        rec = frame("japanese", raw, REVERSE)
        self.assertEqual(rec.provenance.frontend, "ja-control-dev@1")
        self.assertEqual(rec.readings[0].premises, frozenset({FORWARD}))

    def test_no_partial_match(self):
        for text in ("ケンがリンに愛された。", "昨日リンがケンを愛する。", "リンが愛する。",
                     "リンがケンを愛さない。", "リンがケンを愛する。以前の話だ。", "彼がケンを愛する。"):
            self.assertEqual(frame("japanese", text.encode(), FORWARD).status, UNSUPPORTED)
        for raw in (bytes([255]), b"x" * 257):
            self.assertEqual(frame("japanese", raw, FORWARD).status, UNSUPPORTED)
