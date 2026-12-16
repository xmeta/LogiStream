import unittest
from pathlib import Path
from sqlite3 import ProgrammingError
from tempfile import TemporaryDirectory
from unittest.mock import patch

from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import SnapshotStore, raw, admit
from reproduction import aoe_ground_projection_dev as ground
from reproduction.snapshot_candidate_fallback_dev import LocalFallback


class CandidateFallbackTests(unittest.TestCase):
    def test_fixed_cases(self):
        for case in ("gap", "acl", "acl-aba", "publication-aba", "permission-aba",
                     "unknown", "strict-denied", "insufficient", "hme-success", "cancel"):
            with self.subTest(case=case), TemporaryDirectory() as tmp:
                store = SnapshotStore(Path(tmp) / "synthetic.sqlite")
                self.addCleanup(store.close)
                edge = ("a", "b")
                rows = [raw(edge, t=7), admit(edge, 1, t=9)]
                if case == "unknown":
                    rows.append(raw(("c", "d"), t=10))
                tip = store.append(GENESIS, rows)
                self.assertEqual(store.stage("snapshot-a", tip).status, "STAGED")
                self.assertEqual(store.publish("snapshot-a", tip).status, "COMMITTED")
                publication = store.current()
                ceiling = 5 if case == "insufficient" else 8
                flow = LocalFallback(store, tip, ceiling, hme=True, strict=case != "strict-denied")
                self.assertEqual(flow.deliver(1, rows[0]),
                                 "rejected" if case == "unknown" else "applied")
                if case == "hme-success":
                    self.assertEqual(flow.deliver(2, rows[1]), "applied")
                key, genuine = flow.begin("one-logical-request")
                self.assertEqual(genuine.status, "PUBLISHED")
                self.assertEqual(flow.balance(), (0, 4, ceiling - 4))
                if case in ("acl", "acl-aba"):
                    store.policy("ACL", 1, "other")
                    if case == "acl-aba":
                        store.policy("ACL", 1, "public")
                if case == "publication-aba":
                    self.assertEqual(store.rollback(publication[0], "").status, "COMMITTED")
                    self.assertEqual(store.rollback("", publication[0]).status, "COMMITTED")
                    self.assertEqual(store.current()[0], publication[0])
                    self.assertNotEqual(store.current()[1], publication[1])
                if case == "permission-aba":
                    flow.authorize(hme=True, strict=False)
                    flow.authorize(hme=True, strict=True)
                with patch.object(ground, "project", wraps=ground.project) as project:
                    result = flow.receive(key, genuine, cancel=case == "cancel")
                    accepted = case in ("gap", "hme-success")
                    self.assertEqual(result, "PROJECTED" if accepted else "RETIRED")
                    self.assertEqual(project.call_count, int(accepted))
                    self.assertEqual(flow.strict_attempts, int(case == "gap"))
                    self.assertEqual(flow.native_calls, 1 + int(case == "gap"))
                    self.assertEqual(flow.hme_reads, int(case not in (
                        "acl", "acl-aba", "publication-aba", "permission-aba", "cancel")))
                    spent = 4 if case == "gap" else 2
                    self.assertEqual(flow.balance(), (spent, 0, ceiling - spent))
                    self.assertEqual(flow.receive(key, genuine), "REJECTED")
                    with self.assertRaises(ValueError):
                        flow.begin("one-logical-request")
                    self.assertEqual(project.call_count, int(accepted))
                    self.assertEqual(flow.balance(), (spent, 0, ceiling - spent))
                store.close()

    def test_injected_unknown_cost_holds_without_retry(self):
        with TemporaryDirectory() as tmp:
            store = SnapshotStore(Path(tmp) / "synthetic.sqlite")
            try:
                edge = ("a", "b")
                rows = [raw(edge, t=7), admit(edge, 1, t=9)]
                tip = store.append(GENESIS, rows)
                self.assertEqual(store.stage("a", tip).status, "STAGED")
                self.assertEqual(store.publish("a", tip).status, "COMMITTED")
                flow = LocalFallback(store, tip, 8, hme=True, strict=True)
                self.assertEqual(flow.deliver(1, rows[0]), "applied")
                real_call = flow._owner.call

                def interrupt_after_native_run(key):
                    # The first current() in native publish is interrupted.
                    with patch.object(flow._owner._co, "current",
                                      side_effect=ProgrammingError("synthetic interruption")):
                        return real_call(key)

                with patch.object(flow._owner, "call", side_effect=interrupt_after_native_run):
                    with self.assertRaisesRegex(ProgrammingError, "synthetic"):
                        flow.begin("held")
                self.assertEqual(flow.balance(), (0, 4, 4))
                self.assertEqual(flow.receive(object(), None), "REJECTED")
                with self.assertRaises(ValueError):
                    flow.begin("held")
                self.assertEqual(flow.strict_attempts, 0)
                self.assertEqual(flow.hme_reads, 0)
                self.assertEqual(flow.balance(), (0, 4, 4))
            finally:
                store.close()

    def test_explicit_authority_and_strict_receipt(self):
        with TemporaryDirectory() as tmp:
            store = SnapshotStore(Path(tmp) / "synthetic.sqlite")
            try:
                edge = ("a", "b")
                rows = [raw(edge, t=7), admit(edge, 1, t=9)]
                tip = store.append(GENESIS, rows)
                self.assertEqual(store.stage("a", tip).status, "STAGED")
                self.assertEqual(store.publish("a", tip).status, "COMMITTED")
                for kwargs in ({}, {"hme": True}, {"strict": True},
                               {"hme": 1, "strict": True}, {"hme": True, "strict": 1}):
                    with self.assertRaises((TypeError, ValueError)):
                        LocalFallback(store, tip, 8, **kwargs)
                flow = LocalFallback(store, tip, 8, hme=True, strict=True)
                self.assertEqual(flow.deliver(1, rows[0]), "applied")
                old_key, old = flow.begin("current")
                owner = flow._owner
                native_receive = owner.receive
                records = []

                def actual_receipt(key, reply):
                    records.append((key, reply, flow.balance()))
                    if key is not old_key:
                        self.assertIsNot(reply, old)
                        self.assertEqual(reply.request_id, old.request_id)
                        self.assertEqual(native_receive(key, old), "REJECTED")
                        self.assertEqual(native_receive(old_key, reply), "REJECTED")
                        self.assertEqual(flow.balance(), (2, 4, 2))
                    return native_receive(key, reply)

                with patch.object(owner, "receive", side_effect=actual_receipt), patch.object(
                    ground, "project", wraps=ground.project
                ) as project:
                    self.assertEqual(flow.receive(old_key, old), "PROJECTED")
                    self.assertEqual([balance for _, _, balance in records], [(0, 4, 4), (2, 4, 2)])
                    self.assertEqual(len(records), 2)
                    key, genuine, _ = records[1]
                    self.assertIsNot(key, old_key)
                    self.assertIsNot(genuine, old)
                    self.assertEqual(native_receive(key, genuine), "REJECTED")
                    self.assertEqual(flow.receive(old_key, old), "REJECTED")
                    self.assertEqual(flow.balance(), (4, 0, 4))
                    project.assert_called_once()
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
