from dataclasses import fields, replace
import json
from pathlib import Path
import re
import unittest

from logistream.core.amc import (
    EPISTEMIC, HEX64, INT_MAX, MAX_ITEMS, MAX_SOURCES, NAME, OPERATIONS, SCHEMA_VERSION,
    TERMINAL, TRANSITIONS, TRIGGERS, BaseSnapshot, Budget, Candidate, DerivedItem,
    Guarantee, Job, JobManifest, OperationKind, State, Tier, Usage, Verdict,
    base_commitment, check_candidate)

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "docs" / "amc-job.schema.json"
EPISTEMIC_RS = ROOT / "rust" / "semantic-kernel" / "src" / "epistemic.rs"

BASE = BaseSnapshot.of({"r1", "r2", "r3"}, 7)
SNAP = BASE.snapshot_id
COST = Usage(1, 1, 0)


def manifest(**kw):
    base = dict(job_id="job-1", snapshot_id=SNAP, source_watermark=7,
                policy_version="p1", operator_version="op1", operation="dedup",
                trigger="periodic-light", seed=0, budget=Budget(100, 1000, 10))
    base.update(kw)
    return JobManifest(**base)


def item(**kw):
    base = dict(item_id="d1", tier=Tier.STRUCTURED, sources=("r1", "r2"),
                guarantee=Guarantee.LOSSLESS, rationale="hash-eq:r1=r2")
    base.update(kw)
    return DerivedItem(**base)


def staged(m=None, items=None, base=BASE, retires=()):
    m = m or manifest()
    cand = Candidate(m.digest(), items if items is not None else (item(),), retires)
    return Job(m).start(base).stage(cand, Usage(10, 10, len(cand.items)))


def validated(**kw):
    return staged(**kw).validate(COST)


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
        self.assertEqual(json.loads(m.canonical())["schema_version"], SCHEMA_VERSION)

    def test_invalid_manifests(self):
        for kw in (dict(snapshot_id="A" * 64), dict(snapshot_id="a" * 63),
                   dict(source_watermark=-1), dict(source_watermark=True),
                   dict(operation="delete-raw"), dict(trigger="revocation"),
                   dict(job_id=""), dict(policy_version="P 1"), dict(seed=2**63),
                   dict(budget=(1, 1, 1)), dict(schema_version="amc-job/1")):
            with self.assertRaises(ValueError, msg=kw):
                manifest(**kw)
        manifest(seed=INT_MAX)
        for args in ((0, 1, 1), (1, 1, MAX_ITEMS + 1), (1.0, 1, 1)):
            with self.assertRaises(ValueError):
                Budget(*args)

    def test_schema_matches_dataclasses(self):
        schema = json.loads(SCHEMA.read_text())
        props = schema["properties"]
        self.assertEqual(set(props), {f.name for f in fields(JobManifest)})
        self.assertEqual(set(schema["required"]), {f.name for f in fields(JobManifest)})
        self.assertEqual(props["schema_version"]["const"], SCHEMA_VERSION)
        self.assertTrue(schema["$id"].endswith("/v" + SCHEMA_VERSION.split("/")[1]))
        budget = props["budget"]
        self.assertEqual(set(budget["properties"]), {f.name for f in fields(Budget)})
        self.assertEqual(set(props["operation"]["enum"]), set(OPERATIONS))
        self.assertEqual(props["trigger"]["enum"], list(TRIGGERS))
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(json.loads(manifest().canonical())), set(props))

    def test_schema_patterns_and_bounds_match_code(self):
        schema = json.loads(SCHEMA.read_text())
        props = schema["properties"]
        for key in ("job_id", "policy_version", "operator_version"):
            self.assertEqual(props[key]["pattern"], "^%s$" % NAME.pattern)
        self.assertEqual(props["snapshot_id"]["pattern"], "^%s$" % HEX64.pattern)
        for key in ("source_watermark", "seed"):
            self.assertEqual((props[key]["minimum"], props[key]["maximum"]), (0, INT_MAX))
        self.assertEqual(INT_MAX, 2**63 - 1)
        b = props["budget"]["properties"]
        for key in ("max_steps", "max_bytes"):
            self.assertEqual((b[key]["minimum"], b[key]["maximum"]), (1, INT_MAX))
        self.assertEqual(b["max_items"]["maximum"], MAX_ITEMS)
        # Python fullmatch and the anchored schema regex agree on edge cases.
        for value in ("a", "a" * 64, "a" * 65, "-a", "a-", "A", "a b", "0._-"):
            self.assertEqual(bool(NAME.fullmatch(value)),
                             bool(re.search(props["job_id"]["pattern"], value)), value)
        item_s = schema["$defs"]["item"]["properties"]
        self.assertEqual(item_s["epistemic"]["enum"], list(EPISTEMIC))
        self.assertEqual(item_s["guarantee"]["enum"], [g.name for g in Guarantee])
        self.assertEqual(set(item_s["tier"]["enum"]), {t.value for t in Tier} - {"raw"})
        self.assertEqual(item_s["sources"]["maxItems"], MAX_SOURCES)

    def test_result_matches_schema(self):
        schema = json.loads(SCHEMA.read_text())["$defs"]
        res = schema["result"]
        for job in (Job(manifest()), validated().commit(SNAP, validated().candidate.digest()),
                    staged().validate(Usage(10**6, 1, 1))):
            out = job.result()
            self.assertEqual(set(out), set(res["properties"]))
            self.assertEqual(set(res["required"]), set(out))
            self.assertIn(out["state"], res["properties"]["state"]["enum"])
            self.assertIn(out["verdict"], res["properties"]["verdict"]["enum"])
            self.assertEqual(set(out["cost"]), set(res["properties"]["cost"]["properties"]))
            for m in out["mapping"]:
                self.assertEqual(set(m), set(schema["item"]["properties"]))
            json.dumps(out)
        self.assertEqual(res["properties"]["state"]["enum"], [s.value for s in State])
        self.assertEqual(res["properties"]["verdict"]["enum"], [v.value for v in Verdict] + [None])


