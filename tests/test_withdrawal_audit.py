"""Full reconstruction without transition(), solve(), or the grounded rules."""
from dataclasses import replace
from fractions import Fraction as F
from itertools import product
import unittest

from logistream.core.ledger import DOMAIN, GENESIS, Ledger
from logistream.core.snapshot_txn import raw, admit, retract
from reproduction.withdrawal_audit import Audit, audit
from reproduction.proof_evidence import Estimate, Identity, project


def oracle(events):
    # Rebuild direct edges from the last control per original; positive-length
    # Warshall closure, with no reflexive initialization.
    controls = {}
    for r in events:
        if r.ref:
            controls[r.ref] = r.status
    live = {i: events[i-1].raw for i, op in controls.items() if op == "ADMIT"}
    pairs = {tuple(s[7:-1].split(",")) for s in live.values()}
    for k in DOMAIN:
        pairs |= {(i, j) for i, j in product(DOMAIN, repeat=2)
                  if (i, k) in pairs and (k, j) in pairs}
    return live, {f"ancestor({i},{j})" for i, j in pairs}


class WithdrawalAudit(unittest.TestCase):
    def scenario(self, edges, removed, *, objections=()):
        store = Ledger(":memory:")
        self.addCleanup(store.close)
        events = []
        for i, edge in enumerate(edges):
            events.extend([raw(tuple(edge), source=str(i)), admit(tuple(edge), len(events)+1)])
        for edge in objections:
            events.append(replace(raw(tuple(edge)), status="REFUTED"))
        old = store.append(GENESIS, events)
        suffix = [replace(retract(tuple(edges[i]), 2*i+1), status=op) for i, op in removed]
        tip = store.append(old, suffix)
        result = audit(store, tip, len(events), old)
        self.assertEqual((result.status, result.tip), ("OK", tip))
        snap, _, _ = store.read(tip)
        before, reachable = oracle(events)
        after, expected = oracle(events + suffix)
        rows = {row.text: row for row in result.rows}
        self.assertEqual(len(result.rows), 64)
        self.assertEqual(set(rows), {f"ancestor({x},{y})" for x,y in product(DOMAIN, repeat=2)})
        self.assertEqual({q for q,r in rows.items() if r.route != "absent"}, reachable)
        self.assertEqual({q for q,r in rows.items() if r.answer is not None}, expected)
        for ref, queries in result.reverse:
            self.assertIn(ref, before)
            self.assertTrue(set(queries) <= reachable)
        for q, row in rows.items():
            if not row.answer:
                self.assertEqual((row.origins, row.objections), ((), ()))
                continue
            self.assertTrue(row.answer.recheck(snap, tip, q))
            leaves = {f"parent({a},{b})" for (_,a,b),r,_ in row.answer.proof if r == -1}
            self.assertEqual({after[i] for i in row.origins}, leaves)
            self.assertEqual(len(row.origins), len(leaves))
            self.assertEqual(row.objections, tuple(i for i, r in enumerate(events, 1)
                             if r.status == "REFUTED" and r.raw in leaves))
        return store, tip, old, len(events), rows, result

    def test_alternate_path_and_unrelated_replay(self):
        _, _, _, _, rows, result = self.scenario(
            ["ac", "ab", "bc", "ef"], [(0, "RETRACT")], objections=["ab", "ab"])
        self.assertEqual(dict(result.reverse)[1], ("ancestor(a,c)",))
        self.assertEqual(rows["ancestor(a,c)"].route, "replacement")
        self.assertEqual(rows["ancestor(a,c)"].origins, (3,5))
        self.assertEqual(rows["ancestor(a,c)"].objections, (9,10))
        self.assertEqual(rows["ancestor(e,f)"].route, "rechecked")

    def test_source_loss_without_atom_loss(self):
        store, tip, old, n, rows, _ = self.scenario(["ab","ab"], [(0, "EXPIRE")])
        q = rows["ancestor(a,b)"]
        self.assertEqual((q.route, q.origins), ("replacement", (3,)))
        prior = store.read(tip, n)[0]
        self.assertEqual(prior.facts, store.read(tip)[0].facts)
        self.assertFalse(q.answer.recheck(prior, old, q.text))
        self.assertEqual(self.scenario(["ab","ab"], [(1, "RETRACT")])[4][q.text].route,
                         "rechecked")

    def test_cycles_do_not_keep_lost_support_alive(self):
        _, _, _, _, rows, _ = self.scenario(
            ["ab","ba","bc","cd"], [(2, "RETRACT"), (3, "EXPIRE")])
        self.assertEqual(rows["ancestor(a,c)"].route, "lost")
        self.assertEqual(rows["ancestor(b,c)"].route, "lost")
        self.assertEqual(rows["ancestor(a,a)"].route, "rechecked")

    def test_stale_pins_and_unsupported_suffix(self):
        store, tip, old, n, _, _ = self.scenario(["ab"], [(0, "RETRACT")])
        for args in [(old,n,old), (tip,n,tip), (tip,True,old), (tip,0,GENESIS)]:
            self.assertEqual(audit(store, *args), Audit("UNKNOWN"))
        next_tip = store.append(tip, [admit(("a","b"), 1)])
        self.assertEqual(audit(store, next_tip, n, old), Audit("UNKNOWN"))
        self.assertEqual(audit(store, tip, n, old), Audit("UNKNOWN"))

    def test_not_a_policy_reader(self):
        store, tip, old, n, _, _ = self.scenario(["ab"], [(0, "RETRACT")])
        store.db.execute("CREATE TABLE policy (n INTEGER)")
        self.assertEqual(audit(store, tip, n, old), Audit("UNKNOWN"))

    def test_projection_requires_current_estimates_for_replacement(self):
        store, tip, old, _, rows, _ = self.scenario(
            ["ac", "ab", "bc"], [(0, "RETRACT")])
        row = rows["ancestor(a,c)"]
        estimates = tuple(Estimate(tip, i, Identity(("parent", x, y), 1, "M"),
                                   (F(2, 3), F(2, 3)))
                          for i, x, y in ((3, "a", "b"), (5, "b", "c")))
        stale = tuple(replace(e, tip=old) for e in estimates)
        args = (store, tip, row.text, (row.answer,))
        self.assertEqual(project(*args, stale, 1, "M")["status"], "UNKNOWN")
        result = project(*args, estimates, 1, "M")
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["support"]["outer"], (F(1, 3), F(2, 3)))

    def test_projection_rejects_stale_opposition_with_current_support(self):
        store, tip, old, _, rows, _ = self.scenario(
            ["ac", "ab", "bc"], [(0, "RETRACT")], objections=["ab"])
        row = rows["ancestor(a,c)"]
        self.assertEqual((row.route, row.origins, row.objections),
                         ("replacement", (3, 5), (7,)))
        support = tuple(Estimate(tip, i, Identity(("parent", x, y), 1, "M"),
                                 (F(2, 3), F(2, 3)))
                        for i, x, y in ((3, "a", "b"), (5, "b", "c")))
        objection = Estimate(tip, 7, Identity(("parent", "a", "b"), 1, "M"),
                             (F(1, 4), F(1, 4)))
        args = (store, tip, row.text, (row.answer,))
        current = project(*args, support + (objection,), 1, "M")
        self.assertEqual(current["status"], "OK")
        self.assertEqual(current["support"]["outer"], (F(1, 3), F(2, 3)))
        self.assertEqual(current["opposition"]["outer"], (F(1, 4), F(1, 4)))

        stale = replace(objection, tip=old)
        self.assertEqual(project(*args, support + (stale,), 1, "M"),
                         {"status": "UNKNOWN", "reason": "binding"})

    def test_every_pair_on_cycle_then_break(self):
        self.scenario(["ab", "bc", "cd", "de", "ef", "fg", "gh", "ha"],
                      [(7, "EXPIRE")])
