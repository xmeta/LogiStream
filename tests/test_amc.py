from dataclasses import fields, replace
import json
from pathlib import Path
import unittest

from logistream.core.amc import (
    OPERATIONS, TERMINAL, TRANSITIONS, TRIGGERS, BaseSnapshot, Budget, Candidate,
    DerivedItem, Guarantee, Job, JobManifest, OperationKind, State, Tier, Usage,
    check_candidate)

SNAP = "a" * 64
SCHEMA = Path(__file__).resolve().parents[1] / "docs" / "amc-job.schema.json"


def manifest(**kw):
    base = dict(job_id="job-1", snapshot_id=SNAP, source_watermark=7,
                policy_version="p1", operator_version="op1", operation="dedup",
                trigger="periodic-light", seed=0, budget=Budget(100, 1000, 10))
    base.update(kw)
    return JobManifest(**base)


BASE = BaseSnapshot(SNAP, 7, frozenset({"r1", "r2", "r3"}))


def item(**kw):
    base = dict(item_id="d1", tier=Tier.STRUCTURED, sources=("r1", "r2"),
                guarantee=Guarantee.LOSSLESS)
    base.update(kw)
    return DerivedItem(**base)


def staged(m=None, items=None):
    m = m or manifest()
    cand = Candidate(m.digest(), items if items is not None else (item(),))
    return Job(m).start(BASE).stage(cand, Usage(10, 10, len(cand.items)))


class ManifestTests(unittest.TestCase):
    def test_digest_is_canonical_and_binds_every_field(self):
        m = manifest()
        self.assertEqual(m.digest(), manifest().digest())
        variants = [manifest(job_id="job-2"), manifest(snapshot_id="b" * 64),
                    manifest(source_watermark=8), manifest(policy_version="p2"),
                    manifest(operator_version="op2"), manifest(operation="index"),
                    manifest(trigger="volume"), manifest(seed=1),
                    manifest(budget=Budget(100, 1000, 9))]
        self.assertEqual(len({v.digest() for v in variants} | {m.digest()}), 10)

    def test_invalid_manifests(self):
        for kw in (dict(snapshot_id="A" * 64), dict(snapshot_id="a" * 63),
                   dict(source_watermark=-1), dict(source_watermark=True),
                   dict(operation="delete-raw"), dict(trigger="revocation"),
                   dict(job_id=""), dict(policy_version="P 1"), dict(seed=2**63),
                   dict(budget=(1, 1, 1))):
            with self.assertRaises(ValueError, msg=kw):
                manifest(**kw)
        for args in ((0, 1, 1), (1, 1, 5000), (1.0, 1, 1)):
            with self.assertRaises(ValueError):
                Budget(*args)

    def test_schema_matches_dataclasses(self):
        schema = json.loads(SCHEMA.read_text())
        self.assertEqual(set(schema["properties"]), {f.name for f in fields(JobManifest)})
        self.assertEqual(set(schema["required"]), {f.name for f in fields(JobManifest)})
        budget = schema["properties"]["budget"]
        self.assertEqual(set(budget["properties"]), {f.name for f in fields(Budget)})
        self.assertEqual(set(schema["properties"]["operation"]["enum"]), set(OPERATIONS))
        self.assertEqual(schema["properties"]["trigger"]["enum"], list(TRIGGERS))
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(json.loads(manifest().canonical())), set(schema["properties"]))


class OperationTests(unittest.TestCase):
    def test_no_operation_promotes_or_writes_raw(self):
        self.assertEqual(len(OPERATIONS), 10)
        for op in OPERATIONS.values():
            self.assertFalse(op.may_promote)
            self.assertIsNot(op.output_tier, Tier.RAW)
            self.assertTrue(op.preconditions and op.loss)
        with self.assertRaises(ValueError):
            OperationKind("x", Guarantee.LOSSLESS, Tier.SKILL, ("p",), "none", True)
        with self.assertRaises(ValueError):
            OperationKind("x", Guarantee.LOSSLESS, Tier.RAW, ("p",), "none")

    def test_derived_items_never_certain_or_untraced(self):
        for kw in (dict(epistemic="Proven"), dict(epistemic="Axiomatic"),
                   dict(epistemic="CONFIRMED"), dict(sources=()), dict(sources=("r1", "r1")),
                   dict(sources=["r1"]), dict(tier=Tier.RAW), dict(item_id="")):
            with self.assertRaises(ValueError, msg=kw):
                item(**kw)
        with self.assertRaises(ValueError):
            Candidate(SNAP, (item(), item()))


