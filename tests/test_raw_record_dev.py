from dataclasses import replace
from hashlib import sha256
import json
import unittest
from unittest.mock import patch
import zlib

from logistream.core.ledger import GENESIS, Ledger, Record, encode
from reproduction.raw_record_dev import CODECS, LIMIT, originals, pack, restore


class RawRecordDev(unittest.TestCase):
    def test_independent_bytes_and_chain(self):
        # Literal vectors, independent of ledger.encode and fixture generation.
        rows = tuple(originals())
        self.assertEqual(len(rows), 4)
        tip = sha256(b"parents-v1/abcdefgh").hexdigest()
        for i, (source, status, ref) in enumerate((
            ("\\u89b3\\u6e2cA", "REPORTED", 0), ("\\u89b3\\u6e2cB", "REPORTED", 0),
            ("operator", "ADMIT", 1), ("operator", "RETRACT", 1),
        ), 1):
            raw = ('{"acquired":%d,"raw":"parent(a,b)","ref":%d,"source":"%s","status":"%s"}'
                   % (i, ref, source, status)).encode("ascii")
            tip = sha256(tip.encode("ascii") + raw).hexdigest()
            for codec in CODECS:
                block = pack(rows[i-1], codec)
                meta, payload = restore(block, rows[i-1], codec, len(raw))
                self.assertEqual(payload, raw)
                self.assertEqual(json.loads(meta), {
                    "id": [i, tip], "schema": "dev-parents-v1", "acl": "dev-only",
                    "retention": "keep", "content_sha256": sha256(raw).hexdigest()})

    def test_equal_payloads_keep_separate_history_pins_and_retractions(self):
        # One synthetic report recorded twice, not two independent sources.
        first = next(originals())
        metadata, raw = json.loads(first[0]), first[1]
        first_tip = metadata["id"][1]
        second_tip = sha256(first_tip.encode("ascii") + raw).hexdigest()
        metadata["id"] = [2, second_tip]
        second = (json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("ascii"), raw)
        for codec in CODECS:
            with self.subTest(codec=codec):
                block = pack(first, codec)
                # Reuse only the encoded data, never the complete occurrence.
                twin = replace(block, binding=second[0])
                for wrong, expected in ((block, second), (twin, first)):
                    with self.assertRaises(ValueError):
                        restore(wrong, expected, codec, len(raw))
                restored = (restore(block, first, codec, len(raw)),
                            restore(twin, second, codec, len(raw)))
                self.assertEqual(restored, (first, second))

                store = Ledger(":memory:")
                self.addCleanup(store.close)
                rows = tuple(Record(**json.loads(payload)) for _, payload in restored)
                tip = store.append(GENESIS, rows)
                self.assertEqual(tip, second_tip)
                self.assertEqual(store.read(tip, 1)[2], first_tip)
                admit = Record("parent(a,b)", "operator", 2, "ADMIT", 1)
                tip = store.append(tip, (admit, replace(admit, ref=2),
                                         replace(admit, acquired=3, status="RETRACT")))
                self.assertEqual(store.read(tip)[0].facts, {("parent", "a", "b")})
                tip = store.append(tip, (replace(admit, acquired=4, status="RETRACT", ref=2),))
                self.assertFalse(store.read(tip)[0].facts)
                self.assertEqual(store.read(tip, 2)[1:], (rows, second_tip))

    def test_manifest_and_budget(self):
        first, second, *_ = originals()
        for codec in CODECS:
            block = pack(first, codec)
            for label in (b"dev-only", b"keep", b"dev-parents-v1", b"content_sha256"):
                missing = replace(block, binding=block.binding.replace(label, b""))
                with self.assertRaises(ValueError):
                    restore(missing, first, codec, LIMIT)
            for bad in (replace(block, binding=second[0]), replace(block, codec="unknown/2"),
                        replace(block, length=block.length+1), replace(block, length=True),
                        replace(block, length=0), replace(block, data=b""),
                        replace(block, data=block.data[:-1]), replace(block, data=block.data+b"!"),
                        replace(block, data=pack(second, codec).data)):
                with self.assertRaises(ValueError):
                    restore(bad, first, codec, LIMIT)
            for budget in (0, block.length-1, True, LIMIT+1):
                with self.assertRaises(ValueError):
                    restore(block, first, codec, budget)
            with self.assertRaises(ValueError):
                pack((first[0], b""), codec)
            with self.assertRaises(ValueError):
                pack((first[0], bytes(LIMIT+1)), codec)

    def test_canonical_size_gate_precedes_compression_and_preserves_ledger_pin(self):
        # The source is small; canonical JSON escapes each control byte.
        reports = tuple(Record("parent(a,b)", "a" + "\x1f" * 72 + "x" * n, 1)
                        for n in (5, 6))
        store = Ledger(":memory:")
        self.addCleanup(store.close)
        old_tip = store.append(GENESIS, reports[:1])
        tip = store.append(old_tip, reports[1:])
        before = store.read(tip)
        prefix = store.read(tip, 1)
        self.assertEqual(prefix[1:], (reports[:1], old_tip))
        self.assertEqual(before[1:], (reports, tip))

        originals_at_cut = []
        for n, previous, digest in ((1, GENESIS, old_tip), (2, old_tip, tip)):
            payload, actual_digest = encode(previous, reports[n - 1])
            self.assertEqual(actual_digest, digest)
            raw = payload.encode("utf-8")
            self.assertEqual(len(raw), LIMIT + n - 1)
            self.assertLess(len(zlib.compress(raw, level=6)), LIMIT)
            binding = json.dumps({
                "id": [n, digest], "schema": "dev-parents-v1", "acl": "dev-only",
                "retention": "keep", "content_sha256": sha256(raw).hexdigest(),
            }, sort_keys=True, separators=(",", ":")).encode("ascii")
            originals_at_cut.append((binding, raw))

        exact, oversized = originals_at_cut
        for codec in CODECS:
            with self.subTest(codec=codec):
                self.assertEqual(restore(pack(exact, codec), exact, codec, LIMIT), exact)
                with patch("reproduction.raw_record_dev.zlib.compress",
                           wraps=zlib.compress) as compress:
                    with self.assertRaises(ValueError):
                        pack(oversized, codec)
                    compress.assert_not_called()
                self.assertEqual(store.read(tip), before)
                self.assertEqual(store.read(tip, 1), prefix)

    def test_no_partial_or_second_stream(self):
        row = next(originals())
        block = pack(row, "zlib/1")
        for data in (zlib.compress(row[1]+b"."), block.data+zlib.compress(b".")):
            with self.assertRaises(ValueError):
                restore(replace(block, data=data), row, block.codec, LIMIT)
