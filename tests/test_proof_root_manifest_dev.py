"""#206: independent bytes, real pinned history, and strict workset identity."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import admit, retract
from reproduction import proof_root_manifest_dev as manifest
from tests.test_proof_alternative_origin_dev import A, B, C, GOAL, PREFIX, RULES


A1, B1, C1 = manifest.Origin(1, 2), manifest.Origin(3, 4), manifest.Origin(5, 6)
AB = manifest.Root(0, (A1, B1))
AC = manifest.Root(1, (A1, C1))
BOTH = AB, AC


def independently_expected(tip):
    # Independent byte producer for the fixed case (not encoder self-roundtrip).
    def n(i):
        return i.to_bytes(8, "big")

    def a(predicate, x, y):
        # Only predicates and single ASCII characters in the trusted fixture.
        return (b"\x02" if predicate == "parent" else b"\x00") + n(1) + x.encode() + n(1) + y.encode()

    # The first 3 direct rules and the last self rule are each written explicitly.
    aa, bb, cc = (a("parent", *edge) for edge in (A, B, C))
    q = a("ancestor", "a", "d")
    ground = (b"LSGS\x01" + n(6) + n(3) + aa + bb + cc + n(4)
              + q + n(2) + aa + bb + q + n(2) + aa + cc
              + q + n(2) + bb + cc + q + n(1) + q)
    numbers = (2, 0, 2, 1, 2, 3, 4, 1, 2, 1, 2, 5, 6)
    return (b"LSRM\x01" + bytes.fromhex(tip) + n(len(ground)) + ground + q
            + b"".join(n(i) for i in numbers))


class CanonicalRootManifest(unittest.TestCase):
    def ledger(self, prefix=PREFIX):
        s = Ledger(":memory:")
        self.addCleanup(s.close)
        return s, s.append(GENESIS, prefix)

    def encode(self, s, tip, roots=BOTH, rules=RULES, query=GOAL):
        return manifest.encode(s, tip, query, rules, roots)

    def compare(self, data, s, tip, roots=BOTH, rules=RULES, query=GOAL):
        return manifest.compare(data, ledger=s, tip=tip, query=query,
                                rules=rules, expected_roots=roots)

    def test_canonical_bytes_from_two_independent_producers(self):
        s, t = self.ledger()
        frame = self.encode(s, t)
        expected = independently_expected(t)
        self.assertEqual(frame, expected)
        self.assertIs(self.compare(expected, s, t), manifest.Match.SAME)
        self.assertIs(self.compare(bytearray(frame), s, t), manifest.Match.DIFFERENT)
        for i in range(len(frame)):
            different = frame[:i] + bytes([frame[i] ^ 1]) + frame[i+1:]
            self.assertIs(self.compare(different, s, t), manifest.Match.DIFFERENT)
        self.assertIs(self.compare(frame + b"\0", s, t), manifest.Match.DIFFERENT)
        self.assertIs(self.compare(frame[:-1], s, t), manifest.Match.DIFFERENT)

    def test_exact_root_workset_not_only_same_conclusion(self):
        s, t = self.ledger()
        frame = self.encode(s, t)
        for reduced in ((), (AB,), (AC,), (manifest.Root(2, (B1, C1)),)):
            other = self.encode(s, t, reduced)
            self.assertIs(self.compare(other, s, t), manifest.Match.DIFFERENT)
            # An empty workset can match an expected empty cache while Q is derivable.
            self.assertIs(self.compare(other, s, t, roots=reduced), manifest.Match.SAME)
        changed_rules = (RULES[1], RULES[0], RULES[2], RULES[3])
        changed_roots = replace(AC, rule=0), replace(AB, rule=1)
        self.assertIs(self.compare(frame, s, t, changed_roots, changed_rules), manifest.Match.DIFFERENT)
        self.assertIs(self.compare(self.encode(s, t, ()), s, t, roots=(), query=("ancestor", "a", "c")),
                      manifest.Match.DIFFERENT)

    def test_strict_aliases_and_order(self):
        s, t = self.ledger()
        for bad in (
            (replace(AB, origins=((1, 2), B1)), AC),
            (replace(AB, origins=(replace(A1, raw=0), B1)), AC),
            (replace(AB, origins=(A1, A1)), AC),
            (replace(AB, origins=(B1, A1)), AC),
            (replace(AB, origins=(A1, C1)), AC),
            (replace(AB, origins=(A1,)), AC),
            (AB, AB),
            BOTH[::-1],
            list(BOTH),
            (manifest.Root(3, (A1,)),),  # self rule cannot use a sourced fact as itself
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(manifest.InvalidManifest):
                    self.encode(s, t, bad)
        typed_aliases = (
            (replace(AB, rule=False), AC),
            (AB, replace(AC, rule=1.0)),
            (replace(AB, origins=(replace(A1, raw=True), B1)), AC),
            (replace(AB, origins=(replace(A1, admission=2.0), B1)), AC),
        )
        with patch.object(s, "read", side_effect=AssertionError("typed alias reached the Ledger")):
            for bad in typed_aliases:
                with self.assertRaises(manifest.InvalidManifest):
                    self.encode(s, t, bad)
        with self.assertRaises(manifest.InvalidManifest):
            self.encode(s, t, rules=(*RULES, RULES[0]))
        with self.assertRaises(manifest.InvalidManifest):
            self.encode(s, t, (), rules=((GOAL, (RULES[0][1][0],) * 2),))

    def test_two_live_origins_of_same_atom_are_not_a_duplicate_root(self):
        s, t = self.ledger()
        t = s.append(t, (PREFIX[0], admit(A, 7)))
        from_second = replace(AB, origins=(manifest.Origin(7, 8), B1))
        roots = (AB, from_second)
        self.assertIs(self.compare(self.encode(s, t, roots), s, t, roots), manifest.Match.SAME)
        with self.assertRaises(manifest.InvalidManifest):
            self.encode(s, t, roots[::-1])  # same rule index; sort by actual origins

    def test_withdrawal_and_same_ordinal_readmission_need_new_manifest(self):
        s, t = self.ledger()
        old = self.encode(s, t)
        reduced = s.append(t, (retract(B, 3),))
        self.assertIs(self.compare(old, s, t), manifest.Match.HISTORY_UNAVAILABLE)
        self.assertIs(self.compare(old, s, reduced, (AC,)), manifest.Match.DIFFERENT)
        self.assertIs(self.compare(self.encode(s, reduced, (AC,)), s, reduced, (AC,)),
                      manifest.Match.SAME)

        removed = s.append(reduced, (retract(A, 1),))
        self.assertIs(self.compare(old, s, removed, (AC,)), manifest.Match.INVALID_EXPECTATION)
        empty = self.encode(s, removed, ())
        self.assertIs(self.compare(empty, s, removed, ()), manifest.Match.SAME)
        fresh_tip = s.append(removed, (admit(A, 1),))
        with self.assertRaises(manifest.InvalidManifest):
            self.encode(s, fresh_tip, (AC,))
        alive = replace(AC, origins=(manifest.Origin(1, 9), C1))
        fresh = self.encode(s, fresh_tip, (alive,))
        self.assertIs(self.compare(fresh, s, fresh_tip, (alive,)), manifest.Match.SAME)
        self.assertIs(self.compare(old, s, fresh_tip, (alive,)), manifest.Match.DIFFERENT)

    def test_caller_transaction_cannot_be_used_as_current_committed_history(self):
        s, t = self.ledger()
        frame = self.encode(s, t)
        s.db.execute("BEGIN")
        try:
            self.assertIs(self.compare(frame, s, t), manifest.Match.HISTORY_UNAVAILABLE)
            self.assertTrue(s.db.in_transaction)
        finally:
            s.db.rollback()
        self.assertIs(self.compare(frame, s, t), manifest.Match.SAME)

    def test_malformed_persisted_record_leaves_history_unavailable(self):
        payloads = ("[]", "{}", "null", '{"surprise":1}', "not JSON")
        with TemporaryDirectory() as folder:
            for i, payload in enumerate(payloads):
                with self.subTest(payload=payload):
                    path = Path(folder) / f"malformed-{i}.sqlite"
                    with closing(Ledger(path)) as writer:
                        tip = writer.append(GENESIS, PREFIX)
                        frames = tuple((roots, self.encode(writer, tip, roots))
                                       for roots in (BOTH, ()))
                        old_digest = writer.db.execute("SELECT digest FROM events WHERE n=1").fetchone()
                        with writer.db:
                            writer.db.execute("UPDATE events SET payload=? WHERE n=1", (payload,))
                    with closing(Ledger(path)) as reopened:
                        self.assertEqual(reopened.db.execute(
                            "SELECT payload,digest FROM events WHERE n=1").fetchone(),
                            (payload, old_digest[0]))
                        for roots, frame in frames:
                            with self.subTest(roots=len(roots)):
                                self.assertIs(self.compare(frame, reopened, tip, roots),
                                              manifest.Match.HISTORY_UNAVAILABLE)

    def test_type_error_after_read_remains_an_implementation_error(self):
        s, t = self.ledger()
        frame = self.encode(s, t)
        with patch.object(manifest, "snapshot_bytes", side_effect=TypeError("test encoder failure")):
            with self.assertRaisesRegex(TypeError, "test encoder failure"):
                self.compare(frame, s, t)
        with patch.object(s, "read", return_value=None):
            with self.assertRaises(TypeError):
                self.compare(frame, s, t)

    def test_equal_ground_version_and_rules_do_not_pin_the_raw_history(self):
        s, t = self.ledger()
        old = self.encode(s, t)
        other, u = self.ledger((replace(PREFIX[0], source="different-report"), *PREFIX[1:]))
        new = self.encode(other, u)
        self.assertNotEqual(t, u)
        self.assertEqual(old[37:], new[37:])  # same ground identity/query/IDs, different ledger pin
        self.assertIs(self.compare(old, other, t), manifest.Match.HISTORY_UNAVAILABLE)
        self.assertIs(self.compare(old, other, u), manifest.Match.DIFFERENT)
        self.assertIs(self.compare(new, other, u), manifest.Match.SAME)


if __name__ == "__main__":
    unittest.main()
