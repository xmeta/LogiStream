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

    def test_adjacent_plan_conditions_keep_their_own_meaning(self):
        cases = (
            (1654, "L1654-C0-43", "規則テンプレート", "L1654-C43-66", "テストの正解IR"),
            (1654, "L1654-C66-146", "人手確認IR", "L1654-C146-179", "別計上"),
            (1672, "L1672-C0-74", "熟達度", "L1672-C74-100", "除外"),
            (1672, "L1672-C100-158", "非劣性と費用改善", "L1672-C158-194", "確認できない"),
            (1682, "L1682-C45-110", "10,000回", "L1682-C110-144", "事後ルール変更"),
            (1710, "L1710-C4-41", "1軸で厳密", "L1710-C41-67", "適格性"),
        )
        for n, a, ta, b, tb in cases:
            with self.subTest(a=a, b=b):
                left = self.a.lookup(n, atom=a)["atom_scope"]["matched"]
                right = self.a.lookup(n, atom=b)["atom_scope"]["matched"]
                self.assertIn(ta, left["reason"])
                self.assertIn(tb, right["reason"])
                self.assertNotIn(ta, right["reason"])
                self.assertNotIn(tb, left["reason"])
                mutated = copy.deepcopy(self.a.atom_payload)
                rows = {r[0]: r for r in mutated["records"]}
                rows[a][6], rows[b][6] = rows[b][6], rows[a][6]
                with self.assertRaisesRegex(ValueError, "ATOM_FROZEN_RECORD_DRIFT"):
                    load_atoms(self.a, mutated, normalized_sha)
        for n, k, phrase in (
            (1624, "L1624-C22-98", "状態容量"),
            (1640, "L1640-C60-118", "同じ証明検査器"),
            (1663, "L1663-C146-178", "判定閾値"),
            (1676, "L1676-C0-64", "125M級以上"),
            (1682, "L1682-C0-45", "最低5シード"),
            (1699, "L1699-C174-256", "別の失敗分類"),
            (1699, "L1699-C256-284", "実コンパイラ"),
            (1703, "L1703-LINE", "同一の定義"),
            (1710, "L1710-C67-126", "非支配を確定"),
        ):
            with self.subTest(atom=k):
                self.assertIn(phrase, self.a.lookup(n, atom=k)["atom_scope"]["matched"]["reason"])

    def test_scope_boundaries_are_not_following_paragraphs(self):
        pairs = (
            (1714, "L1714-C107-177", "通常DB", "L1714-C177-216", "強制採用"),
            (1733, "L1733-C0-35", "正しい意味IR", "L1733-C35-74", "有限精度"),
            (1733, "L1733-C74-110", "分布の仮定", "L1733-C110-142", "既定採用"),
            (1863, "L1863-C378-464", "evidence_pilot_results.json", "L1863-C464-508", "6,000"),
            (98, "L98-C0-126", "固定境界", "L98-C222-333", "経路選択"),
            (752, "L752-C119-146", "観測事実の確率", "L752-C146-212", "自動昇格"),
        )
        for n, a, ta, b, tb in pairs:
            with self.subTest(a=a, b=b):
                left = self.a.lookup(n, atom=a)["atom_scope"]["matched"]
                right = self.a.lookup(n, atom=b)["atom_scope"]["matched"]
                self.assertIn(ta, left["reason"])
                self.assertIn(tb, right["reason"])
                self.assertNotIn(ta, right["reason"])
                self.assertNotIn(tb, left["reason"])
                mutated = copy.deepcopy(self.a.atom_payload)
                rows = {r[0]: r for r in mutated["records"]}
                rows[a][6], rows[b][6] = rows[b][6], rows[a][6]
                with self.assertRaisesRegex(ValueError, "ATOM_FROZEN_RECORD_DRIFT"):
                    load_atoms(self.a, mutated, normalized_sha)
        # The independent anchors below are read from the pinned source, not the catalogue.
        for key, cue in (
            ("L1654-C0-43", "グラフ構造"), ("L1654-C66-146", "人手確認IR"),
            ("L1672-C0-74", "熟達度"), ("L1672-C100-158", "非劣性"),
            ("L1682-C45-110", "Holm"), ("L1710-C4-41", "支配"),
            ("L1714-C107-177", "通常DB"), ("L1733-C0-35", "検査器"),
            ("L1733-C74-110", "分布仮定"), ("L1863-C378-464", "evidence_pilot_results.json"),
            ("L694-C77-154", "H,V,x"), ("L694-C154-228", "回答率"),
            ("L694-C261-282", "校正標本"), ("L867-C0-70", "独立監査"),
        ):
            with self.subTest(source_atom=key):
                n, coordinates = key[1:].split("-C")
                a, b = map(int, coordinates.split("-"))
                excerpt = self.a.lines[int(n)-1].strip()[a:b]
                self.assertIn(cue, excerpt)
                atom = self.a.atoms[key]
                self.assertEqual((atom["line"], atom["span"]), (int(n), [a, b]))
        for n, key, part in (
            (22, "L22-C0-242", "型付き意味コンパイル"),
            (75, "L75-C0-175", "唯一性や性能優位を示さない"),
            (84, "L84-C187-255", "意味グラフと端末は共通"),
            (369, "L369-C51-109", "特異値を増やし"),
            (694, "L694-C77-154", "正解yを渡さず"),
            (694, "L694-C154-228", "条件付き誤り率"),
            (694, "L694-C261-282", "校正標本"),
            (843, "L843-C0-65", "トークン当たり"),
            (867, "L867-C0-70", "独立監査していない"),
            (1029, "L1029-C74-118", "ゼロ予測を超えない"),
            (1046, "L1046-C227-303", "2.26e−14"),
            (1074, "L1074-C66-109", "全資源軸での支配を結論しない"),
            (1103, "L1103-C0-98", "ゼロでなく未定義"),
            (1124, "L1124-C281-363", "otherは不適格"),
            (1418, "L1418-C94-135", "因果証明ではない"),
            (1737, "L1737-C139-199", "これらの比較は未了"),
        ):
            with self.subTest(atom=key):
                self.assertIn(part, self.a.lookup(n, atom=key)["atom_scope"]["matched"]["reason"])

    def test_column_context_does_not_establish_selected_cell_conditions(self):
        machine, human = (self.a.lookup(n, column=2) for n in (1668, 1670))
        self.assertIn("同一推論核", self.a.lines[1667])
        self.assertNotIn("同意", self.a.lines[1667])
        self.assertIn("同意", self.a.lines[1669])
        self.assertNotEqual(machine["table"]["source_locator"], human["table"]["source_locator"])
        self.assertEqual(machine["table_scope"], human["table_scope"])
        for result in (machine, human):
            scope = result["table_scope"]
            self.assertEqual(scope["applies_to"], "TABLE_AND_COLUMN_CONTEXT_ONLY")
            self.assertIn("not the selected cell", scope["scope_boundary"])
            self.assertEqual(scope["reference_category"], "EXPERIMENT_PLAN_ONLY")
            self.assertEqual(scope["exact_evidence_ids"], [])
            self.assertEqual(result["atom_scope"]["status"], "UNMAPPED_ATOM")
            self.assertEqual(result["scientific_acceptance"], "NOT_ESTABLISHED")

    def test_historical_numbers_remain_in_their_own_denominator(self):
        for line, key, witnesses in (
            (1029, "L1029-C0-74", ("NMSE", "2.0010", "1.9474")),
            (1074, "L1074-C0-66", ("34.69", "5.66")),
            (1103, "L1103-C143-210", ("1,600", "623", "38.94%", "6.10%")),
            (1863, "L1863-C508-563", ("hourglass_results.json",)),
            (1863, "L1863-C563-613", ("13", "環境文字列", "許容差")),
            (1103, "L1103-C0-98", ("614/614", "22", "451/454", "32", "197/352", "29", "0/180")),
            (1103, "L1103-C98-129", ("14.72%", "10%")),
            (1124, "L1124-C149-250", ("36", "6,000", "0.05/36")),
            (1418, "L1418-C0-94", ("-0.64", "dev")),
        ):
            with self.subTest(atom=key):
                match = self.a.lookup(line, atom=key)["atom_scope"]["matched"]
                a, b = match["span"]
                excerpt = self.a.lines[line - 1].strip()[a:b]
                reason = match["reason"].replace("−", "-")
                for token in witnesses:
                    self.assertIn(token, excerpt)
                    self.assertIn(token, reason)
        self.assertEqual(self.a.lookup(98, atom="L98-C0-126")["atom_scope"]["status"], "DESIGN_SCOPE")
        d = self.a.lookup(1418, atom="L1418-C0-94")["atom_scope"]["matched"]["reason"]
        self.assertIn("両経路とも", d)
        self.assertIn("同じ総予算", d)
        self.assertIn("上回った", self.a.lookup(1103, atom="L1103-C98-129")["atom_scope"]["matched"]["reason"])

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
