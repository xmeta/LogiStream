from dataclasses import replace
import unittest
from unittest.mock import patch
from logistream.core import amc
from reproduction import skill_heldout_applicability_dev as d
from reproduction.skill_heldout_counts_dev import assess_with_counts


def fixture():
    ids=("raw-t0","raw-t1")
    base=amc.BaseSnapshot.of(ids,2)
    manifest=amc.JobManifest(job_id="r04-counter-fixture",snapshot_id=base.snapshot_id,
        source_watermark=base.watermark,policy_version="fixture-p1",operator_version="fixture-o1",
        operation="skill-extraction",trigger="failure",seed=0,
        budget=amc.Budget(max_steps=8,max_bytes=1024,max_items=2))
    item=amc.DerivedItem("bounded-counter-skill",amc.Tier.SKILL,ids,amc.Guarantee.APPROXIMATE,"source-traces-only")
    cand=amc.Candidate(manifest.digest(),(item,))
    staged=amc.Job(manifest).start(base).stage(cand,amc.Usage(1,1,1)).validate(amc.Usage(1,1,0))
    job=staged.commit(base.snapshot_id,cand.digest())
    cases=tuple(d.Case(*v) for v in (
        ("t-again","raw-t0","bounded-counter",0,3,1),
        ("t-relabeled","relabeled","bounded-counter",1,3,2),
        ("h-correct","raw-h0","bounded-counter",2,3,3),
        ("h-wrong","raw-h1","bounded-counter",2,4,3),
        ("h-not-observed","raw-h2","bounded-counter",0,4,1),
        ("h-inapplicable","raw-h3","bounded-counter",3,3,None),
        ("h-other-receipt","raw-x0","bounded-counter",2,3,3),
        ("h-op-mismatch","raw-x1","bounded-counter",2,4,3),
        ("excluded","raw-x2","bounded-counter",2,4,3),
    ))
    config=d.Frozen(cand.digest(),item.item_id,"fixed-analysis",d.CONTRACT,d.VERIFIER,
        (("raw-t0","origin-a"),("raw-t1","origin-a"),("relabeled","origin-a"),
         ("raw-h0","origin-b"),("raw-h1","origin-b"),("raw-h2","origin-b"),("raw-h3","origin-b"),
         ("raw-x0","origin-c"),("raw-x1","origin-c"),("raw-x2","origin-c")),
        cases,tuple(c.slot for c in cases[2:-1]))
    return staged,job,config


def receipt(job,config,index,value,op=d.OPERATION):
    case=config.cases[index]
    return d.Observation(d.cohort_key(job,config),config.package,config.item,config.analysis,
        config.contract,config.verifier,case.slot,case.source,dict(config.groups)[case.source],
        case.family,case.n,case.limit,op,value)


