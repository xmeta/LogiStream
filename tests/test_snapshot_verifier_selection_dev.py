"""Finite diagnostic; the test hook is not a product authorization interface."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from logistream.core.snapshot_txn import GENESIS, SnapshotStore, admit, raw


class SelectionChanged(Exception):
    pass


def selection(store):
    return store.db.execute(
        "SELECT seq, version FROM verifier ORDER BY seq DESC LIMIT 1"
    ).fetchone()


class StagingWitness:
    """One in-process test owner; no import or reconstruction of witnesses."""

    def __init__(self, store):
        self.store = store
        self.live = None
        self.invocations = 0

    def stage(self, job, tip):
        self.live = None
        before = selection(self.store)
        staged = self.store.stage(job, tip)
        if staged.status == "STAGED" and not staged.detail and selection(self.store) == before:
            self.live = (job, tip, staged.snapshot, before)
        return staged

    def publish(self, store, job, tip):
        if store is not self.store or self.live is None or (job, tip) != self.live[:2]:
            return "ABSTAIN", None
        _, _, snapshot, selected = self.live

        def check():
            self.invocations += 1
            if not store.db.in_transaction or selection(store) != selected:
                raise SelectionChanged
            row = store.db.execute("SELECT snapshot FROM staged WHERE job=?", (job,)).fetchone()
            if row != (snapshot,):
                raise SelectionChanged

        if store.hooks:
            return "ABSTAIN", None
        store.hooks["after_checks"] = check
        try:
            return "NATIVE", store.publish(job, tip)
        except SelectionChanged:
            return "STALE_SELECTION", None
        finally:
            del store.hooks["after_checks"]


class VerifierSelectionDiagnostic(TestCase):
    def test_same_transaction_comparison_distinguishes_aba_and_reselection(self):
        for choices in ((), ("replay-v2",), ("replay-v2", "replay-v1"), ("replay-v1",)):
            for strict in (False, True):
                with self.subTest(choices=choices, strict=strict), TemporaryDirectory() as d:
                    path = Path(d) / "store.sqlite"
                    store, writer = SnapshotStore(path), SnapshotStore(path)
                    self.addCleanup(store.close)
                    self.addCleanup(writer.close)
                    tip = store.append(GENESIS, (raw(("a", "b")), admit(("a", "b"), 1, t=2)))
                    old = store.stage("published", tip).snapshot
                    self.assertEqual(store.publish("published", tip).status, "COMMITTED")
                    witness = StagingWitness(store)
                    staged = witness.stage("pending", tip)
                    before = store.current()
                    prepared = writer.db.execute("SELECT manifest, snapshot FROM staged WHERE job=?", ("pending",)).fetchone()
                    self.assertEqual(selection(store), witness.live[-1])
                    for version in choices:
                        writer.set_verifier(version)
                    check, result = (witness.publish(store, "pending", tip) if strict else
                                     ("NATIVE", store.publish("pending", tip)))
                    mismatch_name = choices == ("replay-v2",)
                    rejected = strict and bool(choices) and not mismatch_name
                    self.assertEqual(check, "STALE_SELECTION" if rejected else "NATIVE")
                    if rejected or mismatch_name:
                        if rejected:
                            self.assertIsNone(result)
                        else:
                            self.assertEqual((result.status, result.detail),
                                             ("REJECTED", "verifier changed; revalidate"))
                        self.assertEqual(writer.current(), before)
                        missing = writer.answer(staged.snapshot, "ancestor(a,b)", tip)
                        self.assertEqual((missing.status, missing.detail), ("UNKNOWN", "unpublished version"))
                        self.assertIsNotNone(prepared)
                        self.assertEqual(writer.db.execute("SELECT manifest, snapshot FROM staged WHERE job=?",
                                                           ("pending",)).fetchone(), prepared)
                    else:
                        self.assertEqual(result.status, "COMMITTED")
                        self.assertEqual(writer.current(), (staged.snapshot, before[1] + 1))
                    self.assertFalse(store.db.in_transaction)
                    hits = int(strict and not mismatch_name)
                    self.assertEqual(witness.invocations, hits)
                    history_before = (writer.current(), selection(writer))
                    calls = []
                    store.hooks["after_checks"] = lambda: calls.append(True)
                    try:
                        receipt = store.publish("published", tip)
                        self.assertEqual((receipt.status, receipt.detail, receipt.snapshot),
                                         ("COMMITTED", "already published", old))
                        self.assertEqual(calls, [])
                        self.assertEqual((writer.current(), selection(writer)), history_before)
                    finally:
                        del store.hooks["after_checks"]
                    current = writer.current()
                    self.assertEqual(writer.answer(old, "ancestor(a,b)", tip).status, "VERIFIED")
                    self.assertEqual(writer.current(), current)
                    fresh = witness.stage("new-job", tip)
                    self.assertNotEqual(fresh.snapshot, staged.snapshot)
                    self.assertEqual(witness.publish(store, "new-job", tip)[1].status, "COMMITTED")
                    writer.close()
                    store.close()

    def test_no_witness_on_foreign_or_resumed_owner(self):
        with TemporaryDirectory() as d:
            original = SnapshotStore(Path(d) / "store.sqlite")
            foreign = SnapshotStore(Path(d) / "foreign.sqlite")
            self.addCleanup(original.close)
            self.addCleanup(foreign.close)
            rows = (raw(("a", "b")), admit(("a", "b"), 1, t=2))
            tip = original.append(GENESIS, rows)
            self.assertEqual(foreign.append(GENESIS, rows), tip)
            w = StagingWitness(original)
            self.assertEqual(w.stage("pending", tip).status, "STAGED")
            self.assertEqual(w.publish(foreign, "pending", tip), ("ABSTAIN", None))
            self.assertEqual(w.publish(original, "other", tip), ("ABSTAIN", None))
            self.assertEqual(w.publish(original, "pending", GENESIS), ("ABSTAIN", None))
            original.close()
            reopened = SnapshotStore(Path(d) / "store.sqlite")
            self.addCleanup(reopened.close)
            self.assertEqual(w.publish(reopened, "pending", tip), ("ABSTAIN", None))
            w2 = StagingWitness(reopened)
            self.assertEqual(w2.stage("pending", tip).detail, "resumed")
            self.assertEqual(w2.publish(reopened, "pending", tip), ("ABSTAIN", None))
            self.assertEqual(reopened.current(), ("", 0))
            self.assertEqual(foreign.current(), ("", 0))
