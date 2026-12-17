import unittest
from dataclasses import replace
from contextlib import closing
import json

from logistream.core.ledger import GENESIS, Ledger, Record, encode
from reproduction.raw_record_dev import CODECS, LIMIT
from reproduction.raw_record_scope_dev import DerivedReferences

FIRST = (1, "A", "keep")
CASES = (
    ("same", (2, "A", "keep"), True, True),
    ("acl", (2, "B", "keep"), True, False),
    ("retention", (2, "A", "hold"), True, False),
    ("both", (2, "B", "hold"), True, False),
    ("different-bytes", (2, "A", "keep"), False, False),
)
ACTIONS = ("normal", "withdraw", "corrupt", "budget")


class RawScopeDiagnostic(unittest.TestCase):
    def trial(self, other, same_bytes, codec, action, has_other):
        record = Record("parent(a,b)", "fixture", 1)
        twin = record if same_bytes else replace(record, source="other")
        admit = Record(record.raw, "operator", 2, "ADMIT", 1)
        ledger = Ledger(":memory:")
        try:
            cut = ledger.append(GENESIS, (record, twin))
            tip = ledger.append(cut, (admit, replace(admit, ref=2)))
            cache = DerivedReferences(ledger, tip, (FIRST, other), codec)
            cache.publish(1)
            if has_other:
                cache.publish(2)
            blocks_before = len(cache.blocks)
            other_budget = LIMIT
            if action == "withdraw":
                tip = ledger.append(tip, (replace(admit, ref=2, acquired=3,
                                                  status="RETRACT"),))
                cache.withdraw(tip, 2)
            elif action == "corrupt" and has_other:
                key = cache.refs[2][0]
                slot = cache.blocks[key]
                cache.blocks[key] = replace(slot, block=replace(slot.block, data=b"!"))
            elif action == "budget":
                other_budget = 1
            a, b = cache.observe(1, LIMIT), cache.observe(2, other_budget)
            raw1, digest1 = encode(GENESIS, record)
            raw2, digest2 = encode(digest1, twin)
            for rid, value, wanted, digest, scope in (
                (1, a, raw1, digest1, FIRST), (2, b, raw2, digest2, other)
            ):
                if value is not None:
                    binding, raw = value
                    self.assertEqual(raw, wanted.encode())
                    metadata = json.loads(binding)
                    self.assertEqual(metadata["id"], [rid, digest])
                    self.assertEqual((metadata["acl"], metadata["retention"]), scope[1:])
            self.assertEqual(ledger.read(tip, 1)[1:], ((record,), digest1))
            self.assertEqual(ledger.read(tip, 2)[1:], ((record, twin), cut))
            snapshot, events, final = ledger.read(tip)
            self.assertEqual(final, tip)
            self.assertEqual(snapshot.facts, {("parent", "a", "b")})
            self.assertEqual(len(events), 5 if action == "withdraw" else 4)
            return a, b, blocks_before
        finally:
            ledger.close()

    def test_fixed_forty(self):
        for codec in CODECS:
            for name, other, same, shares in CASES:
                for action in ACTIONS:
                    with self.subTest(codec=codec, case=name, action=action):
                        a, b, count = self.trial(other, same, codec, action, True)
                        self.assertEqual(count, 1 if shares else 2)
                        self.assertEqual(a is not None, not (shares and action == "corrupt"))
                        self.assertEqual(b is not None, action == "normal")
                        if shares and action == "normal":
                            self.assertEqual(a[1], b[1])
                            self.assertNotEqual(a[0], b[0])

    def test_eight_other_scope_pairs(self):
        for codec in CODECS:
            for action in ACTIONS:
                with self.subTest(codec=codec, action=action):
                    other = (2, "B", "hold")
                    absent = self.trial(other, True, codec, action, False)
                    present = self.trial(other, True, codec, action, True)
                    self.assertEqual(absent[0], present[0])
                    self.assertIsNotNone(absent[0])
                    self.assertIsNone(absent[1])

    def test_exact_ids_scope_tags_and_budget_refuse_without_mutation(self):
        r = Record("parent(a,b)", "fixture", 1)
        admit = Record(r.raw, "operator", 2, "ADMIT", 1)
        ledger = Ledger(":memory:")
        try:
            cut = ledger.append(GENESIS, (r, r))
            tip = ledger.append(cut, (admit, replace(admit, acquired=3, status="RETRACT")))
            for codec in CODECS:
                with self.subTest(codec=codec):
                    for bad in (True, 1.0, 0, -1, "1"):
                        with self.assertRaises(ValueError):
                            DerivedReferences(ledger, tip, ((bad, "A", "keep"),), codec)
                    for bad in (True, 1, 1.0, "", " "):
                        for labels in ((bad, "keep"), ("A", bad)):
                            with self.assertRaises(ValueError):
                                DerivedReferences(ledger, tip, ((1, *labels),), codec)
                    cache = DerivedReferences(ledger, tip, (FIRST, (2, "B", "hold")), codec)
                    cache.publish(1)
                    cache.publish(2)
                    refs, blocks = cache.refs.copy(), cache.blocks.copy()
                    original = ledger.read(tip)
                    old = ledger.read(tip, 2)
                    positive = cache.observe(1, LIMIT)
                    self.assertIsNotNone(positive)
                    for bad in (True, 1.0, 0, -1, "1"):
                        with self.assertRaises(ValueError):
                            cache.publish(bad)
                        with self.assertRaises(ValueError):
                            cache.withdraw(tip, bad)
                        self.assertIsNone(cache.observe(bad, LIMIT))
                    for budget in (True, 0, len(positive[1]) - 1, LIMIT + 1):
                        self.assertIsNone(cache.observe(1, budget))
                    self.assertEqual(cache.observe(1, len(positive[1])), positive)
                    self.assertEqual(cache.refs, refs)
                    self.assertEqual(cache.blocks, blocks)
                    local, foreign = cache.refs[1][0], cache.refs[2][0]
                    genuine = blocks[local]
                    for misplaced in (blocks[foreign], blocks[foreign].block,
                                      replace(genuine, codec="unknown/2"),
                                      replace(genuine, scope=(True, "keep"))):
                        cache.blocks[local] = misplaced
                        injected = cache.blocks.copy()
                        self.assertIsNone(cache.observe(1, LIMIT))
                        self.assertIsNotNone(cache.observe(2, LIMIT))
                        self.assertEqual(cache.blocks, injected)
                        self.assertEqual(cache.refs, refs)
                        self.assertEqual(ledger.read(tip), original)
                        self.assertEqual(ledger.read(tip, 2), old)
                    cache.blocks[local] = genuine
                    self.assertEqual(cache.observe(1, LIMIT), positive)
                    cache.withdraw(tip, 1)
                    self.assertIsNone(cache.observe(1, LIMIT))
                    self.assertIsNotNone(cache.observe(2, LIMIT))
                    self.assertEqual(ledger.read(tip), original)
        finally:
            ledger.close()


    def test_scalar_labels_round_trip_without_normalization_or_new_bytes(self):
        from hashlib import sha256

        record = Record("parent(a,b)", "fixture", 1)
        with closing(Ledger(":memory:")) as ledger:
            tip = ledger.append(GENESIS, (record,))
            encoded, digest = encode(GENESIS, record)
            raw = encoded.encode("utf-8")
            for codec in CODECS:
                for a, b in (("A", "keep"), ("\U0001f642", "\U0010ffff"),
                             ("\ud7ff\ue000", "e\u0301"), ("é", "keep")):
                    with self.subTest(codec=codec, acl=a, retention=b):
                        cache = DerivedReferences(ledger, tip, ((1, a, b),), codec)
                        cache.publish(1)
                        expected = json.dumps({
                            "id": [1, digest], "schema": "dev-parents-v1",
                            "acl": a, "retention": b, "content_sha256": sha256(raw).hexdigest(),
                        }, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
                        self.assertEqual(cache.observe(1, LIMIT), (expected, raw))
                        values = json.loads(expected)
                        self.assertEqual((values["acl"], values["retention"]), (a, b))
                for field in (0, 1):
                    scopes = []
                    for spelling in ("é", "e\u0301"):
                        labels = ["A", "keep"]
                        labels[field] = spelling
                        cache = DerivedReferences(ledger, tip, ((1, *labels),), codec)
                        cache.publish(1)
                        scopes.append(cache)
                    left, right = scopes
                    key = left.refs[1][0]
                    other = right.refs[1][0]
                    self.assertEqual(key[2:], other[2:])
                    self.assertNotEqual(key[:2], other[:2])
                    original = left.observe(1, LIMIT)
                    self.assertNotEqual(original[0], right.observe(1, LIMIT)[0])
                    left.blocks[key] = right.blocks[other]
                    self.assertIsNone(left.observe(1, LIMIT))

    def test_surrogates_in_either_label_are_refused(self):
        with closing(Ledger(":memory:")) as ledger:
            tip = ledger.append(GENESIS, (Record("parent(a,b)", "fixture", 1),))
            for codec in CODECS:
                for bad in ("\ud83d\ude42", "x\ud800", "\udbff", "\udc00", "\udfff"):
                    for a, b in ((bad, "keep"), ("A", bad)):
                        with self.subTest(codec=codec, acl=a, retention=b):
                            with self.assertRaisesRegex(ValueError, "Unicode scalar"):
                                DerivedReferences(ledger, tip, ((1, a, b),), codec)
            self.assertEqual(ledger.read(tip)[2], tip)