class StateMachineTests(unittest.TestCase):
    def test_happy_path_and_visibility(self):
        job = staged()
        self.assertEqual(job.visible_items(), ())
        job = job.validate(BASE)
        self.assertIs(job.state, State.VALIDATED)
        self.assertEqual(job.visible_items(), ())  # Validated is not Committed
        job = job.commit(SNAP, job.manifest.digest())
        self.assertIs(job.state, State.COMMITTED)
        self.assertEqual(len(job.visible_items()), 1)
        self.assertEqual([s.value for s in job.history],
                         ["Proposed", "Running", "Staged", "Validated", "Committed"])

    def test_illegal_transitions(self):
        m = manifest()
        cand = Candidate(m.digest(), (item(),))
        with self.assertRaisesRegex(ValueError, "illegal"):
            Job(m).stage(cand, Usage(1, 1, 1))  # Proposed -> Staged
        with self.assertRaisesRegex(ValueError, "illegal"):
            Job(m).start(BASE).commit(SNAP, m.digest())  # Running -> Committed
        with self.assertRaisesRegex(ValueError, "illegal"):
            staged().commit(SNAP, m.digest())  # Staged -> Committed skips validation
        done = staged().validate(BASE).commit(SNAP, m.digest())
        for step in (lambda j: j.cancel(), lambda j: j.fail("x"), lambda j: j.start(BASE)):
            with self.assertRaisesRegex(ValueError, "illegal"):
                step(done)
        self.assertEqual(TERMINAL, {State.COMMITTED, State.REJECTED, State.CANCELLED,
                                    State.BLOCKED, State.FAILED})
        for src, dsts in TRANSITIONS.items():
            self.assertNotIn(src, dsts)
            self.assertNotIn(State.PROPOSED, dsts)

    def test_mismatched_snapshot_or_watermark(self):
        for base in (BaseSnapshot("b" * 64, 7, BASE.raw_ids), BaseSnapshot(SNAP, 8, BASE.raw_ids)):
            job = Job(manifest()).start(base)
            self.assertIs(job.state, State.BLOCKED)
            job = staged().validate(base)
            self.assertIs(job.state, State.REJECTED)
            self.assertEqual(job.visible_items(), ())

    def test_missing_raw_trace(self):
        job = staged(items=(item(sources=("r1", "r9")),)).validate(BASE)
        self.assertIs(job.state, State.REJECTED)
        self.assertIn("untraceable", job.reason)

    def test_approximate_operation_cannot_claim_exactness(self):
        m = manifest(operation="approximate-summary")
        for g in (Guarantee.LOSSLESS, Guarantee.EQUIVALENCE):
            job = staged(m, (item(guarantee=g),)).validate(BASE)
            self.assertIs(job.state, State.REJECTED)
        ok = staged(m, (item(guarantee=Guarantee.APPROXIMATE),)).validate(BASE)
        self.assertIs(ok.state, State.VALIDATED)
        wrong_tier = staged(m, (item(guarantee=Guarantee.APPROXIMATE, tier=Tier.SKILL),))
        self.assertIs(wrong_tier.validate(BASE).state, State.REJECTED)

    def test_budget_overflow_blocks_without_partial_candidate(self):
        m = manifest()
        cand = Candidate(m.digest(), (item(),))
        running = Job(m).start(BASE)
        for usage in (Usage(101, 1, 1), Usage(1, 1001, 1), Usage(1, 1, 11)):
            job = running.stage(cand, usage)
            self.assertIs(job.state, State.BLOCKED)
            self.assertIsNone(job.candidate)
            self.assertIn("UNKNOWN", job.reason)
        many = Candidate(m.digest(), tuple(item(item_id="d%d" % i) for i in range(11)))
        self.assertIs(running.stage(many, Usage(1, 1, 1)).state, State.BLOCKED)

    def test_manifest_tampering_detected(self):
        m = manifest()
        cand = Candidate(replace(m, seed=1).digest(), (item(),))
        job = Job(m).start(BASE).stage(cand, Usage(1, 1, 1)).validate(BASE)
        self.assertIs(job.state, State.REJECTED)
        valid = staged().validate(BASE)
        with self.assertRaises(ValueError):
            valid.commit(SNAP, replace(m, budget=Budget(100, 1000, 11)).digest())
        self.assertIsNone(check_candidate(m, BASE, Candidate(m.digest(), (item(),))))

    def test_guards_hold_even_when_the_outcome_would_be_blocked(self):
        with self.assertRaisesRegex(ValueError, "illegal"):
            Job(manifest()).commit("c" * 64, manifest().digest())
        over = Usage(10**6, 1, 1)
        with self.assertRaisesRegex(ValueError, "illegal"):
            Job(manifest()).stage(Candidate(manifest().digest(), (item(),)), over)
        with self.assertRaisesRegex(ValueError, "illegal"):
            Job(manifest()).start(BASE).start(BASE)

    def test_hand_built_jobs_must_have_a_legal_history(self):
        m = manifest()
        cand = Candidate(m.digest(), (item(),))
        for kw in (dict(state=State.COMMITTED, candidate=cand),
                   dict(state=State.COMMITTED, candidate=cand,
                        history=(State.PROPOSED, State.COMMITTED)),
                   dict(state=State.PROPOSED, candidate=cand),
                   dict(state=State.RUNNING, history=(State.RUNNING,))):
            with self.assertRaises(ValueError, msg=kw):
                Job(m, **kw)

    def test_moved_base_blocks_commit(self):
        job = staged().validate(BASE).commit("c" * 64, manifest().digest())
        self.assertIs(job.state, State.BLOCKED)
        self.assertEqual(job.visible_items(), ())

    def test_cancel_and_fail(self):
        self.assertIs(Job(manifest()).cancel().state, State.CANCELLED)
        self.assertIs(staged().fail("crash").state, State.FAILED)
        self.assertIs(staged().validate(BASE).cancel().state, State.CANCELLED)
        with self.assertRaisesRegex(ValueError, "illegal"):
            Job(manifest()).fail("x")  # nothing ran yet


if __name__ == "__main__":
    unittest.main()