class Heldout(unittest.TestCase):
    def setUp(self):
        self.staged,self.job,self.plan=fixture()
        self.good=receipt(self.job,self.plan,2,3)

    def test_actual_amc_and_frozen_cohort(self):
        before=self.job.result()
        copied=replace(self.good,slot="h-other-receipt")
        claimed_new_group=replace(receipt(self.job,self.plan,1,2),group="origin-new")
        observed=(receipt(self.job,self.plan,0,1),claimed_new_group,self.good,
            receipt(self.job,self.plan,3,2),receipt(self.job,self.plan,5,3),copied,
            receipt(self.job,self.plan,7,3,"other operation"),receipt(self.job,self.plan,8,3))
        answer=d.assess(self.job,self.plan,observed)
        self.assertEqual(tuple(s for _,s in answer.rows),
            ("UNKNOWN_TRAINING_FAMILY","UNKNOWN_TRAINING_FAMILY","QUALIFIED_LOCAL_CASE",
             "FAIL_POSTCONDITION","UNKNOWN_NOT_OBSERVED","NOT_APPLICABLE","UNKNOWN_EVIDENCE_BINDING",
             "OBSERVED_OPERATION_MISMATCH","UNKNOWN_NOT_HELDOUT"))
        self.assertEqual(answer.comparisons,2)
        self.assertEqual(self.job.result(),before)
        self.assertEqual(self.job.visible_items()[0].epistemic,"Unknown")
        self.assertEqual(self.staged.visible_items(),())
        with self.assertRaises(ValueError):
            d.assess(self.staged,self.plan,())

    def test_exact_typed_evidence_and_duplicate_denominator(self):
        for bad in (replace(self.good,value=True),replace(self.good,n=2.0),replace(self.good,limit=False)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                d.assess(self.job,self.plan,(bad,))
        with self.assertRaises(ValueError):
            d.assess(self.job,self.plan,(self.good,self.good))
        with self.assertRaises(ValueError):
            d.assess(self.job,self.plan,(replace(self.good,slot="unknown-slot"),))

    def test_wrong_scope_and_wrong_verifier_observed_not_success(self):
        for bad in (replace(self.good,verifier="other"),replace(self.good,analysis="foreign"),
                    replace(self.good,package="0"*64),replace(self.good,contract="different"),
                    replace(self.good,group="origin-c"),replace(self.good,limit=4),
                    replace(self.good,source="raw-x0"),replace(self.good,item="different")):
            with self.subTest(bad=bad):
                result=d.assess(self.job,self.plan,(bad,))
                self.assertEqual(dict(result.rows)["h-correct"],"UNKNOWN_EVIDENCE_BINDING")
                self.assertEqual((len(result.rows),result.comparisons),(9,0))
        new=replace(self.plan,analysis="new-analysis")
        res=d.assess(self.job,new,(self.good,))
        self.assertEqual(dict(res.rows)["h-correct"],"UNKNOWN_EVIDENCE_BINDING")
        self.assertEqual(len(res.rows),9)

    def test_frozen_groups_and_label_enforced(self):
        variants=(
            replace(self.plan,groups=self.plan.groups[1:]),
            replace(self.plan,heldout=self.plan.heldout+("t-relabeled",)),
            replace(self.plan,cases=self.plan.cases[:2]+(replace(self.plan.cases[2],expected=2),)+self.plan.cases[3:]),
            replace(self.plan,package="0"*64),
        )
        for bad in variants:
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                d.assess(self.job,bad,())


class HeldoutCountsTests(unittest.TestCase):
    def test_count_fixed_plan_and_keep_original_result(self):
        _, job, plan = fixture()
        before = job.result()
        base, missing, out_of_scope = (plan.cases[i] for i in (2, 4, 5))
        cases = (base, replace(base, slot="same-content"),
                 replace(base, slot="different-limit", limit=4), missing, out_of_scope)
        plan = replace(plan, cases=cases, heldout=tuple(c.slot for c in cases))
        observed = tuple(receipt(job, plan, i, v) for i, v in enumerate((3, 3, 2)))
        expected = d.assess(job, plan, observed)
        with patch.object(d, "assess", wraps=d.assess) as called:
            actual, counts = assess_with_counts(job, plan, observed)
            called.assert_called_once_with(job, plan, observed)
        self.assertEqual(actual, expected)
        self.assertEqual(counts, {
            "planned_slots": 5, "compared_slots": 3,
            "planned_declared_units": 4, "compared_declared_units": 2,
            "slot_status_counts": {"QUALIFIED_LOCAL_CASE": 2, "FAIL_POSTCONDITION": 1,
                                   "UNKNOWN_NOT_OBSERVED": 1, "NOT_APPLICABLE": 1},
        })
        self.assertEqual(job.result(), before)

    def test_same_slot_old_cohort_observation_is_not_compared(self):
        _, job, plan = fixture()
        case = plan.cases[2]
        old = replace(plan, cases=(case,), heldout=(case.slot,))
        new = replace(old, cases=(replace(case, limit=4),))
        observed = (receipt(job, old, 0, 3),)
        self.assertEqual(d.assess(job, old, observed).comparisons, 1)
        expected = d.assess(job, new, observed)
        actual, counts = assess_with_counts(job, new, observed)
        self.assertEqual(actual, expected)
        self.assertEqual(actual.rows, ((case.slot, "UNKNOWN_EVIDENCE_BINDING"),))
        self.assertEqual(counts, {
            "planned_slots": 1, "compared_slots": 0,
            "planned_declared_units": 1, "compared_declared_units": 0,
            "slot_status_counts": {"UNKNOWN_EVIDENCE_BINDING": 1},
        })


if __name__=="__main__":
    unittest.main()
