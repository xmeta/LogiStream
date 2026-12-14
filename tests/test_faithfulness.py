"""Negative cases F1-F17 of docs/semantic-faithfulness-contract.md (#77)."""
from dataclasses import replace
from hashlib import sha256
from itertools import product
import unittest

from logistream.core import faithfulness as fa
from logistream.core.faithfulness import (
    ACCEPT, AMBIGUOUS, INVALID, NONDERIVED, REFUTED, REJECT, SUPPORTED, UNASSESSED, UNIQUE,
    UNSUPPORTED, Provenance, Reading, SemanticRecord, decide, formalize, outcome, tally, translate)
from logistream.core.semantic_core import Snapshot, ancestor_rules

PERSONS = frozenset({"alis", "bob", "karl"})
LIKES = tuple((("likes", a, b), (("prami", a, b),)) for a, b in product(sorted(PERSONS), repeat=2))
BASE = Snapshot(3, frozenset({("parent", "alis", "bob")}), LIKES + ancestor_rules(sorted(PERSONS)))
PROV = Provenance(sha256(b"src").hexdigest(), "english", "test@1")


def reading(label, premises, query):
    return Reading(label, frozenset(premises), query)


R_AB = reading("ab", {("prami", "alis", "bob")}, ("likes", "alis", "bob"))
R_BA = reading("ba", {("prami", "bob", "alis")}, ("likes", "alis", "bob"))
R_ANC = reading("anc", {("parent", "bob", "karl")}, ("ancestor", "alis", "karl"))


def unique(r, score=None):
    return SemanticRecord(PROV, UNIQUE, (r,), score)


