"""#206: both layouts decode the same independently selected workset."""
from dataclasses import replace
import struct
import unittest

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import admit, retract
from reproduction import proof_root_layouts_dev as codec
from reproduction import proof_root_manifest_dev as manifest
from tests.test_proof_root_manifest_dev import (
    A, A1, AB, AC, B, B1, BOTH, C1, GOAL, PREFIX, RULES, independently_expected,
)


FLAT, INTERNED = codec.Layout
SAME, DIFFERENT = manifest.Match.SAME, manifest.Match.DIFFERENT


def u64s(values):
    return struct.pack(f">{len(values)}Q", *values)


def independent_header(layout, tip):
    # Two roots, each (rule, leaf count, raw/admit, raw/admit): 6 u64 per root.
    # Add one u64 for root count; leave out the 5-byte LSRM marker.
    prefix = independently_expected(tip)[5:-(1 + 2*6)*8]
    return b"LSRA\x01" + bytes((layout.value,)) + prefix


class DirectRootLayouts(unittest.TestCase):
    def ledger(self, prefix=PREFIX):
        s = Ledger(":memory:")
        self.addCleanup(s.close)
        return s, s.append(GENESIS, prefix)

    def pack(self, layout, s, t, roots=BOTH, query=GOAL, rules=RULES):
        return codec.encode(layout, ledger=s, tip=t, query=query, rules=rules, roots=roots)

    def load(self, layout, frame, s, t, roots=BOTH, query=GOAL, rules=RULES):
        return codec.decode(layout, frame, ledger=s, tip=t, query=query,
                            rules=rules, expected_roots=roots)

    def test_independent_bytes_and_lossless_roundtrip_in_both_layouts(self):
        s, t = self.ledger()
        fixed_frame = {
            FLAT: b"LSRA\x01\x00" + independently_expected(t)[5:],
            INTERNED: independent_header(INTERNED, t) + u64s((
                3, 1, 2, 3, 4, 5, 6,  # sorted distinct A, B, C
                2, 0, 2, 0, 1, 1, 2, 0, 2,  # AB and AC each refer to A at index 0
            )),
        }
        for layout in codec.Layout:
            frame = fixed_frame[layout]
            with self.subTest(layout=layout):
                restored = self.load(layout, frame, s, t)
                self.assertEqual(restored, codec.Decoded(SAME, BOTH))
                self.assertIsNot(restored.roots, BOTH)
                self.assertEqual(self.pack(layout, s, t, restored.roots), frame)
                for other in codec.Layout:
                    if other is not layout:
                        self.assertEqual(self.pack(other, s, t, restored.roots), fixed_frame[other])
                        self.assertEqual(self.load(other, frame, s, t), codec.Decoded(DIFFERENT))
                self.assertEqual(restored.roots[0].origins[0], restored.roots[1].origins[0])

    def test_missing_added_wrong_or_reordered_roots_do_not_match(self):
        s, t = self.ledger()
        bc = manifest.Root(2, (B1, C1))
        for layout in codec.Layout:
            for roots in ((), (AB,), (AC,), (bc,), (*BOTH, bc)):
                frame = self.pack(layout, s, t, roots)
                self.assertEqual(self.load(layout, frame, s, t, roots), codec.Decoded(SAME, roots))
                self.assertEqual(self.load(layout, frame, s, t), codec.Decoded(DIFFERENT))
            full = self.pack(layout, s, t)
            self.assertEqual(self.load(layout, full, s, t, (AB,)), codec.Decoded(DIFFERENT))
            with self.assertRaises(manifest.InvalidManifest):
                self.pack(layout, s, t, BOTH[::-1])
            with self.assertRaises(manifest.InvalidManifest):
                self.pack(layout, s, t, (manifest.Root(False, (A1, B1)),))

    def test_different_active_origins_of_same_atom_do_not_coalesce(self):
        s, t = self.ledger()
        t = s.append(t, (PREFIX[0], admit(A, 7)))
        other_ab = replace(AB, origins=(manifest.Origin(7, 8), B1))
        roots = (AB, other_ab)
        for layout in codec.Layout:
            data = self.pack(layout, s, t, roots)
            self.assertEqual(self.load(layout, data, s, t, roots), codec.Decoded(SAME, roots))
            self.assertEqual(self.load(layout, data, s, t, (AB,)), codec.Decoded(DIFFERENT))

    def test_equal_root_bodies_do_not_override_source_query_or_rule_identity(self):
        s, t = self.ledger()
        other, u = self.ledger((replace(PREFIX[0], source="other-report"), *PREFIX[1:]))
        reordered = (*RULES[:2], RULES[3], RULES[2])  # same retained rule IDs, different context
        for layout in codec.Layout:
            data = self.pack(layout, s, t)
            self.assertEqual(self.load(layout, data, other, u), codec.Decoded(DIFFERENT))
            self.assertEqual(self.load(layout, data, s, t, rules=reordered), codec.Decoded(DIFFERENT))
            empty = self.pack(layout, s, t, ())
            self.assertEqual(self.load(layout, empty, s, t, (), query=("ancestor", "a", "b")),
                             codec.Decoded(DIFFERENT))

    def test_intern_aliases_are_not_canonical_even_when_all_roots_expand_correctly(self):
        s, t = self.ledger()
        h = independent_header(INTERNED, t)
        cases = {
            "permuted table, adjusted indices": (
                3, 3, 4, 1, 2, 5, 6, 2, 0, 2, 1, 0, 1, 2, 1, 2,
            ),
            "duplicate A, both copies used": (
                4, 1, 2, 1, 2, 3, 4, 5, 6, 2, 0, 2, 0, 2, 1, 2, 1, 3,
            ),
        }
        for label, body in cases.items():
            with self.subTest(label=label):
                self.assertEqual(self.load(INTERNED, h + u64s(body), s, t), codec.Decoded(DIFFERENT))
        unused_c = (3, 1, 2, 3, 4, 5, 6, 1, 0, 2, 0, 1)
        self.assertEqual(self.load(INTERNED, h + u64s(unused_c), s, t, (AB,)),
                         codec.Decoded(DIFFERENT))

    def test_truncated_malformed_or_tail_payloads_fail_closed(self):
        s, t = self.ledger()
        for layout in codec.Layout:
            frame = self.pack(layout, s, t)
            for i in range(len(frame)):
                self.assertEqual(self.load(layout, frame[:i], s, t), codec.Decoded(DIFFERENT))
            self.assertEqual(self.load(layout, frame + b"\0", s, t), codec.Decoded(DIFFERENT))
            self.assertEqual(self.load(layout, bytearray(frame), s, t), codec.Decoded(DIFFERENT))
            self.assertEqual(self.load(layout, b"\0" * (codec.MAX_BYTES + 1), s, t),
                             codec.Decoded(DIFFERENT))
        # Syntactically valid lengths, unusable references or wrong premise order.
        for layout, numbers in (
            (INTERNED, (3, 1, 2, 3, 4, 5, 6, 2, 0, 2, 0, 3, 1, 2, 0, 2)),
            (INTERNED, (3, 1, 2, 3, 4, 5, 6, 2, 0, 2, 0, 2**64 - 1, 1, 2, 0, 2)),
            (INTERNED, (2**64 - 1,)),
            (FLAT, (2**64 - 1,)),
            (FLAT, (1, 0, 0)),
            (FLAT, (1, 0, 2**64 - 1)),
            (FLAT, (2, 0, 2, 3, 4, 1, 2, 1, 2, 1, 2, 5, 6)),
            (FLAT, (2, 0, 2, 0, 2, 3, 4, 1, 2, 1, 2, 5, 6)),
        ):
            with self.subTest(layout=layout, numbers=numbers):
                frame = independent_header(layout, t) + u64s(numbers)
                self.assertEqual(self.load(layout, frame, s, t), codec.Decoded(DIFFERENT))

    def test_current_history_and_same_ordinal_admit_cannot_be_relabelled(self):
        s, t = self.ledger()
        old = {layout: self.pack(layout, s, t) for layout in codec.Layout}
        removed = s.append(t, (retract(B, 3),))
        for layout, data in old.items():
            self.assertEqual(self.load(layout, data, s, t), codec.Decoded(manifest.Match.HISTORY_UNAVAILABLE))
            self.assertEqual(self.load(layout, data, s, removed, (AC,)), codec.Decoded(DIFFERENT))
        former = {layout: self.pack(layout, s, removed, (AC,)) for layout in codec.Layout}

        restored_tip = s.append(removed, (retract(A, 1), admit(A, 1)))
        current = (manifest.Root(1, (manifest.Origin(1, 9), C1)),)
        # Same query and raw ordinals, a new activation. A correct fresh header
        # cannot launder the old payload when the decoded leaf is still (1,2).
        for layout, stale in former.items():
            self.assertEqual(self.load(layout, stale, s, restored_tip, (AC,)),
                             codec.Decoded(manifest.Match.INVALID_EXPECTATION))
            fresh = self.pack(layout, s, restored_tip, current)
            if layout is FLAT:
                stale_body = u64s((1, 1, 2, 1, 2, 5, 6))
            else:
                stale_body = u64s((2, 1, 2, 5, 6, 1, 1, 2, 0, 1))
            transplanted = fresh[:-len(stale_body)] + stale_body
            self.assertEqual(self.load(layout, transplanted, s, restored_tip, current),
                             codec.Decoded(DIFFERENT))
            self.assertEqual(self.load(layout, fresh, s, restored_tip, current),
                             codec.Decoded(SAME, current))
        self.assertEqual(s.read(restored_tip)[1], (*PREFIX, retract(B, 3), retract(A, 1), admit(A, 1)))


if __name__ == "__main__":
    unittest.main()
