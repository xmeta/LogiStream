import copy
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from reproduction import render_research_map as rm

ROOT = Path(__file__).resolve().parents[1]


class ResearchMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = json.loads((ROOT / rm.REGISTRY).read_text(encoding="utf-8"))
        cls.data = json.loads((ROOT / rm.FINDINGS).read_text(encoding="utf-8"))
        cls.catalogue = json.loads((ROOT / rm.DOCUMENTS).read_text(encoding="utf-8"))

    def reject(self, change, message):
        data = copy.deepcopy(self.data)
        change(data, {r["id"]: r for r in data["findings"]})
        with self.assertRaisesRegex(ValueError, message):
            rm.check_findings(ROOT, data, self.registry)

    def test_current_pages_are_up_to_date(self):
        pages, _, _ = rm.build(ROOT)
        for name, text in pages.items():
            self.assertEqual((ROOT / name).read_text(encoding="utf-8"), text, name)

    def test_every_report_of_pr_499_is_recorded(self):
        self.assertEqual({r["report"]["path"] for r in self.data["findings"] if r["pull_request"] == 499},
                         {f"docs/{n}-dev.md" for n in (
                             "reachability-shortcuts", "row-first", "incremental-audit", "adaptive-audit",
                             "retention-control", "proof-budget", "shared-suffix", "branch-suffix",
                             "horn-alternatives")})

    def test_changed_evidence(self):
        self.reject(lambda d, f: f["F-ROW-FIRST"]["report"].update(blob_sha="0" * 40), "report changed")
        self.reject(lambda d, f: f["F-ROW-FIRST"]["results"].update({"results/row-first-dev.jsonl": "0" * 40}),
                    "saved result changed")
        self.reject(lambda d, f: f["F-ROW-FIRST"]["tests"].append("tests/absent.py"), "missing or external file")

    def test_numbers_must_come_from_the_report(self):
        m = "measurements"
        self.reject(lambda d, f: f["F-INCR-AUDIT"][m][0].update(result="644.32 → 40.00 ms"),
                    "number not in quoted source: 40.00")
        self.reject(lambda d, f: f["F-INCR-AUDIT"][m][0].update(quote=["644.32 44.85"]), "quote not found")
        self.reject(lambda d, f: f["F-INCR-AUDIT"][m][0].update(quote=[]), "quote required")
        # A digit string inside a longer number is not a match.
        self.reject(lambda d, f: f["F-INCR-AUDIT"][m][0].update(result="44 ms"), "not in quoted source: 44")

    def test_regressions_and_limits_are_required(self):
        self.reject(lambda d, f: f["F-ROW-FIRST"].update(counterexamples=[]), "nonempty list")
        self.reject(lambda d, f: f["F-ROW-FIRST"].update(limits=[]), "nonempty list")

    def test_development_findings_cannot_be_promoted_here(self):
        for axis, value in (("adoption", "ADOPTED"), ("generalization", "TESTED"),
                            ("replication", "EXTERNAL"), ("integration", "DEFAULT_ROUTE"),
                            ("preregistration", "REGISTERED")):
            self.reject(lambda d, f: f["F-ROW-FIRST"]["status"].update({axis: value}), axis)
        self.reject(lambda d, f: f["F-ROW-FIRST"]["status"].pop("replication"), "wrong fields")
        self.reject(lambda d, f: f["F-HORN-ALTERNATIVES"]["status"].update(performance="GAIN_AND_REGRESSION"),
                    "performance status")

    def test_checked_status_needs_an_agreement_record(self):
        for name in ("F-ROW-FIRST", "F-ADAPTIVE-ROWS"):
            def change(d, f):
                f[name]["measurements"] = [m for m in f[name]["measurements"] if m["kind"] != "AGREEMENT"]
            self.reject(change, "needs an AGREEMENT record")

    def test_followup_is_quoted_and_shown(self):
        def change(d, f):
            f["F-PROOF-BUDGET"]["counterexamples"][0]["followup"]["text"] = "0.100に短縮"
        self.reject(change, "C1 followup: number not in quoted source: 0.100")
        pages, _, _ = rm.build(ROOT)
        rows = [r for r in pages[rm.MAP].splitlines() if "時間比2.302" in r]
        self.assertEqual(len(rows), 1)
        self.assertIn("同じ報告の追試: 一部だけ対処", rows[0])

    def test_linked_results_and_test_names(self):
        self.reject(lambda d, f: f["F-ROW-FIRST"]["results"].pop("results/row-first-audit-dev.jsonl"),
                    "linked by the report are missing")
        self.reject(lambda d, f: f["F-ROW-FIRST"]["tests"].append("README.md"), "not a test file")
        self.reject(lambda d, f: f["F-ROW-FIRST"]["status"].update(adoption=[]), "F-ROW-FIRST: adoption")

    def test_relations(self):
        rel = {"type": "BUILDS_ON", "to": "F-BRANCH-SUFFIX"}
        self.reject(lambda d, f: f["F-REACH-GATE"]["relations"].append({"type": "BUILDS_ON", "to": "F-ABSENT"}),
                    "unknown reference")
        self.reject(lambda d, f: f["F-PROOF-BUDGET"]["relations"].append(rel), "relation cycle")
        self.reject(lambda d, f: f["F-ROW-FIRST"]["relations"][-1].update(counterexample="C9"),
                    "unknown counterexample")

    def test_capabilities_cover_claims_and_findings(self):
        self.reject(lambda d, f: d["capabilities"][1]["claims"].remove("LS-DELTA"), "LS-DELTA")
        self.reject(lambda d, f: d["capabilities"][1]["findings"].remove("F-ROW-FIRST"), "F-ROW-FIRST")
        self.reject(lambda d, f: d["capabilities"][0]["claims"].append("LS-DELTA"), "listed twice")
        self.reject(lambda d, f: d["capabilities"][0].update(open=[]), "open questions")

    def test_catalogue_matches_documents(self):
        data = copy.deepcopy(self.catalogue)
        entry = data["documents"].pop("docs/hme.md")
        with self.assertRaisesRegex(ValueError, "not catalogued.*docs/hme.md"):
            rm.check_documents(ROOT, data)
        data["documents"].update({"docs/hme.md": entry, "docs/absent.md": entry})
        with self.assertRaisesRegex(ValueError, "missing: docs/absent.md"):
            rm.check_documents(ROOT, data)

    def render(self, catalogue):
        """The research map and the index for another catalogue."""
        load = rm._load_json

        def swap(path, where):
            return catalogue if where == rm.DOCUMENTS else load(path, where)
        with patch.object(rm, "_load_json", side_effect=swap):
            pages, _, _ = rm.build(ROOT)
        return pages[rm.MAP], pages[rm.INDEX]

    def test_superseded_finding_is_never_shown_as_current(self):
        data = copy.deepcopy(self.catalogue)
        path = "docs/row-first-dev.md"
        data["superseded"][path] = {"until": "旧版", "by": ["docs/incremental-audit-dev.md"]}
        with self.assertRaisesRegex(ValueError, "add a link to docs/incremental-audit-dev.md"):
            rm.check_documents(ROOT, data)
        with patch.object(rm, "relative", side_effect=lambda name, page: (
                "../results/row-first-dev.jsonl" if page == path else os.path.relpath(name, os.path.dirname(page)))):
            research_map, index = self.render(data)
        self.assertNotIn("検査済み行の優先]", research_map)
        self.assertIn("### 検査済み行の優先（後継あり）", research_map)
        self.assertIn("**後継あり**（旧版）: [", research_map)
        row = next(line for line in index.splitlines() if "](row-first-dev.md)" in line)
        self.assertIn("（後継あり）", row)
        self.assertIn("旧版。後継: ", row)

    def test_successor_must_be_current(self):
        old = "docs/architecture-metrics.md"
        for by, message in (([old], "is not current"), (["docs/LogiStream_Research_Status.md"], "is not current"),
                            (["docs/absent.md"], "unknown successor"), ([], "nonempty list")):
            data = copy.deepcopy(self.catalogue)
            data["superseded"][old]["by"] = by
            with self.assertRaisesRegex(ValueError, message):
                rm.check_documents(ROOT, data)

    def test_later_implementation_change_is_shown(self):
        data = copy.deepcopy(self.data)
        row = next(r for r in data["findings"] if r["id"] == "F-ROW-FIRST")
        row["implementation"]["logistream/experiments/reachability_audit.py"] = "0" * 40
        load = rm._load_json
        with patch.object(rm, "_load_json", side_effect=lambda path, where: (
                data if where == rm.FINDINGS else load(path, where))):
            text = rm.build(ROOT)[0][rm.MAP]
        self.assertIn("**統合後に変更された実装**: [reachability_audit.py]", text)
        status = [line for line in text.splitlines() if line.endswith("|既定経路の外|あり|")]
        self.assertEqual(len(status), 1)
        self.assertIn("検査済み行の優先", status[0])

    def test_index_lists_each_document_once(self):
        pages, _, _ = rm.build(ROOT)
        for path in self.catalogue["documents"]:
            self.assertEqual(pages[rm.INDEX].count(f"]({path[5:]})"), 1, path)

    def test_command_rejects_edited_page_and_missing_readme_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("docs", "research", "results", "tests", "logistream", "reproduction"):
                shutil.copytree(ROOT / name, root / name, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy(ROOT / "README.md", root)

            def run(*args):
                err = io.StringIO()
                with patch("sys.argv", ["x", "--root", tmp, *args]), redirect_stderr(err), redirect_stdout(io.StringIO()):
                    return rm.main(), err.getvalue()

            self.assertEqual(run(), (0, ""))
            for name in (rm.MAP, rm.INDEX):
                page = root / name
                page.write_text(page.read_text(encoding="utf-8") + "x\n", encoding="utf-8")
                code, err = run()
                self.assertEqual(code, 1)
                self.assertIn(name + " is out of date", err)
                self.assertEqual(run("--write"), (0, ""))
            self.assertEqual(run(), (0, ""))
            readme = root / "README.md"
            readme.write_text(readme.read_text(encoding="utf-8").replace(rm.INDEX, "docs/x.md"), encoding="utf-8")
            code, err = run()
            self.assertEqual(code, 1)
            self.assertIn("README.md: link", err)


if __name__ == "__main__":
    unittest.main()
