from hashlib import sha256
from json import loads
import unittest
from unittest.mock import patch

from reproduction import raw_backlink_dev as dev
from reproduction.raw_record_dev import CODECS, originals, pack


class RawBacklinkTests(unittest.TestCase):
    def test_only_backlink_changes(self):
        before = tuple(originals())
        original = before[0]
        binding, raw = original
        rid, tip = loads(binding)["id"]
        ref = dev.Backlink(rid, tip, 0, len(raw), sha256(raw).hexdigest())
        block = pack(original, CODECS[1])
        summary = "parent relation mentioned"
        cards = ((summary, block, ref), (summary, block, None))
        with patch.object(dev, "restore", wraps=dev.restore) as restore:
            got = [dev.trace(candidate, original, link) for _, candidate, link in cards]
            self.assertEqual(got, ["TRACEABLE", "UNKNOWN"])
            restore.assert_called_once_with(block, original, CODECS[1], dev.LIMIT)
        self.assertEqual(tuple(originals()), before)
        self.assertEqual(block, pack(original, CODECS[1]))
