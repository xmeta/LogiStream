"""Offline regression suite. Discovery can run without a project checkout."""
import copy
import json
import os
from pathlib import Path
import sys
import unittest

from reproduction.paper_trace.audit_paper import Audit, InvalidAudit, PUBLIC, scoped_claim, package_json, pinned_input_bytes, repo_root, probe_fixed_root
from reproduction.paper_trace.audit_atoms import normalize_ref, verify_coords, load_atoms
from reproduction.paper_trace.audit_scope import normalized_sha

HERE=Path(__file__).resolve().parent
ROOT=repo_root()

def keys_of(node):
    if isinstance(node,dict):
        return set(node)|set().union(*(keys_of(x) for x in node.values()))
    if isinstance(node,list):
        return set().union(*(keys_of(x) for x in node))
    return set()

class PureConstraints(unittest.TestCase):
    def test_ref_without_binding_and_malformed(self):
        import tempfile
        from reproduction.paper_trace.inputs import LIMITS, SourceInputError, read_fixed
        with tempfile.TemporaryDirectory() as scratch:
            root=Path(scratch)
            target=root/"audit_manifest.json"
            with self.assertRaisesRegex(SourceInputError,"INPUT_NOT_ALLOWLISTED"):
                read_fixed(root,"../audit_manifest.json")
            target.mkdir()
            with self.assertRaisesRegex(SourceInputError,"INPUT_SYMLINK_OR_NONREGULAR"):
                read_fixed(root,"audit_manifest.json")
            target.rmdir()
            child=root/"ordinary";child.write_bytes(b"untrusted fake content")
            try:
                target.symlink_to(child)
            except (NotImplementedError,OSError):
                pass  # A platform that cannot create a symlink still exercises other policy checks.
            else:
                with self.assertRaisesRegex(SourceInputError,"INPUT_SYMLINK_OR_NONREGULAR"):
                    read_fixed(root,"audit_manifest.json")
                target.unlink()
                real=root/"outside-path-name"
                real.mkdir()
                (real/"LogiStream_Paper_v02_ja.md").write_bytes(b"not a public fixture")
                (root/"docs").symlink_to(real,target_is_directory=True)
                with self.assertRaisesRegex(SourceInputError,"INPUT_NOT_READABLE_OR_UNSAFE|INPUT_SYMLINK_OR_NONREGULAR"):
                    read_fixed(root,"docs/LogiStream_Paper_v02_ja.md")
            with target.open("wb") as f:
                f.truncate(LIMITS["audit_manifest.json"]+1)
            with self.assertRaisesRegex(SourceInputError,"INPUT_TOO_LARGE"):
                read_fixed(root,"audit_manifest.json")
        for bad in ("E-TRUTH","REGISTERED_REPORT:E-TRUTH:E-INPUT",
                    {"type":"REGISTERED_REPORT","id":"LS-ROLE"},"saved:../../results",
                    {"type":"BLOB","id":"0"*40,"run":"fake"}):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                normalize_ref(bad)
        self.assertEqual(normalize_ref("saved:subspace_results"),{"type":"SAVED","id":"subspace_results"})
        self.assertEqual(normalize_ref("HISTORICAL_PROPOSITION:P-19")["type"],"HISTORICAL_PROPOSITION")

    def test_same_key_and_same_span_conflicts(self):
        x={"key":"L1-C0-2","line":1,"span":[0,2],"column":None,"status":"PLAN_ONLY","ref":None,"reason":"Plan"}
        with self.assertRaisesRegex(ValueError,"ATOM_KEY_CONFLICT"):
            verify_coords([x,dict(x,span=[2,5])])
        with self.assertRaisesRegex(ValueError,"ATOM_COORDINATE_CONFLICT"):
            verify_coords([x,dict(x,key="Different",reason="Accepted")])
        self.assertEqual(len(verify_coords([x,dict(x,key="Same") ])),2)

