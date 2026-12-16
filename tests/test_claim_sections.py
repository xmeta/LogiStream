import contextlib
import io
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from reproduction import check_claim_sections as gate
from reproduction.verify_research_registry import ROOT, load


class ClaimSections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paper = (ROOT / gate.PAPER).read_text(encoding="utf-8")
        cls.ids = [r["claim"] for r in load(ROOT)["paper_mapping"]]

    def moved(self, claim, before):
        marker = re.search(r'^<a id="' + re.escape(claim) +
                           r'"></a>\n### [^\n]+\n\n[^\n]+\n\n', self.paper, re.M)[0]
        return self.paper.replace(marker, "", 1).replace(before, marker + before, 1)

    def test_normal_entry_and_layout(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(gate.main(["--root", str(ROOT)]), 0)
        self.assertIn("33 reviewed", out.getvalue())
        self.assertEqual(gate.check_sections("\n\n" + self.moved("LS-HME-R",
                         '<a id="LS-HME-ROUTER">'), self.ids), 33)

    def test_all_exact_blocks_rejected_outside_numbered_scope(self):
        # Existing section 10.2 has none of the reviewed claims.
        before = "## 10.3 "
        for claim in self.ids:
            with self.subTest(claim=claim):
                with self.assertRaisesRegex(ValueError, rf"CLAIM_SECTION: {claim}: .*found 10\.2$"):
                    gate.check_sections(self.moved(claim, before), self.ids)

    def test_actual_cli_distinguishes_hme_full_ids_and_numbered_subsection(self):
        formats = iter(("##\t", "##  ", " ## ", "  ##\t", "   ##  ", "   ##\t  "))
        for claim, before, expected, actual in (
            ("LS-HME-R", '<a id="LS-PGEM">', "8.6", "8.5"),
            ("LS-HME-ROUTER", '<a id="LS-PGEM">', "8.6", "8.5"),
            ("LS-LOJBAN-EFFECT", "### 11.2.1 ", "11.2.1", "11.2"),
            *(("LS-HME-R", None, "8.6", "8.7") for _ in range(6)),
        ):
            with self.subTest(claim=claim):
                paper = (self.moved(claim, before) if before else self.paper.replace(
                    '<a id="LS-HME-R">', next(formats) + '8.7 New section\n\n<a id="LS-HME-R">', 1))
                original = Path.read_text
                def read(path, *a, **kw):
                    if path == ROOT / gate.PAPER:
                        return paper
                    return original(path, *a, **kw)
                err = io.StringIO()
                with patch.object(Path, "read_text", read), contextlib.redirect_stderr(err):
                    self.assertEqual(gate.main(["--root", str(ROOT)]), 1)
                self.assertIn(f"CLAIM_SECTION: {claim}: expected {expected}, found {actual}", err.getvalue())

    def test_cli_unnumbered_and_empty_headings_close_parent(self):
        original = Path.read_text
        for heading in ("##", "## ##", " ##\t", "## New section",
                        "# LS-title", "## LS-HME-R — PROPOSED"):
            with self.subTest(heading=heading):
                anchor = '<a id="LS-HME-R">'
                paper = self.paper.replace(anchor, heading + "\n\n" + anchor, 1)
                def read(path, *a, **kw):
                    if path == ROOT / gate.PAPER:
                        return paper
                    return original(path, *a, **kw)
                out = io.StringIO()
                with patch.object(Path, "read_text", read), contextlib.redirect_stderr(out):
                    self.assertEqual(gate.main(["--root", str(ROOT)]), 1)
                self.assertIn("CLAIM_SECTION: LS-HME-R: expected 8.6", out.getvalue())

    def test_pseudo_heading_fences_and_comments(self):
        insertion = (
            '````md\n## 8.5 not a heading\n```\n'
            '## 8.6 repeated but fenced\n##\n# LS-title\n````\n'
            '~~~text\n## 10.20 fake under chapter 8\n~~~~\n'
            '<!--\n## 8.5 still a comment\n-->\n'
            '> ##\t12.1 quoted heading\n\n'
        )
        paper = self.paper.replace('<a id="LS-HME-R">', insertion+'<a id="LS-HME-R">', 1)
        self.assertEqual(gate.check_sections(paper, self.ids), 33)
        with self.assertRaisesRegex(ValueError, "SECTION_UNCLOSED_LITERAL"):
            gate.check_sections(paper + "\n```md\n", self.ids)

    def test_missing_duplicate_or_ambiguous_sections(self):
        cases = (
            (self.paper.replace("## 8.6 異種", "## 8.16 異種", 1), "SECTION_NAME: 8.6"),
            (self.paper.replace("## 8.6 異種", "## 8.6 別題 異種", 1), "SECTION_NAME: 8.6"),
            (self.paper.replace("## 8.6 ", "## 8.5 duplicate\n\n## 8.6 ", 1), "SECTION_DUPLICATE"),
            (self.paper.replace("## 8.6 ", "## 08.6 ", 1), "SECTION_SYNTAX"),
            (self.paper.replace("## 8.6 ", "### 8.6 ", 1), "SECTION_LEVEL"),
            (self.paper.replace("### 11.2.1 ", "### 11.3.1 ", 1), "SECTION_DUPLICATE_OR_ANCESTOR"),
        )
        for paper, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    gate.check_sections(paper, self.ids)

    def test_wrong_full_id_or_scope(self):
        with self.assertRaisesRegex(ValueError, "CLAIM_SCOPE"):
            gate.check_sections(self.paper, [c for c in self.ids if c != "LS-HME-R"])
        with self.assertRaisesRegex(ValueError, "CLAIM_HEADING: LS-HME-R"):
            gate.check_sections(self.paper.replace("### LS-HME-R —", "### LS-HME-ROUTER —", 1), self.ids)
        with self.assertRaisesRegex(ValueError, "CLAIM_ANCHOR: LS-HME-R"):
            gate.check_sections(self.paper.replace('<a id="LS-HME-ROUTER">', '<a id="LS-HME-R">', 1)
                                .replace("### LS-HME-ROUTER —", "### LS-HME-R —", 1), self.ids)