class CanonicalTextTests(unittest.TestCase):
    def test_scalar_text_preserves_canonical_commitments(self):
        # BMP, supplementary character, and decomposed accent. No normalization.
        text = "資料\U0001f333e\u0301"
        ids = (text, "r1")
        base = BaseSnapshot.of(ids, 7)
        self.assertEqual(base.snapshot_id, base_commitment(iter(ids), 7))
        value = item(item_id="d-" + text, sources=ids, rationale="ref-" + text)
        candidate = Candidate("a" * 64, (value,), ("old-" + text,))
        # Pinned using the previous canonical encoder on these valid inputs.
        self.assertEqual(base.snapshot_id,
                         "bf505efde454c5dab7d40bffed3c6052b1c7973dc096f03f55e102c7c384781c")
        self.assertEqual(candidate.digest(),
                         "9400c617d3b28003e61789fc45c5cd0879777a9d3d0118f1c3b857e6f07a505f")
        self.assertEqual(json.loads(candidate.canonical())["items"], [value.as_dict()])

    def test_invalid_text_rejected_at_input(self):
        for bad in ("", None, "\ud800", "a\ud800z", "\udbff", "\udc00", "\udfff"):
            with self.subTest(bad=bad):
                ids = ("r1", bad)
                with self.assertRaisesRegex(ValueError, "invalid raw_ids"):
                    base_commitment(iter(ids), 7)
                with self.assertRaisesRegex(ValueError, "invalid raw_ids"):
                    BaseSnapshot.of(ids, 7)
                with self.assertRaisesRegex(ValueError, "invalid raw_ids"):
                    BaseSnapshot(SNAP, 7, frozenset(ids))
                with self.assertRaises(ValueError):
                    item(item_id=bad)
                with self.assertRaises(ValueError):
                    item(sources=ids)
                with self.assertRaises(ValueError):
                    item(rationale=bad)
                with self.assertRaises(ValueError):
                    Candidate("a" * 64, (item(),), ("old", bad))