class PinnedSourceChecks(unittest.TestCase):
    def setUp(self):
        self.p,self.r=pinned_input_bytes(ROOT)
        self.m=package_json("audit_manifest.json")
        self.a=Audit(self.p,self.r,self.m)

    def test_summary_limited(self):
        s=self.a.summary()
        self.assertEqual((s["registry_anchors"],s["tables"],s["table_cells"],s["historical_propositions"]),(33,52,1476,19))
        self.assertEqual(s["scientific_acceptance"],"NOT_ESTABLISHED")
        self.assertEqual(s["individual_coverage"],"PARTIAL; semantic atom denominator undetermined")

    def test_source_and_projection_pin_fail_closed(self):
        with self.assertRaisesRegex(InvalidAudit,"PAPER_BLOB"): Audit(self.p+b"\n",self.r,self.m)
        with self.assertRaisesRegex(InvalidAudit,"REGISTRY_BLOB"): Audit(self.p,self.r+b"\n",self.m)
        for field,mut in [("reason","全体受入"),("line",12),("reports",["E-TRUTH"]),("execution",{"kind":"UNRECORDED"})]:
            q=copy.deepcopy(self.m);q["items"][0][field]=mut
            with self.subTest(field=field),self.assertRaisesRegex(InvalidAudit,"PUBLIC_PROJECTION_DRIFT"):
                Audit(self.p,self.r,q)

    def test_no_raw_or_origin_keys(self):
        forbidden={"raw","values","source_excerpt","expected_tokens","statement","table_values","heading"}
        routes=[self.a.lookup(1099,3),self.a.lookup(82),self.a.lookup(84,atom="L84-C187-255"),
                self.a.lookup(1411,atom="L1411-C58-120"),scoped_claim(self.a,"LS-VROWS",PUBLIC)]
        for r in routes:
            self.assertFalse(keys_of(r)&forbidden)
        self.assertTrue(all(k.startswith("L") for k in self.a.atoms))
        self.assertTrue(all(k.startswith("L") for k in self.a.atom_payload["links"]))

    def test_l84_and_legacy_saved_do_not_expose_run(self):
        d=self.a.lookup(84,atom="L84-C187-255")["atom_scope"]["matched"]["source_role"]
        self.assertEqual((d["input_items"],d["downstream_queries"]),(448,576))
        self.assertTrue(d["url"].endswith("#L44-L47"))
        self.assertNotIn("artifact_bindings",d)
        b=self.a.lookup(1328,atom="L1328-C177-218")["atom_scope"]
        self.assertEqual(b["matched"]["source_role"]["fields_count"],954001)
        self.assertIsNone(b["matched"]["source_role"]["execution_commit"])
        self.assertNotIn("E-TRUTH",json.dumps(b))

    def test_exact_report_and_later_pr_scope(self):
        d=scoped_claim(self.a,"LS-VROWS",PUBLIC)["bound_reports"][0]
        self.assertEqual([x["path"] for x in d["artifact_registrations"]],["results/versioned-rows-v1.json"])
        a=scoped_claim(self.a,"LS-DELTA",PUBLIC)["bound_reports"][0]
        self.assertEqual([x["path"] for x in a["artifact_registrations"]],["results/release-delta-v1.json"])
        w=self.a.lookup(369,atom="L369-C109-216")["atom_scope"]["matched"]["source_role"]
        short=self.a.lookup(1494,atom="L1494-C210-238")["atom_scope"]["matched"]["source_role"]
        self.assertEqual(short["role"],"REPORT_ONLY")
        self.assertEqual([u.rsplit("#L",1)[1] for u in short["report_line_links"]],["18","60"])
        self.assertNotIn("artifact_bindings",short)
        followup=self.a.lookup(84,atom="L84-C187-255")["atom_scope"]["matched"]
        self.assertIn("192件",followup["reason"])
        self.assertIn("それぞれ64件",followup["reason"])
        self.assertIn("新規独立正例は含まない",followup["reason"])
        self.assertEqual(w["role"],"POSTDATED_CONTEXT_ONLY")
        self.assertFalse(w["baseline_atom_verdict_changed"])

    def test_technical_positions_and_strict_unknown(self):
        for n in (22,38,140,754,786,834,840,871):
            self.assertEqual(self.a.lookup(n)["atom_scope"]["status"],"CHOOSE_EXACT_ATOM")
        self.assertEqual(self.a.lookup(1474)["atom_scope"]["status"],"POINTER_ONLY")
        self.assertEqual(self.a.lookup(1616,atom="L1616-C257-289")["atom_scope"]["status"],"POINTER_ONLY")
        self.assertEqual(self.a.lookup(1411,atom="unknown")["atom_scope"]["status"],"UNMAPPED_ATOM")
        with self.assertRaisesRegex(ValueError,"QUERY_ATOM_SCOPE"):
            self.a.lookup(1410,atom="L1411-C58-120")
        with self.assertRaisesRegex(ValueError,"COLUMN_RANGE"):
            self.a.lookup(1411,column=2)

    def test_independent_adjacent_dispositions(self):
        r=lambda n,k:self.a.lookup(n,atom=k)["atom_scope"]
        self.assertEqual(r(694,"L694-C0-77")["status"],"DEFINITION_NOT_INDEPENDENTLY_CHECKED")
        self.assertEqual(r(694,"L694-C228-261")["status"],"LIMIT_ONLY")
        self.assertEqual(r(1620,"L1620-C0-21")["status"],"HISTORICAL_PAPER_REPORT")
        self.assertEqual(r(1620,"L1620-C21-51")["status"],"PLAN_NOT_EXECUTED")
        repair=r(1328,"L1328-C125-166")
        self.assertEqual(repair["status"],"HISTORICAL_REPORT_FIX_AND_RUN_UNIDENTIFIED")
        self.assertEqual(repair["matched"]["source_role"]["role"],"PAPER_POINTER_NOT_EXECUTION")
        self.assertIsNone(repair["matched"]["source_role"]["execution_commit"])
        self.assertNotIn("record",repair["matched"]["source_role"])

    def test_overlay_free_text_does_not_override_approved_scope(self):
        q=copy.deepcopy(self.a.atom_payload)
        x=next(r for r in q["records"] if r[0]=="L1411-C58-120")
        x[4]="ACCEPTED"
        with self.assertRaisesRegex(ValueError,"ATOM_FROZEN_RECORD_DRIFT"):
            load_atoms(self.a,q,normalized_sha)

def load_tests(loader, standard_tests, pattern):
    state=probe_fixed_root(ROOT)
    if state=="FIXED":
        return standard_tests

    def requires_pinned_source():
        raise AssertionError(f"FIXED_AUDIT_INPUT_REQUIRED:{state}")

    return unittest.TestSuite([unittest.FunctionTestCase(requires_pinned_source)])


if __name__=="__main__":
    unittest.main()
