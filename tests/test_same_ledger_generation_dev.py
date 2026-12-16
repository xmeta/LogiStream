"""Developer-only #358 cross-contract control; not an API or proof receipt.

One trusted serial owner binds #56 and #99 to one actual Ledger at one current
tip, using a fixed public principal. The snapshot's original raw prefix is
checked independently. The fixture freshly publishes and checks the entire
#56 proof, then compares only leaves reachable from its query root against
the actual #99 VERIFIED origins. All origin/generation bytes stay inside the
fixture; local tokens and a verdict are not authenticity credentials. A new
local token rechecks access to the retained #99 snapshot and a new #56 proof.
The current ADMIT occurrence is not the snapshot's historical publication
receipt. No #99 snapshot is republished by a read or a token issuance.
Ambiguous origin/path or cross-host requests are deferred. An old comparison
token is never permission to reuse an old #56 proof. Separate serial reads
do not establish an atomic cross-API cut under concurrent writers.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from dataclasses import replace
from unittest.mock import patch
from logistream.core.ledger import Answer, GENESIS, encode, parse
from logistream.core.reasoning_transaction import Coordinator
from logistream.core.snapshot_txn import SnapshotStore, raw, admit, retract

EDGE = ("a", "b")
OTHER = ("c", "d")
Q = "ancestor(a,b)"
PRINCIPAL = "public"

def _require(condition, message):
    if not condition:
        raise ValueError(message)


def stage(store, job, tip):
    staged = store.stage(job, tip)
    _require(staged.status == "STAGED", "fixture staging did not complete")
    published = store.publish(job, tip)
    _require(published.status == "COMMITTED" and bool(published.snapshot),
             "fixture publication did not complete")
    return published.snapshot

class _Host:
    # Only this fixture owns the Store, Coordinator, retained version and tokens.
    # No untrusted caller controls a tip, a support ID or a receipt body.
    def __init__(self, store, tip):
        self.store = store
        self.co = Coordinator(store.ledger, tip)
        self.version = stage(store, "save", tip)
        self.issued = {}
        self.serial = 0
        _, self.prefix, self.raw_tip = store.ledger.read(tip)

    def _fresh(self):
        s, co = self.store, self.co
        tip = co.tip
        _require(s.current()[0] == self.version and co.current()[1] == tip,
                 "fixture current cut differs")
        snap, records, got = s.ledger.read(tip)
        _require(got == tip, "fixture Ledger cut differs")
        _, prefix, found = s.ledger.read(tip, version=len(self.prefix))
        _require(prefix == self.prefix and found == self.raw_tip,
                 "fixture retained raw prefix differs")
        second = s.answer(self.version, Q, tip, principal=PRINCIPAL)
        self.serial += 1
        tx = co.begin(Q, "fixed-" + str(self.serial))
        tx.run()
        first = tx.publish("discard")
        if first.status != "PUBLISHED" or second.status != "VERIFIED":
            return first.status, second.status, None, None
        answer = first.published.answer
        if first.published.tip != tip or not answer.recheck(snap, tip, Q):
            return "UNKNOWN", second.status, None, None
        _require(co.tip == tip and s.ledger.read(tip)[1] == records,
                 "fixture Ledger advanced during the diagnostic")
        active = {}
        for n, row in enumerate(records, 1):
            if row.status == "ADMIT":
                active[row.ref] = n
            elif row.status in ("RETRACT", "EXPIRE"):
                del active[row.ref]
        goal = parse(Q, "ancestor")
        roots = [i for i, node in enumerate(answer.proof) if node[0] == goal]
        if roots != [len(answer.proof) - 1]:
            return first.status, second.status, None, None
        todo, seen, leaves = roots.copy(), set(), set()
        while todo:
            i = todo.pop()
            if i in seen:
                continue
            seen.add(i)
            node, rule, premises = answer.proof[i]
            if rule == -1:
                leaves.add(node)
            else:
                todo.extend(premises)
        supports = []
        for leaf in sorted(leaves):
            matches = [(rid, generation) for rid, generation in active.items()
                       if parse(records[rid - 1].raw, "parent") == leaf]
            if len(matches) != 1:
                return first.status, second.status, None, answer
            supports.extend(matches)
        # Compare the complete detail only on VERIFIED in the fixed #99 profile.
        # The ordinal string never leaves the diagnostic. The active index gives
        # the present ADMIT occurrence, not the historical snapshot publication.
        if second.detail != ",".join(str(rid) for rid, _ in sorted(supports)):
            return first.status, second.status, None, answer
        return first.status, second.status, tuple(sorted(supports)), answer

    def issue(self):
        first, second, sources, _ = self._fresh()
        if sources is None:
            return None
        _require((first, second) == ("PUBLISHED", "VERIFIED"), "fixture verdicts disagree")
        token = object()
        self.issued[token] = sources
        return token

    def accept(self, token):
        if type(token) is not object or token not in self.issued:
            return "UNKNOWN"
        _, _, sources, _ = self._fresh()
        return "VERIFIED" if sources is not None and self.issued[token] == sources else "UNKNOWN"

class SameLedgerGenerationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def host(self, file, source="sensor"):
        store = SnapshotStore(self.folder / file)
        self.addCleanup(store.close)
        tip = store.append(GENESIS, [raw(EDGE, source=source), admit(EDGE, 1)])
        return _Host(store, tip)

    def test_recheck_old_workspace_and_readmitted_raw(self):
        host = self.host("primary.sqlite")
        old = host.issue()
        self.assertIsNotNone(old)
        self.assertEqual(host.accept(old), "VERIFIED")
        _, _, first_support, first_proof = host._fresh()
        self.assertEqual(first_support, ((1, 2),))

        workspace = host.co.begin(Q, "old-inflight")
        self.assertEqual(workspace.run(), "VERIFIED")
        unrelated_tip = host.co.admit([raw(OTHER), admit(OTHER, 3)])
        self.assertEqual(workspace.publish("discard").status, "STALE")
        _, _, same_support, current_proof = host._fresh()
        self.assertEqual(same_support, ((1, 2),))
        self.assertTrue(any(node[0] == parse("parent(c,d)", "parent")
                            for node in current_proof.proof))
        self.assertEqual(host.accept(old), "VERIFIED")
        self.assertFalse(first_proof.recheck(host.store.ledger.read(unrelated_tip)[0],
                                             unrelated_tip, Q))

        host.co.admit([retract(EDGE, 1)])
        self.assertEqual(host._fresh()[:3], ("NONDERIVED", "UNKNOWN", None))
        self.assertEqual(host.accept(old), "UNKNOWN")
        readmitted_tip = host.co.admit([admit(EDGE, 1)])
        self.assertEqual(host._fresh()[:3], ("PUBLISHED", "VERIFIED", ((1, 6),)))
        self.assertFalse(first_proof.recheck(host.store.ledger.read(readmitted_tip)[0],
                                             readmitted_tip, Q))
        self.assertEqual(host.accept(old), "UNKNOWN")
        new = host.issue()
        self.assertIsNotNone(new)
        self.assertEqual(host.accept(new), "VERIFIED")

        host.co.admit([raw(EDGE), admit(EDGE, 7)])
        self.assertEqual(host._fresh()[:3], ("PUBLISHED", "VERIFIED", None))
        self.assertEqual(host.accept(new), "UNKNOWN")
        self.assertIsNone(host.issue())

    def test_distinct_ledger_owner_rejects_exchange(self):
        one = self.host("left.sqlite")
        two = self.host("right.sqlite")
        self.assertIsNot(one.store.ledger, two.store.ledger)
        self.assertNotEqual(one.store.path, two.store.path)
        self.assertEqual(one.co.tip, two.co.tip)
        self.assertEqual(one.version, two.version)

        def canonical_raw(host):
            _, rows, tip = host.store.ledger.read(host.co.tip)
            digest = GENESIS
            payloads = []
            for row in rows:
                payload, digest = encode(digest, row)
                payloads.append(payload.encode("utf-8"))
            self.assertEqual(digest, tip)
            return payloads

        self.assertEqual(canonical_raw(one), canonical_raw(two))
        self.assertEqual(one._fresh()[:3], ("PUBLISHED", "VERIFIED", ((1, 2),)))
        self.assertEqual(two._fresh()[:3], ("PUBLISHED", "VERIFIED", ((1, 2),)))
        t1, t2 = one.issue(), two.issue()
        self.assertIsNotNone(t1)
        self.assertIsNotNone(t2)
        self.assertEqual(one.accept(t1), "VERIFIED")
        self.assertEqual(two.accept(t2), "VERIFIED")
        self.assertEqual(one.accept(t2), "UNKNOWN")
        self.assertEqual(two.accept(t1), "UNKNOWN")
        self.assertEqual(one.accept(object()), "UNKNOWN")

    def test_owned_token_defers_failed_fresh_proof_recheck(self):
        host = self.host("recheck.sqlite")
        token = host.issue()
        self.assertIsNotNone(token)
        self.assertEqual(host.accept(token), "VERIFIED")
        original, outcomes = Answer.recheck, []

        def corrupt_diagnostic_input(answer, snapshot, tip, text):
            # Keep #56 publish's actual first check. Substitute the bound tip
            # only at the diagnostic's separate check; the real checker fails.
            checked = answer if not outcomes else replace(answer, tip=GENESIS)
            result = original(checked, snapshot, tip, text)
            outcomes.append(result)
            return result

        with patch.object(Answer, "recheck", autospec=True, side_effect=corrupt_diagnostic_input):
            self.assertEqual(host.accept(token), "UNKNOWN")
        self.assertEqual(outcomes, [True, False])
        self.assertEqual(host.accept(token), "VERIFIED")
