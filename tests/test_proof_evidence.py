from dataclasses import replace
from fractions import Fraction as F
import unittest

from logistream.core.ledger import GENESIS, RULES, Ledger, Record, parse, solve
from reproduction.proof_evidence import (
    AxiomLeaf, AxiomScope, Endpoint, Estimate, Identity, Joint, project,
)

Q = "ancestor(a,c)"
A, B, C = "parent(a,c)", "parent(a,b)", "parent(b,c)"
P = (F(2, 5), F(3, 5))


class ProjectionTests(unittest.TestCase):
    def setup_case(self, inputs=(A,), objections=()):
        self.store = Ledger(":memory:")
        self.addCleanup(self.store.close)
        rows = []
        for i, text in enumerate(inputs):
            rows.append(Record(text, f"sensor{i}", 7))
            rows.append(Record(text, "operator", 9, "ADMIT", len(rows)))
        rows.extend(Record(text, f"opponent{i}", 7, "REFUTED") for i, text in enumerate(objections))
        self.tip = self.store.append(GENESIS, rows)
        self.snap = self.store.read(self.tip)[0]
        self.direct = solve(self.snap, self.tip, Q)
        self.estimates = tuple(Estimate(self.tip, i, Identity(parse(r.raw, "parent"), 7, "M"), P)
                               for i, r in enumerate(rows, 1) if r.status != "ADMIT")

    def path(self, vertices):
        # A separate valid proof of the same query via exact ground rules.
        nodes = []
        for a, b in zip(vertices, vertices[1:]):
            nodes.append((("parent", a, b), -1, ()))
        for i in reversed(range(len(vertices)-1)):
            head = ("ancestor", vertices[i], vertices[-1])
            refs = (i,) if i == len(vertices)-2 else (i, len(nodes)-1)
            rule = RULES.index((head, tuple(nodes[j][0] for j in refs)))
            nodes.append((head, rule, refs))
        candidate = replace(self.direct, proof=tuple(nodes))
        self.assertTrue(candidate.recheck(self.snap, self.tip, Q))
        return candidate

    def run_case(self, **changes):
        kw = dict(store=self.store, tip=self.tip, text=Q, answers=(self.direct,),
                  estimates=self.estimates, time=7, model="M")
        return project(**(kw | changes))

    def refused(self, reason, **kw):
        self.assertEqual(self.run_case(**kw), {"status": "UNKNOWN", "reason": reason})

    def test_repeated_and_redundant_routes(self):
        # E or (E and F and G) = E. No circular proof dependencies.
        self.setup_case((A, "parent(c,b)", C))
        long = self.path("acbc")
        result = self.run_case(answers=(long, self.direct, long))
        r = result["support"]
        self.assertEqual(r["paths"], ((1,), (1, 3, 5)))
        self.assertEqual(r["exact"], P)
        self.assertEqual(r["outer"], P)
        self.assertEqual(len(r["origins"]), 3)
        self.assertEqual(r["origins"][0].source, "sensor0")
        self.assertEqual(r["origins"][0].estimate.tip, self.tip)
        self.assertIsNone(result["opposition"])
        # Real solve() includes unrelated facts. Reachable cone ignores them.
        s = self.run_case(answers=(self.direct, self.direct), estimates=self.estimates[:1])
        self.assertEqual(s["support"]["outer"], P)

    def test_two_distinct_paths_and_separate_counter_report(self):
        self.setup_case((A, B, C), (B,))
        data = tuple(replace(e, bounds=(x, x)) for e, x in
                     zip(self.estimates, (F(1, 5), F(4, 5), F(4, 5), F(9, 10))))
        result = self.run_case(answers=(self.direct, self.path("abc")), estimates=data)
        self.assertEqual(result["support"]["exact"], (F(3, 5), 1))
        self.assertEqual(result["opposition"]["exact"], (F(9, 10),)*2)
        self.assertEqual(result["opposition"]["origins"][0].status, "REFUTED")
        self.assertEqual(result["opposition"]["paths"], ((7,),))
        self.refused("incomplete", answers=(self.direct, self.path("abc")), estimates=data[:3])

    def test_scope_pin_and_type(self):
        self.setup_case()
        e, = self.estimates
        for changes in (dict(model="N"), dict(time=8), dict(time=True),
                        dict(subject=parse(B, "parent"))):
            self.refused("scope", estimates=(replace(e, identity=replace(e.identity, **changes)),))
        for changes in (dict(event=True), dict(event=2), dict(tip="0"*64)):
            self.refused("binding", estimates=(replace(e, **changes),))
        self.refused("invalid", estimates=(replace(e, bounds=(0.4, 0.6)),))
        self.refused("binding", estimates=(e, e))
        self.refused("capacity", answers=(self.direct,)*17)
        self.refused("proof", text="ancestor(b,c)")
        self.refused("proof", answers=(replace(self.direct, identity="f"*64),))

    def test_same_snapshot_different_history_and_retraction(self):
        self.setup_case()
        other = Ledger(":memory:")
        self.addCleanup(other.close)
        tip = other.append(GENESIS, (Record(A, "unrelated", 7), Record(A, "operator", 9, "ADMIT", 1)))
        self.assertEqual(self.snap.identity, other.read(tip)[0].identity)
        self.refused("proof", store=other, tip=tip)
        tip2 = self.store.append(self.tip, (Record(A, "operator", 11, "RETRACT", 1),))
        self.refused("invalid")  # old trusted tip no longer current
        self.refused("proof", tip=tip2)

    def test_deep_corrupt_ledger_payload(self):
        self.setup_case()
        # Within the ledger's 4096-character limit, but too deep for json.loads.
        payload = "[" * 2047 + "0" + "]" * 2047
        with self.store.db:
            self.store.db.execute("UPDATE events SET payload=? WHERE n=1", (payload,))
        self.refused("invalid")

    def test_self_support_and_false_status(self):
        self.setup_case((A, "parent(a,a)"))
        self.refused("self_support", answers=(self.path("aac"),))
        self.refused("proof", answers=(replace(self.direct, status="NONDERIVED"),))
        self.refused("proof", answers=(replace(self.direct, proof=((self.direct.query, 0, (0,)),)),))

    def test_duplicate_ownership_and_capacity(self):
        self.setup_case((A, A))
        self.refused("ambiguous_origin")
        self.setup_case((A,), (A, A))
        self.refused("ambiguous_objection")
        self.setup_case((A, "parent(a,b)", "parent(b,d)", "parent(d,c)"))
        self.refused("capacity", answers=(self.direct, self.path("abdc")))

    def test_three_root_joint_audit(self):
        self.setup_case((B, "parent(b,d)", "parent(d,c)"))
        self.estimates = tuple(replace(e, bounds=(F(1, 2),)*2) for e in self.estimates)
        a, b, c = (Endpoint(e.tip, e.event, e.identity) for e in self.estimates)
        ab = Joint(a, b, (F(3, 8),)*2, "survey-1")
        ac = Joint(a, c, (F(3, 8),)*2, "survey-2")
        self.assertEqual(self.run_case()["support"]["exact"], (0, F(1, 2)))
        self.assertEqual(self.run_case(joints=(ab,))["support"]["exact"], (0, F(3, 8)))
        reverse = Joint(b, a, ab.bounds, "survey-3")
        rows = (ab, ac, reverse)
        r = self.run_case(joints=rows)["support"]
        self.assertEqual(r["paths"], ((1, 3, 5),))
        self.assertEqual(r["joints"], rows)
        self.assertEqual(r["exact"], (F(1, 4), F(3, 8)))
        self.assertEqual(r["outer"], (0, F(1, 2)))
        self.refused("inconsistent", joints=(ab, ac, Joint(b, c, (F(0),)*2, "survey-4")))
        self.refused("capacity", joints=(ab,)*7)

    def test_joints_are_bound_to_used_support_only(self):
        self.setup_case((A, B, C), (B,))
        a, b, c, dissent = (Endpoint(e.tip, e.event, e.identity) for e in self.estimates)
        self.assertEqual(b.identity, dissent.identity)
        ab = Joint(a, b, (F(1, 4),)*2, "survey")
        # Unused leaf even though admitted and present in the submitted proof.
        self.refused("joint_binding", estimates=self.estimates[:1], joints=(ab,))
        kw = {"answers": (self.direct, self.path("abc"))}
        # Three non-point marginals plus one joint exceed the original LP cap.
        self.refused("capacity", **kw, joints=(ab,))
        self.estimates = tuple(replace(e, bounds=(F(1, 2),)*2) for e in self.estimates)
        result = self.run_case(**kw, joints=(ab,))
        self.assertEqual(result["support"]["joints"], (ab,))
        self.assertNotIn("joints", result["opposition"])
        for end in (dissent, a, replace(b, event=99), replace(b, event=True)):
            self.refused("joint_binding", **kw, joints=(ab, replace(ab, right=end)))
        for end in (replace(b, tip="0"*64), replace(b, identity=c.identity),
                    replace(b, identity=replace(b.identity, time=8)),
                    replace(b, identity=replace(b.identity, model="N"))):
            self.refused("joint_scope", **kw, joints=(ab, replace(ab, right=end)))
        self.refused("joint_source", **kw, joints=(replace(ab, source=" "),))
        self.refused("joint_source", **kw, joints=(("independent", a, b),))
        self.refused("invalid", **kw, joints=(replace(ab, bounds=(0.25, 0.25)),))
        self.refused("incomplete", **kw, estimates=self.estimates[:-1], joints=(ab,))

    def test_verified_scope_folds_joint_and_preserves_audit(self):
        self.setup_case((B, C), (B,))
        x, y, counter = self.estimates
        y = replace(y, bounds=(F(0), F(1)))
        a, b = (Endpoint(e.tip, e.event, e.identity) for e in (x, y))
        scope = AxiomScope("T", self.tip, self.snap, (a,))
        leaf = AxiomLeaf(scope, a)
        joint = Joint(b, a, (F(1, 3),)*2, "pair-source")
        kw = dict(scope=scope, axioms=(leaf,), estimates=(y, counter), joints=(joint,))
        r = self.run_case(**kw)
        self.assertEqual(r["support"]["outer"], (F(1, 3),)*2)
        self.assertEqual(r["support"]["exact"], (F(1, 3),)*2)
        self.assertEqual(r["support"]["axioms"], (leaf,))
        self.assertEqual(r["support"]["axiom_sources"][0][1].source, "sensor0")
        self.assertEqual(r["support"]["joints"], (joint,))
        self.assertEqual([o.estimate.event for o in r["support"]["origins"]], [3])
        self.assertEqual(r["opposition"]["outer"], P)
        self.assertNotIn("axioms", r["opposition"])
        self.refused("binding", **(kw | dict(estimates=(x, y, counter))))
        self.refused("incomplete", **(kw | dict(estimates=(y,))))
        self.refused("inconsistent", **(kw | dict(estimates=(self.estimates[1], counter))))
        explicit = self.run_case(estimates=(replace(x, bounds=(F(1),)*2), y, counter),
                                 joints=(joint,))["support"]
        self.assertNotIn("axioms", explicit)
        self.assertEqual(len(explicit["origins"]), 2)
        self.assertEqual(explicit["exact"], r["support"]["exact"])

    def test_no_typetag_or_foreign_scope_authority(self):
        self.setup_case((A,), (A,))
        x, counter = self.estimates
        a = Endpoint(x.tip, x.event, x.identity)
        scope = AxiomScope("T", self.tip, self.snap, (a,))
        leaf = AxiomLeaf(scope, a)
        kw = dict(scope=scope, axioms=(leaf,), estimates=(counter,))
        self.assertEqual(self.run_case(**kw)["support"]["outer"], (1, 1))
        self.refused("axiom_scope", **(kw | dict(scope=None)))
        self.refused("axiom_binding", **(kw | dict(scope=replace(scope))))
        self.refused("axiom_binding", **(kw | dict(axioms=(AxiomLeaf(scope, replace(a)),))))
        self.refused("axiom_binding", **(kw | dict(axioms=(True,))))
        self.refused("incomplete", **(kw | dict(axioms=())))
        self.refused("axiom_scope", **(kw | dict(scope=replace(scope, tip="0"*64))))
        self.refused("axiom_scope", **(kw | dict(scope=replace(scope, snapshot=replace(
            self.snap, facts=frozenset({parse(B, "parent")}))))))
        for wrong in (replace(a, event=counter.event), replace(a, event=True),
                      replace(a, identity=replace(a.identity, subject=parse(B, "parent")))):
            fake = replace(scope, approved=(wrong,))
            self.refused("axiom_binding", scope=fake, axioms=(AxiomLeaf(fake, wrong),),
                         estimates=(counter,))
        self.refused("axiom_scope", **(kw | dict(model="foreign")))
        self.refused("axiom_scope", **(kw | dict(time=8)))