class BaseTests(unittest.TestCase):
    def test_snapshot_id_commits_to_raw_ids(self):
        # Review P1-1: a base with the same id but extra raw ids is rejected.
        with self.assertRaisesRegex(ValueError, "commit"):
            BaseSnapshot(SNAP, 7, frozenset({"r1", "r2", "r3", "r9"}))
        with self.assertRaisesRegex(ValueError, "commit"):
            BaseSnapshot(SNAP, 8, BASE.raw_ids)
        self.assertEqual(SNAP, base_commitment(["r3", "r1", "r2"], 7))

    def test_validate_uses_the_pinned_base(self):
        # An item citing r9 cannot be validated by swapping in a larger base:
        # validate takes no base, and a larger base has a different id.
        job = staged(items=(item(sources=("r1", "r9")),)).validate(COST)
        self.assertIs(job.state, State.REJECTED)
        self.assertIs(job.verdict, Verdict.REJECT)
        self.assertIn("untraceable", job.reason)
        bigger = BaseSnapshot.of({"r1", "r2", "r3", "r9"}, 7)
        self.assertIs(Job(manifest()).start(bigger).state, State.BLOCKED)

    def test_mismatch_is_blocked_unknown(self):
        for base in (BaseSnapshot.of({"r1"}, 7), BaseSnapshot.of(BASE.raw_ids, 8)):
            job = Job(manifest()).start(base)
            self.assertIs(job.state, State.BLOCKED)
            self.assertIs(job.verdict, Verdict.UNKNOWN)
            self.assertIsNone(job.base)
            self.assertEqual(job.visible_items(), ())


class OperationTests(unittest.TestCase):
    def test_no_operation_promotes_or_writes_raw(self):
        self.assertEqual(len(OPERATIONS), 10)
        for op in OPERATIONS.values():
            self.assertFalse(op.may_promote)
            self.assertIsNot(op.output_tier, Tier.RAW)
            self.assertTrue(op.preconditions and op.loss)
        self.assertIs(OPERATIONS["index"].guarantee, Guarantee.REGENERABLE)
        with self.assertRaises(ValueError):
            OperationKind("x", Guarantee.LOSSLESS, Tier.SKILL, ("p",), "none", True)
        with self.assertRaises(ValueError):
            OperationKind("x", Guarantee.LOSSLESS, Tier.RAW, ("p",), "none")

    def test_derived_items_never_certain_or_untraced(self):
        for kw in (dict(epistemic="Proven"), dict(epistemic="Axiomatic"),
                   dict(epistemic="CONFIRMED"), dict(epistemic="UNVERIFIED"),
                   dict(sources=()), dict(sources=("r1", "r1")),
                   dict(sources=["r1"]), dict(tier=Tier.RAW), dict(item_id=""),
                   dict(rationale="")):
            with self.assertRaises(ValueError, msg=kw):
                item(**kw)
        with self.assertRaises(ValueError):
            Candidate(SNAP, (item(), item()))
        with self.assertRaises(ValueError):
            Candidate(SNAP, (item(),), ("x", "x"))

    def test_epistemic_names_exist_in_the_rust_kernel(self):
        src = EPISTEMIC_RS.read_text()
        body = re.search(r"pub enum Confidence \{(.*?)\}", src, re.S).group(1)
        variants = set(re.findall(r"^\s*([A-Z][A-Za-z]*)", body, re.M))
        self.assertEqual(variants, {"Axiomatic", "Proven", "Probabilistic", "Unknown"})
        self.assertTrue(set(EPISTEMIC) <= variants)
        self.assertFalse({"Axiomatic", "Proven"} & set(EPISTEMIC))

    def test_index_and_equivalence_paths(self):
        idx = manifest(operation="index")
        ok = validated(m=idx, items=(item(tier=Tier.WORKING, guarantee=Guarantee.REGENERABLE),))
        self.assertIs(ok.state, State.VALIDATED)
        bad = validated(m=idx, items=(item(tier=Tier.WORKING, guarantee=Guarantee.LOSSLESS),))
        self.assertIs(bad.state, State.REJECTED)
        eq = manifest(operation="equivalence-transform")
        self.assertIs(validated(m=eq, items=(item(guarantee=Guarantee.EQUIVALENCE),)).state,
                      State.VALIDATED)
        self.assertIs(validated(m=eq, items=(item(guarantee=Guarantee.LOSSLESS),)).state,
                      State.REJECTED)

    def test_skill_candidate_stays_unknown_and_is_bound_to_manifest_versions(self):
        m = manifest(operation="skill-extraction")
        skill = item(tier=Tier.SKILL, guarantee=Guarantee.APPROXIMATE,
                     rationale="trace:only")
        candidate = Candidate(m.digest(), (skill,))

        def validate_for(target):
            return Job(target).start(BASE).stage(candidate, Usage(1, 1, 1)).validate(COST)

        # Structural validation and commit never authorize or certify a skill.
        validated_skill = validate_for(m)
        self.assertIs(validated_skill.state, State.VALIDATED)
        self.assertEqual(validated_skill.visible_items(), ())
        committed = validated_skill.commit(SNAP, candidate.digest())
        self.assertIs(committed.state, State.COMMITTED)
        self.assertIs(committed.verdict, Verdict.PASS)
        self.assertEqual(committed.visible_items(), (skill,))
        self.assertEqual(committed.result()["mapping"][0]["epistemic"], "Unknown")

        # Reusing the exact candidate is rejected after either version changes.
        for field, new_value in (("operator_version", "op2"), ("policy_version", "p2")):
            with self.subTest(field=field):
                rejected = validate_for(replace(m, **{field: new_value}))
                self.assertIs(rejected.state, State.REJECTED)
                self.assertIs(rejected.verdict, Verdict.REJECT)
                self.assertEqual(rejected.visible_items(), ())

    def test_skill_audit_pass_does_not_identify_a_current_receipt(self):
        skill = item(tier=Tier.SKILL, guarantee=Guarantee.APPROXIMATE, rationale="trace:only")
        m = manifest(operation="skill-extraction")
        prior_job = validated(m=m, items=(skill,))
        prior = prior_job.commit(SNAP, prior_job.candidate.digest())
        self.assertIs(prior.state, State.COMMITTED)
        old_receipt = prior.result()["candidate_digest"]

        for change in ({"operator_version": "op2"}, {"policy_version": "p2"}):
            with self.subTest(change=change):
                fresh = validated(m=replace(m, **change), items=(skill,))
                receipt = fresh.candidate.digest()
                self.assertNotEqual(old_receipt, receipt)
                failed = fresh.commit(SNAP, old_receipt)
                committed = fresh.commit(SNAP, receipt)
                before, wrong, after = (j.result() for j in (fresh, failed, committed))

                # The receipt changes the publication outcome, not the earlier verdict.
                self.assertEqual((before["state"], wrong["state"], after["state"]),
                                 ("Validated", "Failed", "Committed"))
                self.assertEqual(tuple(r["verdict"] for r in (before, wrong, after)),
                                 ("pass", "pass", "pass"))
                self.assertIn("receipt", failed.reason)
                self.assertEqual((before["candidate_digest"], wrong["candidate_digest"],
                                  after["candidate_digest"]), (receipt, None, receipt))
                self.assertEqual(before["mapping"], after["mapping"])
                self.assertEqual(after["mapping"], prior.result()["mapping"])
                self.assertEqual(after["mapping"][0]["epistemic"], "Unknown")
                self.assertEqual(wrong["mapping"], [])
                self.assertEqual((fresh.visible_items(), failed.visible_items(),
                                  committed.visible_items()), ((), (), (skill,)))

    def test_retiring_raw_records_is_rejected(self):
        self.assertIs(validated(retires=("old-d1",)).state, State.VALIDATED)
        job = validated(retires=("r1",))
        self.assertIs(job.state, State.REJECTED)
        self.assertIn("raw", job.reason)


