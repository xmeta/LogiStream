"""#96: finite, positive ancestor queries, not a general equivalence proof.

The snapshot carries one witness per atom. A second raw ID from the same
source is not evidence of statistical independence. Withdrawal here targets
one ID, not its entire source. The raw log, not the positive projection,
distinguishes objections from missing observations.
"""
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from logistream.core.ledger import GENESIS, Record, solve
from logistream.core.snapshot_txn import SnapshotStore, admit, raw, retract


class SemanticReplay(unittest.TestCase):
    def test_unchanged_atoms_require_new_support_after_withdrawal(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = SnapshotStore(Path(folder.name) / "test.sqlite")
        self.addCleanup(store.close)
        ab, bc = ("a", "b"), ("b", "c")
        records = (
            raw(ab, "article"), admit(ab, 1),
            raw(ab, "article"), admit(ab, 3),
            raw(bc, "catalog"), admit(bc, 5),
            Record("parent(c,d)", "model", 2, "HYPOTHESIS"),
            Record("parent(d,a)", "observer", 2, "REFUTED"),
            raw(("d", "b"), "report", 2),
        )
        tip = store.append(GENESIS, records)

        def publish(job, expected):
            self.assertEqual(store.stage(job, tip).status, "STAGED")
            result = store.publish(job, tip)
            self.assertEqual(result.status, "COMMITTED")
            snap, events, digest = store.ledger.read(tip)
            self.assertEqual((events, digest), (records, tip))
            # Hand-written support sets, independent of both closure and solve.
            for a, b in product("abcd", repeat=2):
                query = f"ancestor({a},{b})"
                answer = store.answer(result.snapshot, query, tip)
                reference = solve(snap, tip, query)
                with self.subTest(job=job, query=query):
                    if a + b in expected:
                        self.assertTrue(reference.recheck(snap, tip, query))
                        self.assertEqual(answer.status, "VERIFIED")
                        ids = tuple(map(int, answer.detail.split(",")))
                        self.assertEqual(sorted(ids), expected[a + b])
                    else:
                        self.assertEqual(reference.status, "NONDERIVED")
                        self.assertEqual(answer.status, "NOT_IN_SNAPSHOT")
            return result.snapshot

        # This operator selects the lowest active ID for duplicate input facts.
        before = {"ab": [1], "bc": [5], "ac": [1, 5]}
        first = publish("first", before)
        repeat = publish("repeat", before)
        self.assertNotEqual(first, repeat)
        suffix = (retract(ab, 1),)
        tip = store.append(tip, suffix)
        records += suffix
        for old in (first, repeat):
            self.assertEqual(store.answer(old, "ancestor(a,c)", tip).status, "UNKNOWN")
        publish("fresh", {"ab": [3], "bc": [5], "ac": [3, 5]})
        for old in (first, repeat):
            self.assertEqual(store.rebuild(old, tip).status, "COMMITTED")
            for query in ("ancestor(a,b)", "ancestor(a,c)"):
                self.assertEqual(store.answer(old, query, tip).status, "UNKNOWN")
            unaffected = store.answer(old, "ancestor(b,c)", tip)
            self.assertEqual((unaffected.status, unaffected.detail), ("VERIFIED", "5"))


class SameSourceRawFallback(unittest.TestCase):
    def test_unknown_or_refuted_sibling_is_not_interchangeable_with_omission(self):
        # This positive projection does not answer the sibling's status. Only
        # the independently pinned raw tip binds its presence and exact status.
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        main = ("a", "b")
        prefix = (raw(main, "same-report"), admit(main, 1))

        def publish(label, records):
            store = SnapshotStore(Path(folder.name) / (label + ".sqlite"))
            self.addCleanup(store.close)
            tip = store.append(GENESIS, records)
            self.assertEqual(store.stage("project", tip).status, "STAGED")
            published = store.publish("project", tip)
            self.assertEqual(published.status, "COMMITTED")
            primary = store.answer(published.snapshot, "ancestor(a,b)", tip)
            self.assertEqual((primary.status, primary.detail), ("VERIFIED", "1"))
            self.assertEqual(
                store.answer(published.snapshot, "ancestor(a,c)", tip).status,
                "NOT_IN_SNAPSHOT",
            )
            _, events, _ = store.ledger.read(tip)
            self.assertEqual(events, records)
            return store, tip

        for status in ("UNKNOWN", "REFUTED"):
            with self.subTest(status=status):
                sibling = Record("parent(a,c)", "same-report", 2, status)
                _, full_tip = publish(status + "-full", prefix + (sibling,))
                omitted, omitted_tip = publish(status + "-omitted", prefix)
                self.assertNotEqual(omitted_tip, full_tip)
                with self.assertRaisesRegex(ValueError, "unexpected tip"):
                    omitted.ledger.read(full_tip)
