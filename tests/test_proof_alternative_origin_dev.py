"""#206: check the same two paths against actual versioned ledger roots.

No archive format, size claim, trust promotion or general revision API.
"""
from dataclasses import dataclass, replace
import unittest

from logistream.core.ledger import Answer, GENESIS, Ledger, parse
from logistream.core.semantic_core import Snapshot, derive
from logistream.core.snapshot_txn import admit, raw, retract


A, B, C = (("a", "b"), ("b", "c"), ("c", "d"))
Q = "ancestor(a,d)"
GOAL = parse(Q, "ancestor")
RULES = tuple((GOAL, body) for body in (
    tuple(("parent", *edge) for edge in (A, B)),
    tuple(("parent", *edge) for edge in (A, C)),
    tuple(("parent", *edge) for edge in (B, C)),
    (GOAL,),
))
PREFIX = tuple(event for i, edge in enumerate((A, B, C))
               for event in (raw(edge, "same-report"), admit(edge, 2*i + 1)))


@dataclass(frozen=True)
class Root:
    answer: Answer
    version: int
    origins: tuple   # (original raw ordinal, admission event ordinal), per proof leaf


def pinned(store, tip, version=None):
    # Real #35 SQLite ledger checks the caller-selected chain against
    # its pinned digest; this fixture applies its own fixed Horn rules.
    src, records, digest = store.read(tip, version)
    return Snapshot(src.version, src.facts, RULES), records, digest


def supports(records, root):
    # A raw ordinal stays stable on readmission, but its activation does not.
    last = {r.ref: (i, r.status) for i, r in enumerate(records, 1) if r.ref}
    leaves = tuple(a for a, r, _ in root.answer.proof if r == -1)
    return len(root.origins) == len(leaves) and all(
        last.get(raw_id) == (generation, "ADMIT")
        and parse(records[raw_id - 1].raw, "parent") == leaf
        for (raw_id, generation), leaf in zip(root.origins, leaves, strict=True)
    )


def recheck(store, tip, saved):
    """Reuse exactly the saved path, or no result. Never infer NONDERIVED."""
    try:
        old, prior, digest = pinned(store, tip, saved.version)
        current, events, _ = pinned(store, tip)
    except ValueError:
        return None
    if not saved.answer.recheck(old, digest, Q) or not supports(prior, saved):
        return None
    proposal = replace(saved.answer, tip=tip, identity=current.identity)
    if proposal.recheck(current, tip, Q) and supports(events, saved):
        return Root(proposal, current.version, saved.origins)
    return None


def proposed(store, tip, rule, origins):
    snap, _, _ = pinned(store, tip)
    goal, body = RULES[rule]
    nodes = (*((a, -1, ()) for a in body), (goal, rule, tuple(range(len(body)))))
    return Root(Answer("VERIFIED", tip, snap.identity, goal, nodes, 0, 0, 0),
                snap.version, origins)


class ProofAlternativeOrigins(unittest.TestCase):
    def ledger(self, prefix=PREFIX):
        store = Ledger(":memory:")
        self.addCleanup(store.close)
        return store, store.append(GENESIS, prefix)

    def saved(self, store, tip):
        roots = (proposed(store, tip, 0, ((1, 2), (3, 4))),
                 proposed(store, tip, 1, ((1, 2), (5, 6))))
        self.assertEqual(tuple(recheck(store, tip, r) for r in roots), roots)
        return roots

    def test_withdraw_b_rechecks_only_the_original_ac_path(self):
        store, tip = self.ledger()
        ab, ac = self.saved(store, tip)
        current = store.append(tip, (retract(B, 3),))
        snap, events, _ = pinned(store, current)
        self.assertNotIn(("parent", *B), snap.facts)
        self.assertFalse(ac.answer.recheck(snap, current, Q))
        self.assertIsNone(recheck(store, current, ab))
        surviving = recheck(store, current, ac)
        self.assertEqual((surviving.version, surviving.answer.tip), (len(events), current))
        self.assertEqual((surviving.origins, surviving.answer.proof), (ac.origins, ac.answer.proof))
        self.assertTrue(surviving.answer.recheck(snap, current, Q))
        self.assertEqual(events, PREFIX + (retract(B, 3),))

    def test_withdraw_a_cache_miss_keeps_unstored_bc_without_self_support(self):
        store, tip = self.ledger()
        roots = self.saved(store, tip)
        current = store.append(tip, (retract(A, 1),))
        self.assertEqual(tuple(recheck(store, current, r) for r in roots), (None, None))
        bc = proposed(store, current, 2, ((3, 4), (5, 6)))
        self.assertEqual(recheck(store, current, bc), bc)
        snap, _, _ = pinned(store, current)
        nodes, seen = derive(snap)
        self.assertEqual(nodes[seen[GOAL]][1], 2)  # full search finds the previously unstored BC

        current = store.append(current, (retract(C, 5),))
        self.assertIsNone(recheck(store, current, bc))
        snap, _, _ = pinned(store, current)
        self.assertNotIn(GOAL, derive(snap)[1])  # the self rule is not a seed

    def test_a2_same_atom_and_raw_bytes_do_not_revive_either_old_origin(self):
        store, tip = self.ledger()
        roots = self.saved(store, tip)
        # A2 has identical raw record bytes, a new ordinal, and a new admission.
        current = store.append(tip, (retract(A, 1), PREFIX[0], admit(A, 8)))
        snap, events, _ = pinned(store, current)
        self.assertEqual(events[0], events[7])
        self.assertEqual(events[:len(PREFIX)], PREFIX)
        for rule, root in enumerate(roots):
            with self.subTest(rule=rule):
                self.assertFalse(root.answer.recheck(snap, current, Q))
                atoms_only = replace(root.answer, tip=current, identity=snap.identity)
                self.assertTrue(atoms_only.recheck(snap, current, Q))
                self.assertIsNone(recheck(store, current, root))
                new = proposed(store, current, rule, ((8, 9), root.origins[1]))
                self.assertEqual(new.answer.proof, root.answer.proof)
                self.assertEqual(recheck(store, current, new), new)

    def test_same_raw_ordinal_readmitted_is_a_new_activation(self):
        store, tip = self.ledger()
        ab, ac = self.saved(store, tip)
        current = store.append(tip, (retract(A, 1), admit(A, 1)))
        snap, _, _ = pinned(store, current)
        self.assertTrue(replace(ab.answer, tip=current, identity=snap.identity).recheck(snap, current, Q))
        self.assertEqual(tuple(recheck(store, current, r) for r in (ab, ac)), (None, None))
        fresh = proposed(store, current, 0, ((1, 8), (3, 4)))
        self.assertEqual(recheck(store, current, fresh), fresh)

    def test_same_ground_identity_does_not_pin_source_history(self):
        old, tip = self.ledger()
        ab, _ = self.saved(old, tip)
        other, other_tip = self.ledger((replace(PREFIX[0], source="different-report"), *PREFIX[1:]))
        snap, _, _ = pinned(other, other_tip)
        self.assertEqual(ab.answer.identity, snap.identity)
        self.assertNotEqual(tip, other_tip)
        self.assertFalse(ab.answer.recheck(snap, other_tip, Q))
        self.assertTrue(replace(ab.answer, tip=other_tip).recheck(snap, other_tip, Q))
        self.assertIsNone(recheck(other, other_tip, ab))
        forged = replace(ab, origins=((5, 6), (3, 4)))
        self.assertIsNone(recheck(old, tip, forged))
        self.assertIsNone(recheck(old, other_tip, ab))


if __name__ == "__main__":
    unittest.main()