class Faithfulness(unittest.TestCase):
    def test_accept_records_layers_separately(self):
        f = formalize(BASE, R_ANC)
        v = decide(BASE, unique(R_ANC), (f,))
        self.assertEqual((v.status, v.proposition), (ACCEPT, ("ancestor", "alis", "karl")))
        self.assertEqual(v.assumptions, frozenset({("parent", "bob", "karl")}))
        self.assertEqual(v.background, frozenset({("parent", "alis", "bob")}))
        self.assertEqual(v.premise_truth, ((("parent", "bob", "karl"), UNASSESSED),))
        self.assertFalse(v.grounded)
        self.assertEqual(v.identity, fa.reading_snapshot(BASE, R_ANC).identity)

    def test_f1_target_substitution(self):
        other = reading("anc", R_ANC.premises, ("ancestor", "bob", "karl"))
        f = formalize(BASE, other)
        self.assertEqual(f.status, fa.VERIFIED)
        v = decide(BASE, unique(R_ANC), (f,))
        self.assertEqual((v.status, v.reason), (REJECT, "target substitution"))
        # A proof of another atom passed for this reading's query is INVALID.
        self.assertEqual(formalize(BASE, R_ANC, f.proof).status, INVALID)

    def test_f2_assumption_drop(self):
        f = formalize(BASE, R_ANC)
        for bad in (replace(f, assumptions=frozenset()), replace(f, background=frozenset()),
                    replace(f, assumptions=f.assumptions | {("prami", "alis", "bob")})):
            v = decide(BASE, unique(R_ANC), (bad,))
            self.assertEqual((v.status, v.reason), (REJECT, "assumption mismatch"))

    def test_f3_translation_mismatch_counts_as_unfaithful_accept(self):
        # The frontend reads passive "X is loved by Y" as prami(Y, X). An annotator
        # who meant the other role order makes this a valid but unfaithful proof.
        sem = translate("english", b"Alis is loved by Bob.", PERSONS, ("likes", "bob", "alis"))
        r = sem.readings[0]
        self.assertEqual(r.premises, frozenset({("prami", "bob", "alis")}))
        v = decide(BASE, sem, (formalize(BASE, r),))
        self.assertEqual(v.status, ACCEPT)
        wrong_gold = frozenset({(frozenset({("prami", "alis", "bob")}), ("likes", "bob", "alis"))})
        right_gold = frozenset({(r.premises, r.query)})
        self.assertEqual(outcome(v, wrong_gold), "unfaithful_accept")
        self.assertEqual(outcome(v, right_gold), "faithful_accept")

    def test_f4_unsupported_negation_is_not_nonderived(self):
        for raw in (b"Alis does not love Bob.", b"Everyone loves Bob.", b"Alis loves Zed."):
            sem = translate("english", raw, PERSONS, ("likes", "alis", "bob"))
            self.assertEqual((sem.status, sem.readings), (UNSUPPORTED, ()))
            v = decide(BASE, sem, ())
            self.assertEqual(v.status, UNSUPPORTED)
            self.assertIsNone(v.proposition)
            self.assertEqual(outcome(v, frozenset()), "faithful_abstain")
            gold = frozenset({(frozenset({("prami", "alis", "bob")}), ("likes", "alis", "bob"))})
            self.assertEqual(outcome(v, gold), "unfaithful_abstain")
            stray = formalize(BASE, R_AB)
            self.assertEqual(decide(BASE, sem, (stray,)).status, REJECT)

    def test_f5_nonderived_is_not_false(self):
        r = reading("ab", {("prami", "alis", "bob")}, ("likes", "bob", "alis"))
        f = formalize(BASE, r)
        v = decide(BASE, unique(r), (f,))
        self.assertEqual((v.status, v.reason), (NONDERIVED, "not derivable (not false)"))
        self.assertNotIn(v.status, (ACCEPT, "FALSE"))
        self.assertEqual((v.assumptions, v.premise_truth), (frozenset(), ()))

    def test_f6_snapshot_mismatch(self):
        f = formalize(BASE, R_ANC)
        for later in (Snapshot(4, BASE.facts, BASE.rules),
                      Snapshot(3, BASE.facts | {("parent", "karl", "bob")}, BASE.rules)):
            v = decide(later, unique(R_ANC), (f,))
            self.assertEqual((v.status, v.reason), (REJECT, "snapshot mismatch"))
        # Trusted fact and reading premise coincide: the reading snapshot is the
        # same, but the base identity still tells them apart.
        trusted = Snapshot(3, BASE.facts | R_ANC.premises, BASE.rules)
        self.assertEqual(fa.reading_snapshot(trusted, R_ANC).identity, f.identity)
        v = decide(trusted, unique(R_ANC), (f,))
        self.assertEqual((v.status, v.reason), (REJECT, "snapshot mismatch"))
        own = decide(trusted, unique(R_ANC), (formalize(trusted, R_ANC),))
        self.assertEqual((own.status, own.base_identity), (ACCEPT, trusted.identity))
        self.assertEqual(own.assumptions, R_ANC.premises)  # still the reading's assertion

    def test_f2b_unused_leaves_are_not_assumptions(self):
        extra = ("prami", "alis", "bob")
        r = reading("anc", R_ANC.premises | {extra}, R_ANC.query)
        good = formalize(BASE, r)
        padded = ((extra, -1, ()),) + tuple((a, k, tuple(i + 1 for i in refs)) for a, k, refs in good.proof)
        f = formalize(BASE, r, padded)
        self.assertEqual(f.status, fa.VERIFIED)
        self.assertEqual(f.assumptions, good.assumptions)
        self.assertNotIn(extra, f.assumptions)
        v = decide(BASE, unique(r), (f,), {extra: REFUTED})
        self.assertEqual(v.status, ACCEPT)
        self.assertFalse(v.grounded)  # the used premise is UNASSESSED; REFUTED extra is ignored
        self.assertEqual(v.premise_truth, ((("parent", "bob", "karl"), UNASSESSED),))

    def test_f2c_query_among_premises_is_conditional(self):
        q = ("prami", "alis", "bob")
        r = reading("echo", {q}, q)
        v = decide(BASE, unique(r), (formalize(BASE, r),))
        self.assertEqual((v.status, v.assumptions), (ACCEPT, frozenset({q})))
        self.assertFalse(v.grounded)
        self.assertTrue(decide(BASE, unique(r), (formalize(BASE, r),), {q: SUPPORTED}).grounded)

    def test_f7_translation_score_never_changes_verdict(self):
        f = formalize(BASE, R_ANC)
        verdicts = {decide(BASE, unique(R_ANC, s), (f,)) for s in (None, 0.0, 0.5, 1.0, -3.0)}
        self.assertEqual(len(verdicts), 1)
        n = formalize(BASE, R_BA)
        self.assertEqual({decide(BASE, unique(R_BA, s), (n,)).status for s in (0.0, 1.0)}, {NONDERIVED})
        for bad in (float("nan"), float("inf"), 1):
            with self.assertRaises(ValueError):
                unique(R_ANC, bad)

    def test_f8_ambiguity_abstains_with_readings_and_common(self):
        sem = SemanticRecord(PROV, AMBIGUOUS, (R_AB, R_BA))
        fs = (formalize(BASE, R_AB), formalize(BASE, R_BA))
        v = decide(BASE, sem, fs)
        self.assertEqual(v.status, AMBIGUOUS)
        self.assertIsNone(v.proposition)
        self.assertEqual([x[:2] for x in v.readings], [("ab", fa.VERIFIED), ("ba", NONDERIVED)])
        self.assertNotIn(("likes", "alis", "bob"), v.common)
        self.assertIn(("parent", "alis", "bob"), v.common)
        self.assertEqual(outcome(v, frozenset(v.reading_ir)), "faithful_ambiguous")
        self.assertEqual(outcome(v, frozenset(v.reading_ir[:1])), "unfaithful_ambiguous")
        # A unique-reading accept where the annotation allows two readings is unfaithful.
        u = decide(BASE, unique(R_AB), fs[:1])
        self.assertEqual(outcome(u, frozenset(v.reading_ir)), "unfaithful_accept")

    def test_f9_false_premise_keeps_proof_status(self):
        f = formalize(BASE, R_ANC)
        p = next(iter(R_ANC.premises))
        refuted = decide(BASE, unique(R_ANC), (f,), {p: REFUTED})
        supported = decide(BASE, unique(R_ANC), (f,), {p: SUPPORTED})
        self.assertEqual((refuted.status, supported.status), (ACCEPT, ACCEPT))
        self.assertEqual(refuted.premise_truth, ((p, REFUTED),))
        self.assertFalse(refuted.grounded)
        self.assertTrue(supported.grounded)
        for bad in ({p: "TRUE"}, {p: ["x"]}, {("prami", "karl", "karl"): SUPPORTED}):
            with self.assertRaises(ValueError):
                decide(BASE, unique(R_ANC), (f,), bad)

    def test_f10_invalid_proofs(self):
        good = formalize(BASE, R_ANC).proof
        broken = (
            (("parent", "karl", "alis"), -1, ()) + good[1:],  # absent fact
            good[:-1],                                         # truncated
            tuple((a, r, tuple(i + 1 for i in refs)) for a, r, refs in good),  # forward refs
        )
        for proof in broken:
            f = formalize(BASE, R_ANC, proof)
            self.assertEqual(f.status, INVALID)
            v = decide(BASE, unique(R_ANC), (f,))
            self.assertEqual((v.status, v.reason), (REJECT, "invalid proof"))
        forged = replace(formalize(BASE, R_ANC), proof=good[:-1])
        self.assertEqual(decide(BASE, unique(R_ANC), (forged,)).reason, "invalid proof")

    def test_compound_role_error_is_hidden_by_invalid_proof(self):
        sem = unique(R_AB)
        f = formalize(BASE, R_AB)
        self.assertEqual(f.status, fa.VERIFIED)
        damaged = replace(f, proof=f.proof[:-1])

        # Hand-written reference readings are not an input to decide().
        q = ("likes", "alis", "bob")
        proof_only = frozenset({(frozenset({("prami", "alis", "bob")}), q)})
        role_and_proof = frozenset({(frozenset({("prami", "bob", "alis")}), q)})
        proof_reject = decide(BASE, sem, (damaged,))
        compound_reject = decide(BASE, sem, (damaged,))
        self.assertEqual(proof_reject, compound_reject)
        self.assertEqual((proof_reject.status, proof_reject.reason), (REJECT, "invalid proof"))
        self.assertEqual(outcome(proof_reject, proof_only), "reject")
        self.assertEqual(outcome(compound_reject, role_and_proof), "reject")

        # Restore only proof integrity, not the emitted reading.
        restored = decide(BASE, sem, (f,))
        self.assertEqual(restored.status, ACCEPT)
        self.assertEqual(outcome(restored, proof_only), "faithful_accept")
        self.assertEqual(outcome(restored, role_and_proof), "unfaithful_accept")

    def test_f11_conclusion_set_tampering(self):
        f = formalize(BASE, R_ANC)
        for bad in (f.derivable - {("ancestor", "alis", "bob")}, f.derivable | {("likes", "karl", "karl")}):
            v = decide(BASE, unique(R_ANC), (replace(f, derivable=bad),))
            self.assertEqual((v.status, v.reason), (REJECT, "conclusion mismatch"))

    def test_f12_derivable_reported_nonderived(self):
        f = formalize(BASE, R_ANC)
        forged = replace(f, status=NONDERIVED, proof=(), assumptions=frozenset(), background=frozenset())
        v = decide(BASE, unique(R_ANC), (forged,))
        self.assertEqual((v.status, v.reason), (REJECT, "derivable proposition reported NONDERIVED"))

    def test_f13_reading_and_record_consistency(self):
        with self.assertRaises(ValueError):
            SemanticRecord(PROV, UNIQUE, (R_AB, R_BA))
        with self.assertRaises(ValueError):
            SemanticRecord(PROV, AMBIGUOUS, (R_AB,))
        with self.assertRaises(ValueError):
            SemanticRecord(PROV, UNSUPPORTED, (R_AB,))
        with self.assertRaises(ValueError):
            SemanticRecord(PROV, AMBIGUOUS, (R_AB, replace(R_AB, label="ab2")))
        with self.assertRaises(ValueError):
            SemanticRecord(PROV, AMBIGUOUS, (R_AB, replace(R_BA, label="ab")))
        f = formalize(BASE, R_AB)
        sem = SemanticRecord(PROV, AMBIGUOUS, (R_AB, R_BA))
        self.assertEqual(decide(BASE, sem, (f,)).reason, "formal records do not match allowed readings")
        self.assertEqual(decide(BASE, sem, (f, f)).reason, "malformed or duplicate formal record")
        self.assertEqual(decide(BASE, unique(R_AB), (replace(f, reading="zz"),)).status, REJECT)
        with self.assertRaises(ValueError):
            replace(f, proof=())  # VERIFIED without a proof
        with self.assertRaises(ValueError):
            Reading("ab", {("prami", "alis", "bob")}, ("likes", "alis", "bob"))  # set, not frozenset
        with self.assertRaises(ValueError):
            Reading("ab", frozenset({("prami", "alis")}), ("likes", "alis", "bob"))

    def test_f14_tally_keeps_every_input(self):
        rows = ["faithful_accept", "unfaithful_accept", "faithful_abstain", "unfaithful_abstain", "reject"]
        t = tally(rows)
        self.assertEqual(t["n"], 5)
        self.assertEqual((t["unfaithful_accept_rate"], t["faithful_accept_rate"]), (0.2, 0.2))
        self.assertEqual(sum(t["counts"].values()), 5)
        for bad in ([], ["accept"]):
            with self.assertRaises(ValueError):
                tally(bad)

    def test_f15_provenance_is_versioned(self):
        sem = translate("lojban", b"la .alis. prami la .bob.", PERSONS, ("likes", "alis", "bob"))
        self.assertEqual(sem.provenance.frontend, fa.FRONTEND)
        self.assertEqual(sem.provenance.source_sha256, sha256(b"la .alis. prami la .bob.").hexdigest())
        for frontend in ("test", "test@", "Test@1"):
            with self.assertRaises(ValueError):
                Provenance(PROV.source_sha256, "english", frontend)
        with self.assertRaises(ValueError):
            Provenance("0" * 63, "english", "test@1")
        with self.assertRaises(ValueError):
            Provenance(PROV.source_sha256, "english", "test@1", "model")
        self.assertEqual(sem.provenance.query_origin, "caller")
        with self.assertRaises(ValueError):
            translate("lojban", b"la .alis. prami la .bob.", PERSONS, ("likes", "alis"))

    def test_f17_verdict_shape_is_checked(self):
        for args, kw in ((("ACCEPT", "x", None, ()), {}),
                         (("UNSUPPORTED", "x", None, ()), {"proposition": ("likes", "alis", "bob")}),
                         (("AMBIGUOUS", "x", None, ()), {}),
                         (("FALSE", "x", None, ()), {})):
            with self.assertRaises(ValueError):
                fa.Verdict(*args, **kw)

    def test_f16_all_frontend_forms_reach_the_same_verdict(self):
        q = ("likes", "alis", "bob")
        forms = (("english", b"Alis loves Bob."), ("english", b"Bob is loved by Alis."),
                 ("lojban", b"la .bob. se prami la .alis."), ("datalog", b"prami(alis,bob)."),
                 ("json", b'{"prami":["alis","bob"]}'))
        seen = set()
        for language, raw in forms:
            sem = translate(language, raw, PERSONS, q)
            v = decide(BASE, sem, (formalize(BASE, sem.readings[0]),))
            seen.add((v.status, v.proposition, v.assumptions, v.identity))
        self.assertEqual(len(seen), 1)


    def test_shared_formal_record_keeps_each_source_trace(self):
        question = ("likes", "alis", "bob")
        inputs = (b"Alis loves Bob.", b"Bob is loved by Alis.")
        interpretations = [translate("english", raw, PERSONS, question) for raw in inputs]
        self.assertEqual(interpretations[0].readings, interpretations[1].readings)
        formal = formalize(BASE, interpretations[0].readings[0])

        traces = []
        for raw, sem in zip(inputs, interpretations):
            with self.subTest(raw=raw):
                verdict = decide(BASE, sem, (formal,))
                self.assertEqual((verdict.status, verdict.proposition), (ACCEPT, question))
                self.assertEqual((verdict.base_identity, verdict.identity, verdict.assumptions),
                                 (BASE.identity, formal.identity, formal.assumptions))
                self.assertEqual(verdict.provenance, sem.provenance)
                self.assertEqual(verdict.provenance, Provenance(
                    sha256(raw).hexdigest(), "english", fa.FRONTEND, "caller"))
                traces.append(verdict.provenance.source_sha256)
        self.assertEqual(len(set(traces)), len(inputs))


if __name__ == "__main__":
    unittest.main()
