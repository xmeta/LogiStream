"""One #99 synthetic store, three decisions that must not substitute for each other."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import SnapshotStore, admit, raw
from reproduction import aoe_ground_projection_dev as ground
from reproduction.snapshot_visibility_handoff_dev import VisibleSnapshotHandoff

Q = "ancestor(a,b)"
A, B = ("a", "b"), ("g", "h")


class SnapshotPolicyABATests(TestCase):
    def test_publication_reader_and_old_receipt_after_same_cut_aba(self):
        held = (("RETENTION", 1, "held"), ("RETENTION", 1, "default"))
        hide = ("ACL", 1, "other")
        cases = (("no change", (), "VERIFIED", "COMMITTED"),
                 ("retention history", held, "VERIFIED", "REBASE_REQUIRED"),
                 ("ACL restored", (hide, ("ACL", 1, "public")), "VERIFIED", "REBASE_REQUIRED"),
                 ("ACL still hidden", (hide,), "UNKNOWN", "REBASE_REQUIRED"),
                 ("unrelated nonactive RID", (("ACL", 5, "other"),), "VERIFIED", "COMMITTED"),
                 ("unrelated active RID", (("ACL", 3, "other"),), "VERIFIED", "REBASE_REQUIRED"))
        for name, policies, reading, publication in cases:
            with self.subTest(name=name), TemporaryDirectory() as d:
                path = Path(d) / "synthetic.sqlite"
                with patch.object(ground, "project", wraps=ground.project) as project:
                    s = SnapshotStore(path)
                    try:
                        tip = s.append(GENESIS, (raw(A, t=7), admit(A, 1, t=9),
                                                 raw(B, t=10), admit(B, 3, t=11),
                                                 raw(("e", "f"), t=12)))
                        s.policy("RETENTION", 1, "default")
                        s.policy("ACL", 1, "public")
                        self.assertEqual(s.stage("a", tip).status, "STAGED")
                        a = s.publish("a", tip).snapshot
                        owner = VisibleSnapshotHandoff(s, tip, 10)
                        key = owner.offer("old", 4)
                        reply = owner.call(key)
                        self.assertEqual(reply.status, "PUBLISHED")
                        self.assertEqual(owner.balance(), (0, 4, 6))
                        self.assertEqual(s.stage("pending", tip).status, "STAGED")
                        self.assertEqual(s.stage("b", tip).status, "STAGED")
                        b = s.publish("b", tip).snapshot
                        self.assertNotEqual(a, b)
                        self.assertEqual(s.rollback(b, a).status, "COMMITTED")
                        self.assertEqual(s.current(), (a, 3))
                        for policy in policies:
                            s.policy(*policy)
                        self.assertEqual(s.answer(a, Q, tip, principal="public").status, reading)
                        self.assertEqual(owner.receive(key, reply), "RETIRED")
                        self.assertEqual(owner.balance(), (2, 0, 8))
                        self.assertEqual(owner.receive(key, reply), "REJECTED")
                        self.assertEqual(owner.balance(), (2, 0, 8))
                        project.assert_not_called()
                    finally:
                        s.close()

                    # The staged job is durable; the in-process reply is not.
                    s = SnapshotStore(path)
                    try:
                        self.assertEqual(s.current(), (a, 3))
                        self.assertEqual(s.ledger.read(tip)[0].version, 5)
                        self.assertEqual(s.answer(a, Q, tip, principal="public").status, reading)
                        done = s.publish("pending", tip)
                        self.assertEqual(done.status, publication)
                        if publication == "COMMITTED":
                            self.assertEqual(s.current(), (done.snapshot, 4))
                            self.assertEqual(s.rollback(done.snapshot, a).status, "COMMITTED")
                            self.assertEqual(s.current(), (a, 5))
                            retry = s.publish("pending", tip)
                            self.assertEqual((retry.status, retry.detail, retry.snapshot),
                                             ("COMMITTED", "already published", done.snapshot))
                        else:
                            self.assertEqual(done.detail, "policy change after watermark")
                            self.assertEqual(s.current(), (a, 3))
                            self.assertEqual(s.publish("pending", tip), done)
                        self.assertEqual(s.current()[0], a)
                        self.assertEqual(s.current()[1], 5 if publication == "COMMITTED" else 3)
                        self.assertEqual(s.answer(a, Q, tip, principal="public").status, reading)
                        project.assert_not_called()
                    finally:
                        s.close()