class StateMachineTests(unittest.TestCase):
    def test_happy_path_visibility_and_result(self):
        job = staged()
        self.assertEqual(job.visible_items(), ())
        job = job.validate(COST)
        self.assertIs(job.state, State.VALIDATED)
        self.assertEqual(job.visible_items(), ())  # Validated is not Committed
        job = job.commit(SNAP, job.candidate.digest())
        self.assertIs(job.state, State.COMMITTED)
        self.assertEqual(len(job.visible_items()), 1)
        self.assertEqual([s.value for s in job.history],
                         ["Proposed", "Running", "Staged", "Validated", "Committed"])
        out = job.result()
        self.assertEqual(out["cost"], {"steps": 11, "bytes": 11, "items": 1})
        self.assertEqual(out["diff"], {"added": ["d1"], "retired": []})
        self.assertEqual(out["mapping"][0]["sources"], ["r1", "r2"])
        self.assertEqual(out["verdict"], "pass")
        self.assertEqual(out["failure_log"], [])

    def test_illegal_transitions(self):
        m = manifest()
        cand = Candidate(m.digest(), (item(),))
        with self.assertRaisesRegex(ValueError, "illegal"):
            Job(m).stage(cand, Usage(1, 1, 1))  # Proposed -> Staged
        with self.assertRaisesRegex(ValueError, "illegal"):
            Job(m).start(BASE).commit(SNAP, cand.digest())  # Running -> Committed
        with self.assertRaisesRegex(ValueError, "illegal"):
            staged().commit(SNAP, cand.digest())  # Staged -> Committed skips validation
        done = validated().commit(SNAP, cand.digest())
        self.assertIs(done.state, State.COMMITTED)
        for step in (lambda j: j.cancel(), lambda j: j.fail("x"), lambda j: j.start(BASE)):
            with self.assertRaisesRegex(ValueError, "illegal"):
                step(done)
        self.assertEqual(TERMINAL, {State.COMMITTED, State.REJECTED, State.CANCELLED,
                                    State.BLOCKED, State.FAILED})
        for src, dsts in TRANSITIONS.items():
            self.assertNotIn(src, dsts)
            self.assertNotIn(State.PROPOSED, dsts)

    def test_approximate_operation_cannot_claim_exactness(self):
        m = manifest(operation="approximate-summary")
        for g in (Guarantee.LOSSLESS, Guarantee.EQUIVALENCE, Guarantee.REGENERABLE):
            self.assertIs(validated(m=m, items=(item(guarantee=g),)).state, State.REJECTED)
        ok = validated(m=m, items=(item(guarantee=Guarantee.APPROXIMATE),))
        self.assertIs(ok.state, State.VALIDATED)
        wrong_tier = validated(m=m, items=(item(guarantee=Guarantee.APPROXIMATE, tier=Tier.SKILL),))
        self.assertIs(wrong_tier.state, State.REJECTED)

    def test_budget_overflow_blocks_without_partial_candidate(self):
        m = manifest()
        cand = Candidate(m.digest(), (item(),))
        running = Job(m).start(BASE)
        for usage in (Usage(101, 1, 1), Usage(1, 1001, 1), Usage(1, 1, 11)):
            job = running.stage(cand, usage)
            self.assertIs(job.state, State.BLOCKED)
            self.assertIsNone(job.candidate)
            self.assertIs(job.verdict, Verdict.UNKNOWN)
            self.assertEqual(job.result()["verdict"], "unknown")
        many = Candidate(m.digest(), tuple(item(item_id="d%d" % i) for i in range(11)))
        self.assertIs(running.stage(many, Usage(1, 1, 1)).state, State.BLOCKED)

    def test_validation_cost_is_charged_against_the_budget(self):
        # Review P2-6: staging used 10 steps of 100; validation needing 91 more overflows.
        job = staged().validate(Usage(91, 0, 0))
        self.assertIs(job.state, State.BLOCKED)
        self.assertIs(job.verdict, Verdict.UNKNOWN)
        self.assertIsNone(job.candidate)
        self.assertEqual(job.spent, Usage(101, 10, 1))
        self.assertIs(staged().validate(Usage(90, 0, 0)).state, State.VALIDATED)
        with self.assertRaises(ValueError):
            staged().validate(BASE)

    def test_validation_at_schema_limit_checks_before_saturation(self):
        m = manifest(budget=Budget(INT_MAX, INT_MAX, 2))
        for field in ("steps", "bytes"):
            for delta in (-1, 0, 1):
                with self.subTest(field=field, delta=delta):
                    job = staged(m)
                    charge = INT_MAX + delta - getattr(job.spent, field)
                    cost = replace(Usage(0, 0, 0), **{field: charge})
                    result = job.validate(cost)
                    if delta <= 0:
                        self.assertIs(result.state, State.VALIDATED)
                        self.assertEqual(getattr(result.spent, field), INT_MAX + delta)
                    else:
                        self.assertIs(result.state, State.BLOCKED)
                        self.assertIs(result.verdict, Verdict.UNKNOWN)
                        self.assertIsNone(result.candidate)
                        self.assertEqual(result.result()["cost"][field], INT_MAX)
                        with self.assertRaises(ValueError):
                            result.commit(SNAP, job.candidate.digest())

    def test_cancelled_work_counts_towards_outer_retry_budget(self):
        # Logical clock only. Each attempt fits by itself; cancellation
        # does not return ticks or other charges to the caller's budget.
        outer = Budget(INT_MAX, 20, 2)
        start, cancel, finish = 0, 10, INT_MAX
        first = staged().cancel()
        self.assertEqual(first.spent, Usage(cancel - start, 10, 1))
        self.assertEqual(first.visible_items(), ())
        with self.assertRaises(ValueError):
            first.validate(COST)
        retry = Usage(finish - cancel, 10, 1)
        self.assertTrue(outer.admits(first.spent, retry))
        for field in ("steps", "bytes", "items"):
            late = replace(retry, **{field: getattr(retry, field) + 1})
            self.assertTrue(outer.admits(late))
            self.assertFalse(outer.admits(first.spent, late))

    def test_manifest_tampering_detected(self):
        m = manifest()
        cand = Candidate(replace(m, seed=1).digest(), (item(),))
        job = Job(m).start(BASE).stage(cand, Usage(1, 1, 1)).validate(COST)
        self.assertIs(job.state, State.REJECTED)
        self.assertIsNone(check_candidate(m, BASE, Candidate(m.digest(), (item(),))))

    def test_receipt_must_cover_candidate_content(self):
        # Review P2-2/P2-3: a receipt for the manifest or for other content fails the job.
        job = validated()
        other = Candidate(job.manifest.digest(), (item(rationale="other"),))
        for receipt in (job.manifest.digest(), other.digest(), "0" * 64):
            failed = job.commit(SNAP, receipt)
            self.assertIs(failed.state, State.FAILED)
            self.assertIn("receipt", failed.reason)
            self.assertEqual(failed.visible_items(), ())
            self.assertEqual(failed.result()["failure_log"][-1]["state"], "Failed")
            with self.assertRaisesRegex(ValueError, "illegal"):
                failed.commit(SNAP, job.candidate.digest())
        self.assertIs(job.fail("publisher crashed").state, State.FAILED)

    def test_candidate_digest_binds_content(self):
        m = manifest()
        a = Candidate(m.digest(), (item(),))
        self.assertEqual(a.digest(), Candidate(m.digest(), (item(),)).digest())
        for b in (Candidate(m.digest(), (item(sources=("r2", "r1")),)),
                  Candidate(m.digest(), (item(epistemic="Probabilistic"),)),
                  Candidate(m.digest(), (item(),), ("old",)),
                  Candidate(replace(m, seed=1).digest(), (item(),))):
            self.assertNotEqual(a.digest(), b.digest())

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

    def test_hand_built_jobs_cannot_bypass_checks(self):
        # Review P2-4: forged Validated/Committed jobs are re-checked at construction.
        m = manifest()
        path = (State.PROPOSED, State.RUNNING, State.STAGED, State.VALIDATED, State.COMMITTED)
        good = Candidate(m.digest(), (item(),))
        ok = Job(m, State.COMMITTED, good, history=path, base=BASE,
                 spent=Usage(1, 1, 1), verdict=Verdict.PASS)
        self.assertEqual(len(ok.visible_items()), 1)
        bad = (Candidate(m.digest(), (item(sources=("r9",)),)),
               Candidate(replace(m, seed=1).digest(), (item(),)),
               Candidate(m.digest(), (item(guarantee=Guarantee.APPROXIMATE, tier=Tier.SKILL),)))
        for cand in bad:
            for state, hist in ((State.VALIDATED, path[:4]), (State.COMMITTED, path)):
                with self.assertRaises(ValueError, msg=(cand, state)):
                    Job(m, state, cand, history=hist, base=BASE,
                        spent=Usage(1, 1, 1), verdict=Verdict.PASS)
        for kw in (dict(base=None), dict(verdict=None), dict(verdict=Verdict.UNKNOWN),
                   dict(spent=Usage(10**6, 0, 0)), dict(base=BaseSnapshot.of({"r1"}, 7))):
            args = dict(history=path, base=BASE, spent=Usage(1, 1, 1), verdict=Verdict.PASS)
            args.update(kw)
            with self.assertRaises(ValueError, msg=kw):
                Job(m, State.COMMITTED, good, **args)
        with self.assertRaises(ValueError):
            Job(m, base=BASE)  # Proposed has no pinned base

    def test_moved_base_blocks_commit(self):
        job = validated()
        moved = job.commit("c" * 64, job.candidate.digest())
        self.assertIs(moved.state, State.BLOCKED)
        self.assertEqual(moved.visible_items(), ())

    def test_cancel_and_fail(self):
        self.assertIs(Job(manifest()).cancel().state, State.CANCELLED)
        self.assertIs(staged().fail("crash").state, State.FAILED)
        self.assertIs(validated().cancel().state, State.CANCELLED)
        with self.assertRaisesRegex(ValueError, "illegal"):
            Job(manifest()).fail("x")  # nothing ran yet
        with self.assertRaises(ValueError):
            staged().fail("")


if __name__ == "__main__":
    unittest.main()
