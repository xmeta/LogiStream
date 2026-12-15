"""#102 boundary only: republishing a derivation is not experience replay."""
from contextlib import closing
from fractions import Fraction as F
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from logistream.core.ledger import GENESIS, solve
from logistream.core.snapshot_txn import Outcome, SnapshotStore, admit, raw
from reproduction.proof_evidence import Estimate, Identity, project


class RepublicationSupport(unittest.TestCase):
    def test_new_publication_epoch_is_not_a_new_supporting_observation(self):
        # Existing public parent/ancestor fixture. No training or new evidence.
        query = "ancestor(a,c)"
        origin = (raw(("a", "c"), t=7), admit(("a", "c"), 1, t=9))
        identity = Identity(("parent", "a", "c"), 7, "M")
        interval = (F(2, 5), F(3, 5))
        with TemporaryDirectory() as folder, closing(SnapshotStore(Path(folder) / "memory.sqlite")) as store:
            tip = store.append(GENESIS, origin)
            raw_snapshot, records, _ = store.ledger.read(tip)
            self.assertEqual(records, origin)
            certificate = solve(raw_snapshot, tip, query)
            self.assertTrue(certificate.recheck(raw_snapshot, tip, query))
            versions, projections, manifests = [], [], []
            for epoch in (1, 2):
                name = f"replay{epoch}"
                staged = store.stage(name, tip)
                published = store.publish(name, tip)
                self.assertEqual(published, Outcome("COMMITTED", "", staged.snapshot))
                self.assertEqual(store.current(), (published.snapshot, epoch))
                versions.append(published.snapshot)
                manifests.append(json.loads(store.db.execute(
                    "SELECT manifest FROM snapshots WHERE id=?", (published.snapshot,)).fetchone()[0]))
                self.assertEqual(store.ledger.read(tip), (raw_snapshot, origin, tip))

                # Consume the actual returned support IDs, not a fixture-owned
                # substitute. The independent raw-proof projection rejects
                # publication epochs, repeated IDs or non-original records.
                answer = store.answer(published.snapshot, query, tip)
                self.assertEqual((answer.status, answer.snapshot), ("VERIFIED", published.snapshot))
                ids = tuple(map(int, answer.detail.split(",")))
                estimates = tuple(Estimate(tip, ref, identity, interval) for ref in ids)
                result = project(store.ledger, tip, query, (certificate,), estimates, 7, "M")
                self.assertEqual(result["status"], "OK", result)
                self.assertEqual(tuple(o.estimate.event for o in result["support"]["origins"]), (1,))
                self.assertEqual(result["support"]["paths"], ((1,),))
                self.assertEqual(result["support"]["outer"], interval)
                self.assertEqual(result["support"]["exact"], interval)
                projections.append(result)

            self.assertNotEqual(*versions)
            self.assertEqual(manifests[1]["base"], versions[0])
            self.assertEqual(
                {(doc["raw_tip"], doc["watermark"], tuple(doc["raw_ids"])) for doc in manifests},
                {(tip, 2, (1,))},
            )
            self.assertEqual(manifests[0]["body"], manifests[1]["body"])
            self.assertEqual(projections[0], projections[1])
