from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from logistream.core.snapshot_txn import SnapshotStore, GENESIS, raw, admit, retract
from logistream.core.reasoning_transaction import Coordinator
from reproduction.snapshot_trusted_verdict_dev import TrustedRequest, TrustedVerdict


class TrustedVerdictTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = SnapshotStore(Path(temp.name) / "state.sqlite")
        self.addCleanup(self.store.close)
        self.ab = ("a", "b")
        other = ("c", "d")
        self.tip = self.store.append(GENESIS, [raw(self.ab, "first"), admit(self.ab, 1),
                                               raw(other), admit(other, 3)])
        self.old = self.publish("old")
        self.request = TrustedRequest(self.old, "ancestor(a,b)", self.tip, "public")
        self.gate = TrustedVerdict(self.store)

    def publish(self, name):
        self.assertEqual(self.store.stage(name, self.tip).status, "STAGED")
        result = self.store.publish(name, self.tip)
        self.assertEqual(result.status, "COMMITTED")
        return result.snapshot

    def check(self, request, expected, internal=None):
        value = self.gate.evaluate(request)
        self.assertIs(type(value), str)
        self.assertEqual(value, expected)
        if internal is not None:
            self.assertEqual(self.gate._last_internal, internal)

    def test_retained_sources_and_visibility(self):
        self.assertEqual(self.store.answer(self.old, self.request.query, self.tip).detail, "1")
        self.check(self.request, "VERIFIED")
        self.store.policy("ACL", 3, "staff")
        self.check(self.request, "VERIFIED")
        self.store.policy("ACL", 1, "staff")
        self.check(self.request, "UNKNOWN")
        self.check(replace(self.request, principal="staff"), "VERIFIED")
        self.tip = self.store.append(self.tip, [retract(self.ab, 1),
                                               raw(self.ab, "replacement"), admit(self.ab, 6)])
        new = self.publish("new")
        old_now = replace(self.request, current_tip=self.tip, principal="staff")
        self.check(old_now, "UNKNOWN")
        new_now = replace(self.request, snapshot=new, current_tip=self.tip)
        self.assertEqual(self.store.answer(new, self.request.query, self.tip).detail, "6")
        self.check(new_now, "VERIFIED")
        self.check(replace(new_now, current_tip=self.request.current_tip), "UNKNOWN")
        self.store.policy("ACL", 6, "staff")
        self.check(new_now, "UNKNOWN")
        self.check(replace(new_now, principal="staff"), "VERIFIED")
        self.check(old_now, "UNKNOWN")

    def test_invalid_typed_fields_and_no_default_identity(self):
        for field in ("snapshot", "query", "current_tip", "principal"):
            for value in (None, 3, b"public", ["staff"]):
                with self.subTest(field=field, value=value):
                    self.check(replace(self.request, **{field: value}), "UNKNOWN", "INVALID_REQUEST")
        for principal in ("", "  "):
            self.check(replace(self.request, principal=principal), "UNKNOWN", "INVALID_REQUEST")
        self.check({"principal": "staff", "status": "VERIFIED"}, "UNKNOWN", "INVALID_REQUEST")
        self.check(replace(self.request, snapshot="invalid"), "UNKNOWN", "INVALID_REQUEST")
        self.check(replace(self.request, current_tip="invalid"), "UNKNOWN", "INVALID_REQUEST")
        self.check(replace(self.request, query="malformed"), "UNKNOWN", "INVALID_QUERY")

    def test_absence_fault_and_audit_replacement(self):
        self.check(replace(self.request, query="ancestor(a,d)"), "UNKNOWN", "NOT_IN_SNAPSHOT")
        # Close the actual store; evaluate must not return an exception or a prior verdict.
        self.check(self.request, "VERIFIED", "VERIFIED")
        self.store.close()
        self.check(self.request, "UNKNOWN", "FAULT")
        self.check(replace(self.request, query="bad"), "UNKNOWN", "INVALID_QUERY")

    def test_verdict_does_not_export_native_proof_with_unrelated_fact(self):
        transaction = Coordinator(self.store.ledger, self.tip).begin(
            self.request.query, "same-synthetic-ledger")
        self.assertEqual(transaction.run(), "VERIFIED")
        published = transaction.publish()
        self.assertEqual(published.status, "PUBLISHED")
        self.assertIn(("parent", "c", "d"), [node[0] for node in published.published.answer.proof])
        self.store.policy("ACL", 3, "staff")
        self.check(self.request, "VERIFIED")
        self.store.policy("ACL", 1, "staff")
        self.check(self.request, "UNKNOWN")
        self.store.policy("ACL", 1, "public")
        self.check(self.request, "VERIFIED")
