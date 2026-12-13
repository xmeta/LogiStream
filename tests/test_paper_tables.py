"""Controls for pinned-source paper tables and historical preservation."""
from copy import deepcopy
import json
import unittest

from reproduction.render_paper_tables import (
    ROOT, PAPER, HISTORICAL_PAPER, check_historical, historical_items,
    render, synchronize, stage_b, transfer, number,
)
from reproduction.verify_research_registry import load, validate


class PaperTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = load(ROOT)
        validate(ROOT, cls.registry)
        cls.paper = (ROOT / PAPER).read_text(encoding="utf-8")
        cls.blocks = render(ROOT, cls.registry)

    def test_current_paper(self):
        self.assertEqual(synchronize(self.paper, self.blocks), self.paper)
        check_historical(ROOT, self.paper)

    def test_all_five_tables(self):
        self.assertEqual(set(self.blocks), {"frontier", "role", "stage-b", "transfer", "envo"})

    def test_stale_table(self):
        text = self.paper.replace("一次差: +0.97ポイント", "一次差: +9.99ポイント")
        self.assertNotEqual(text, self.paper)
        with self.assertRaises(ValueError):
            synchronize(text, self.blocks)
        self.assertEqual(synchronize(text, self.blocks, write=True), self.paper)

    def test_missing_marker(self):
        with self.assertRaises(ValueError):
            synchronize(self.paper.replace("<!-- research-table:end:role -->", ""), self.blocks)

    def test_duplicate_marker(self):
        with self.assertRaises(ValueError):
            synchronize(self.paper + "\n<!-- research-table:start:role -->", self.blocks)

    def test_malformed_marker(self):
        with self.assertRaises(ValueError):
            synchronize(self.paper + "\n<!-- research-table:bad -->", self.blocks)

    def test_overlapping_blocks(self):
        text = ("<!-- research-table:start:a -->\n<!-- research-table:start:b -->\n"
                "<!-- research-table:end:a -->\n<!-- research-table:end:b -->")
        with self.assertRaises(ValueError):
            synchronize(text, {"a": "A", "b": "B"}, write=True)

    def test_reversed_markers(self):
        with self.assertRaises(ValueError):
            synchronize("<!-- research-table:end:a -->\n<!-- research-table:start:a -->", {"a": "A"}, write=True)

    def full_block(self, name):
        start = f"<!-- research-table:start:{name} -->"
        end = f"<!-- research-table:end:{name} -->"
        begin = self.paper.index(start)
        finish = self.paper.index(end) + len(end)
        return self.paper[begin:finish]

    def test_complete_table_swap(self):
        first, second = self.full_block("frontier"), self.full_block("role")
        token = "TABLE_SWAP_PLACEHOLDER"
        self.assertNotIn(token, self.paper)
        text = self.paper.replace(first, token).replace(second, first).replace(token, second)
        for write in (False, True):
            with self.subTest(write=write), self.assertRaisesRegex(ValueError, "wrong claim placement"):
                synchronize(text, self.blocks, write=write)

    def test_table_moved_to_other_section(self):
        block = self.full_block("envo")
        text = self.paper.replace(block, "").replace(
            "# 11. 本格評価計画（全規模の評価は未実施）",
            "# 11. 本格評価計画（全規模の評価は未実施）\n\n" + block)
        self.assertNotEqual(text, self.paper)
        for write in (False, True):
            with self.subTest(write=write), self.assertRaisesRegex(ValueError, "wrong claim placement"):
                synchronize(text, self.blocks, write=write)

    def test_claim_and_table_moved_to_other_section(self):
        start = self.paper.index('<a id="LS-ENVO"></a>')
        block = self.full_block("envo")
        finish = self.paper.index(block) + len(block)
        claim = self.paper[start:finish]
        text = self.paper.replace(claim, "").replace(
            "# 11. 本格評価計画（全規模の評価は未実施）",
            "# 11. 本格評価計画（全規模の評価は未実施）\n\n" + claim)
        self.assertNotEqual(text, self.paper)
        with self.assertRaisesRegex(ValueError, "wrong section"):
            synchronize(text, self.blocks)

    def test_unpinned_source(self):
        registry = deepcopy(self.registry)
        report = next(r for r in registry["experiments"] if r["id"] == "E-STAGEB")
        report["artifacts"] = [a for a in report["artifacts"] if a["path"] != "results/stage-b/decision.json"]
        with self.assertRaises(ValueError):
            render(ROOT, registry)

    def test_stage_b_wrong_status(self):
        record = json.loads((ROOT / "results/stage-b/decision.json").read_text(encoding="utf-8"))
        record["status"] = "SUPPORTED"
        with self.assertRaises(ValueError):
            stage_b(record)

    def test_stage_b_wrong_decided(self):
        record = json.loads((ROOT / "results/stage-b/decision.json").read_text(encoding="utf-8"))
        record["wrong_decided_all_rows"] = 1
        with self.assertRaises(ValueError):
            stage_b(record)

    def test_transfer_partial_proof_not_accepted(self):
        record = {"rows": [{"panel": "sample", "index": 0,
                            "base": {"reason": None, "branches": 2, "scan": {"verified": 1}},
                            "expanded": {"reason": None, "branches": 2, "scan": {"verified": 2}}}]}
        self.assertIn("| 計 | 1 | 0 | 1 |", transfer(record))

    def test_invalid_number(self):
        for value in (True, float("nan"), float("inf"), "1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                number(value)

    def test_historical_inventory_counts(self):
        old = (ROOT / HISTORICAL_PAPER).read_text(encoding="utf-8")
        propositions, sections = historical_items(old)
        self.assertEqual(len(propositions), 19)
        self.assertEqual(len(sections), 17)

    def test_inherited_mathematical_change(self):
        modified = self.paper.replace("**命題1（因果性）。**", "**命題1（別の主張）。**")
        self.assertNotEqual(modified, self.paper)
        with self.assertRaises(ValueError):
            check_historical(ROOT, modified)

    def test_inherited_experimental_change(self):
        modified = self.paper.replace("## 10.17 局所部分空間", "## 10.17 別の実験")
        self.assertNotEqual(modified, self.paper)
        with self.assertRaises(ValueError):
            check_historical(ROOT, modified)


if __name__ == "__main__":
    unittest.main()
