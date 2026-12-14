"""#96: a fixed two-query coverage discriminator, not an AMC publish gate.

A completed observation with no response is an explicit synthetic record,
never inferred from silence. An explicit unobserved report has its own source;
it is not the same as being unable to check the originals. No claims about
natural language, confidence calibration or the real world.
"""
from collections import Counter
from dataclasses import replace
from datetime import date
import unittest

from logistream.core import amc, gkr


DAY, KNOWN = date(2026, 1, 1), date(2026, 1, 2)
QUERIES = tuple(gkr.Query("sample", attribute, DAY, KNOWN, gkr.Context("UTC"))
                for attribute in ("response_a", "response_b"))


def observation(rid, attribute, value, status):
    return gkr.Fact(rid, "sample", KNOWN, "UTC", "same-report", status,
                    attribute, value, DAY, KNOWN, "DynamicObservation")


# Trusted fixture pins the full ordered content, not just the set of IDs.
# Repeated reports are not independent votes. C is outside the query set.
RAW = (observation("r1", "response_a", "NO_RESPONSE", "Observed"),
       observation("r2", "response_b", "UNOBSERVED", "Unknown"),
       observation("r3", "response_c", "UNOBSERVED", "Unknown"),
       observation("r4", "response_b", "UNOBSERVED", "Unknown"))
BASE = amc.BaseSnapshot.of((r.rid for r in RAW), len(RAW))
MANIFEST = amc.JobManifest("coverage", BASE.snapshot_id, BASE.watermark,
                           "observation-profile-v1", "dev-v1", "equivalence-transform",
                           "periodic-light", 0, amc.Budget(100, 4096, 10))

# Hand-authored reference names encode (condition, value, source status)
# for this one subject/window. They do not change AMC's own epistemic state.
A = amc.DerivedItem("a", amc.Tier.STRUCTURED, ("r1",), amc.Guarantee.EQUIVALENCE,
                    "response_a:NO_RESPONSE:Observed")
B = amc.DerivedItem("b", amc.Tier.STRUCTURED, ("r2", "r4"), amc.Guarantee.EQUIVALENCE,
                    "response_b:UNOBSERVED:Unknown")


def replay(records):
    store = gkr.Store()
    for record in records:
        store.append(record)
    return store


def coverage(candidate, originals, per_query=2):
    """Compare a structurally validated candidate to *all* fixed GKR queries."""
    if originals != RAW:
        return amc.Verdict.UNKNOWN
    if amc.check_candidate(MANIFEST, BASE, candidate) or candidate.retires:
        return amc.Verdict.REJECT
    store = replay(originals)
    expected = Counter()
    for query in QUERIES:
        answer = gkr.evaluate(store, query, budget=per_query)
        if answer.status != gkr.VALUE or answer.kind != "DynamicObservation":
            return amc.Verdict.UNKNOWN
        reference = f"{query.attribute}:{answer.value}:{answer.trust}"
        expected[reference, frozenset(answer.deps)] += 1
    if any(i.guarantee is not amc.Guarantee.EQUIVALENCE or i.epistemic != "Unknown"
           for i in candidate.items):
        return amc.Verdict.REJECT
    actual = Counter((i.rationale, frozenset(i.sources)) for i in candidate.items)
    return amc.Verdict.PASS if actual == expected else amc.Verdict.REJECT


class ConditionCoverage(unittest.TestCase):
    def validated(self, *items):
        candidate = amc.Candidate(MANIFEST.digest(), items)
        # Synthetic declared charges, not measurements.
        usage = amc.Usage(1, len(candidate.canonical().encode()), len(items))
        job = amc.Job(MANIFEST).start(BASE).stage(candidate, usage).validate(amc.Usage(1, 0, 0))
        self.assertIs(job.state, amc.State.VALIDATED)
        self.assertEqual(job.visible_items(), ())
        return job.candidate

    def test_renaming_and_reordering_do_not_create_new_evidence(self):
        for items in ((A, B), (replace(B, item_id="b2", sources=("r4", "r2")), A)):
            self.assertIs(coverage(self.validated(*items), RAW), amc.Verdict.PASS)

    def test_trust_alone_cannot_distinguish_omission_from_explicit_unknown(self):
        explicit = gkr.evaluate(replay(RAW), QUERIES[1])
        missing = gkr.evaluate(replay((RAW[0], RAW[2])), QUERIES[1])
        self.assertEqual(explicit.trust, missing.trust)
        self.assertEqual((explicit.status, explicit.value, explicit.deps),
                         (gkr.VALUE, "UNOBSERVED", ("r2", "r4")))
        self.assertEqual((missing.status, missing.value, missing.deps), (gkr.UNKNOWN, None, ()))

    def test_structural_pass_is_not_condition_or_source_coverage(self):
        for case, items in {
            "omit explicit unknown": (A,),
            "duplicate condition": (A, B, replace(B, item_id="copy")),
            "drop condition": (replace(A, rationale="always:NO_RESPONSE:Observed"), B),
            "invent negative": (A, replace(B, rationale="response_b:NO_RESPONSE:Unknown")),
            "upgrade report": (A, replace(B, rationale="response_b:UNOBSERVED:Observed")),
            "borrow same label from C": (A, replace(B, sources=("r3", "r4"))),
            "collapse same report": (A, replace(B, sources=("r2",))),
            "weaker contract": (A, replace(B, guarantee=amc.Guarantee.APPROXIMATE)),
            "change confidence": (A, replace(B, epistemic="Probabilistic")),
        }.items():
            with self.subTest(case=case):
                self.assertIs(coverage(self.validated(*items), RAW), amc.Verdict.REJECT)

    def test_identical_rows_do_not_authorize_a_different_job_or_retirements(self):
        candidate = self.validated(A, B)
        other = replace(MANIFEST, operator_version="dev-v2")
        self.assertIs(coverage(replace(candidate, manifest_digest=other.digest()), RAW),
                      amc.Verdict.REJECT)
        self.assertIs(coverage(replace(candidate, retires=("old",)), RAW), amc.Verdict.REJECT)

    def test_unavailable_changed_or_incomplete_read_is_not_an_unobserved_report(self):
        candidate = self.validated(A, B)
        changed = (RAW[0], replace(RAW[1], evidence="other-report"), *RAW[2:])
        self.assertEqual(amc.BaseSnapshot.of((r.rid for r in changed), len(changed)), BASE)
        for records in (None, RAW[:-1], changed):
            self.assertIs(coverage(candidate, records), amc.Verdict.UNKNOWN)
        # One scan unit suffices for A, but not for B's two supports.
        self.assertIs(coverage(candidate, RAW, per_query=1), amc.Verdict.UNKNOWN)
