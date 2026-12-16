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
