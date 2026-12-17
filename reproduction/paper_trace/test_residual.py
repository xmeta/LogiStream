import copy
import json
import subprocess
import sys
import unittest

from . import audit_residual as ar


class ResidualTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = ar.repo_root()
        from .audit_paper import probe_fixed_root
        if probe_fixed_root(root) != "FIXED":
            raise unittest.SkipTest("fixed inputs only")
        cls.base = ar.Audit(*ar.pinned_input_bytes(root), ar.package_json("audit_manifest.json"))
        cls.data = ar.payload()
        cls.r = ar.Residual(cls.base, cls.data)

    def test_location_sets_and_stable_cli(self):
        cmd = [sys.executable, "-B", "-E", "-m", ar.__name__]
        first = subprocess.check_output(cmd)
        self.assertEqual(first, subprocess.check_output(cmd))
        a = json.loads(first)
        self.assertEqual([a[k] for k in ("theory_locations", "non_table_lines", "tables", "cells")],
                         [324, 376, 52, 1476])
        self.assertEqual(subprocess.run(cmd + ["--require-accepted"], capture_output=True).returncode, 3)

    def test_distinct_anchors_not_proof(self):
        for k in ("L470-C99-121", "L470-C121-153", "L692-C92-116"):
            v = self.r.lookup(int(k.split("-")[0][1:]), key=k)["residual"]
            self.assertEqual(v[2], "ATOM")
            self.assertIsNone(v[3])
        self.assertEqual(self.r.lookup(694, key="L694-C0-27")["residual"][3],
                         ["ATOMS", "L694-C0-77"])
        self.assertEqual([c[:2] for c in self.r.clauses[484][0] if c[2]=="ATOM"],
                         [[98, 127], [187, 214]])

    def test_table_sources_and_lookups(self):
        def cell(n,c):
            return self.r.lookup(n,c)["residual"]
        self.assertNotEqual(cell(1558,8)["selector"], cell(1560,8)["selector"])
        self.assertNotEqual(cell(1558,8)["reason"], cell(1558,9)["reason"])
        self.assertEqual(cell(1509,5)["registered_evidence"], "E-ROWS")
        self.assertIsNone(cell(1216,2)["table"]["source"]["execution_commit"])
        self.assertIsNone(cell(1216,3)["registered_evidence"])
        for c in range(2, 7):
            missing = cell(1099,c)
            self.assertEqual(missing["status"], "EXPLICIT_NO_MEASUREMENT")
            self.assertIn("no test field", missing["reason"])
            self.assertNotIn("test.", missing["reason"])
            self.assertIsNone(missing["registered_evidence"])
        self.assertNotEqual(cell(1094,2)["status"], "EXPLICIT_NO_MEASUREMENT")
        self.assertNotEqual(cell(1668,2)["reason"], cell(1670,2)["reason"])
        for n,c,msg in ((1558,10,"COLUMN_RANGE"), (1556,8,"COLUMN_RANGE"), (1900,1,"LINE_RANGE")):
            with self.assertRaisesRegex(ValueError,msg):
                cell(n,c)

    def test_cell_meaning_and_evidence_are_independent(self):
        def cell(n, c):
            return self.r.lookup(n, c)["residual"]
        for n in range(68, 74):
            v = cell(n, 2)
            self.assertEqual((v["role"], v["evidence_state"]), (
                "COMPARISON_BACKGROUND",
                "CITATION_CONTEXT_ONLY" if n == 72 else "BACKGROUND_NOT_VERIFIED"))
            self.assertEqual(cell(n, 3)["role"], "COMPARISON_ROLE")
        for n in range(90, 97):
            self.assertEqual(cell(n, 2)["evidence_state"], "CITATION_CONTEXT_ONLY")
            self.assertEqual(cell(n, 3)["role"], "RESEARCH_DESIGN_OR_HYPOTHESIS")
        self.assertEqual(cell(1721, 2)["role"], "FALSIFICATION_CONDITION")
        self.assertEqual(cell(1723, 3)["role"], "NEXT_POLICY")
        for n, c, roles in ((1721, 3, ["HISTORICAL_REPORT", "NEXT_POLICY"]),
                            (1722, 2, ["FALSIFICATION_CONDITION","HISTORICAL_REPORT","HISTORICAL_REPORT"])):
            v = cell(n,c)
            self.assertEqual(v["evidence_state"], "SEE_COMPONENTS")
            self.assertEqual([a["role"] for a in v["components"]], roles)
            self.assertIsNone(v["registered_evidence"])
            self.assertTrue(all(a["evidence_state"] == "REPORTED_EXECUTION_UNVERIFIED"
                                for a in v["components"] if a["role"] == "HISTORICAL_REPORT"))
        self.assertEqual(cell(1558, 8)["registered_evidence"], "E-VROWS")
        self.assertEqual(cell(1099, 3)["evidence_state"], "EXPLICIT_NO_MEASUREMENT")

    def test_grounding_rejects_same_status_substitution(self):
        def obtain(n,c):
            return copy.deepcopy(self.r.lookup(n,c)["residual"])
        def validate(n,c,result):
            ar.validate_cell_grounding(n,c,ar.split_cells(self.base.lines[n-1])[c-1],result)
        source = obtain(1722,2)
        self.assertEqual([p["source"]["span"] for p in source["components"]], [[0,22],[22,34],[35,51]])
        for order in ([0,1,1],[0,2,1]):
            result = obtain(1722,2)
            result["components"] = [result["components"][ix] for ix in order]
            with self.assertRaisesRegex(ValueError,"COMPONENT_ORDER_OR_SCOPE"):
                validate(1722,2,result)
        for to, original in ((2,1),(1,2)):
            result = obtain(1722,2)
            result["components"][to]["scope"] = result["components"][original]["scope"]
            with self.assertRaisesRegex(ValueError,"COMPONENT_ORDER_OR_SCOPE"):
                validate(1722,2,result)
        other = obtain(1721,3)
        self.assertEqual(other["components"][0]["excluded_evidence_ids"], ["E-ROLE"])
        other["components"][0]["evidence_id"] = "E-ROLE"
        with self.assertRaisesRegex(ValueError,"COMPONENT_EVIDENCE_PROMOTION"):
            validate(1721,3,other)
        for line,col in ((68,2),(72,3),(90,2),(96,2)):
            result = obtain(line,col)
            result["citation_numbers"] = obtain(72,2)["citation_numbers"]
            with self.assertRaisesRegex(ValueError,"CITATION_CELL_MISMATCH"):
                validate(line,col,result)
        self.assertEqual(obtain(72,2)["citation_numbers"], [53,54])
        self.assertEqual(obtain(90,2)["citation_numbers"], [2,3,4,5,8])

    def test_section_bounds_and_typed_paper_claims(self):
        links = lambda n: {x["line"]:x["role"] for x in self.r.lookup(n)["reference_roles"]}
        self.assertEqual(links(983), {985:"STUDY_SETUP",995:"HISTORICAL_REPORT"})
        self.assertEqual(set(links(1076)), {1090,1101,1103})
        self.assertEqual(links(1122)[1124], "STUDY_DESIGN")
        self.assertEqual(links(1122)[1147], "SEPARATE_AUDIT_REPORT")
        self.assertEqual(links(1152)[1176], "A_HISTORICAL_REPORT")
        self.assertEqual(links(1152)[1192], "B_HISTORICAL_REPORT")
        self.assertEqual(links(1680)[1684], "PROVISIONAL_CRITERION")
        self.assertNotIn(122, links(120))
        self.assertEqual(self.r.lookup(118)["residual"]["line"][:2], ["PART", [120, 151]])
        self.assertEqual(links(124)[124], "FIGURE_DESIGN")
        for head, wrong in ((983,999),(1076,1116),(120,122)):
            with self.assertRaisesRegex(ValueError,"LINE_REFERENCE_SCOPE"):
                ar.scoped_line_links(self.base.lines,head,[[wrong,"HISTORICAL_REPORT"]])
        v = self.r.lookup(551,key="L551-C70-88")
        self.assertIsNone(v["residual"][3])
        self.assertEqual(v["reference_roles"][0]["role"], "THEORY_CONTEXT_NOT_IMPLEMENTATION")
        for n,k,phrase in ((306,"L306-C0-38","非有界の断定ではない"),(585,"L585-C13-80","初期q0")):
            self.assertIn(phrase,self.r.lookup(n,key=k)["residual"][4])
        for n,k in ((206,"L206-C62-90"),(306,"L306-C90-143")):
            self.assertIn("ATTRIBUTION_NOT_ATTESTED",[x["role"] for x in self.r.lookup(n,key=k)["reference_roles"]])

    def test_rejects_mutations(self):
        def duplicate(j):
            j["theory"].append(j["theory"][0])
        def missing(j):
            j["tables"].pop()
        def wrong_parent(j):
            row = next(r for r in j["theory"] if r[3]=="NOT_STANDALONE")
            row[4] = ["THEORY_ATOM", row[0]]
        def wrong_evidence(j):
            t = next(t for t in j["tables"] if t[0]==1507)
            t[2][0][3][4][2] = "E-ENVO"
        for change, msg in ((duplicate,"DUPLICATE_THEORY"), (missing,"TABLE_SET"),
                            (wrong_parent,"THEORY_PARENT"), (wrong_evidence,"CELL_EVIDENCE")):
            data = copy.deepcopy(self.data)
            change(data)
            with self.assertRaisesRegex(ValueError,msg):
                ar.Residual(self.base, data)

    def test_wrong_paper_or_registry(self):
        paper, registry = ar.pinned_input_bytes(ar.repo_root())
        manifest = ar.package_json("audit_manifest.json")
        for p,r,msg in ((paper+b" ",registry,"PAPER_BLOB"), (paper,registry+b" ","REGISTRY_BLOB")):
            with self.assertRaisesRegex(ValueError,msg):
                ar.Audit(p,r,manifest)
