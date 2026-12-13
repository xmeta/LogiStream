"""Controls for pinned-source paper tables and historical preservation."""
from copy import deepcopy
import json
import unittest

from reproduction.render_paper_tables import (
    ROOT, PAPER, HISTORICAL_PAPER, check_historical, checked_rows, historical_items,
    render, synchronize, stage_b, transfer, number, versioned_rows, release_delta,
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

    def test_focused_revision_paper(self):
        paper = (ROOT / "docs/papers/revision-cost.md").read_text(encoding="utf-8")
        self.assertEqual(paper.count(self.blocks["release-delta"]), 1)
        for name in ("LS-DELTA", "LS-VROWS", "LS-ADMIT"):
            self.assertIn(name, paper)
            self.assertIn(name, {row["id"] for row in self.registry["claims"]})

    def test_all_ten_tables(self):
        self.assertEqual(set(self.blocks), {"frontier", "role", "stage-b", "transfer", "envo",
                                           "checked-rows", "versioned-rows", "release-delta",
                                           "binding", "binding-repair"})

    def test_release_delta_gate(self):
        data = json.loads((ROOT / "results/release-delta-v1.json").read_bytes())
        for change in (lambda r: r.update(changes=0), lambda r: r["rejected"].update(shared=-1),
                       lambda r: r["runs"]["sparse"].pop(), lambda r: r.update(bulk=True)):
            broken = deepcopy(data)
            change(broken["rows"][0])
            with self.assertRaises(ValueError):
                release_delta(broken)
        for row in data["rows"]:
            if row["peaks"]:
                row["peaks"].update(shared=100, sparse=125)
            for route, time in (("shared", 300), ("sparse", 100)):
                for run in row["runs"][route]:
                    run[:2] = [time, 1]
        release_delta(data, "SUPPORTED")
        data["rows"][0]["peaks"]["sparse"] += 1
        with self.assertRaisesRegex(ValueError, "delta decision mismatch"):
            release_delta(data, "SUPPORTED")

    def test_versioned_panel_integrity(self):
        data = json.loads((ROOT / "results/versioned-rows-v1.json").read_bytes())
        for change in (lambda r: r["runs"]["fifo"].pop(),
                       lambda r: r["runs"]["shared"][0].__setitem__(3, "f" * 64),
                       lambda r: r["runs"]["select"][0].__setitem__(4, 257),
                       lambda r: r["counts"].update({"00": 4097}),
                       lambda r: r["peaks"].update(fifo=True)):
            broken = deepcopy(data)
            change(broken["rows"][0])
            with self.assertRaises(ValueError):
                versioned_rows(broken)
        with self.assertRaisesRegex(ValueError, "versioned decision mismatch"):
            versioned_rows(data, {})

    def test_versioned_thresholds(self):
        data = json.loads((ROOT / "results/versioned-rows-v1.json").read_bytes())
        for row in data["rows"]:
            if row["peaks"]:
                row["peaks"].update(flush=100, fifo=200, select=200)
            for route, time in (("flush", 200), ("fifo", 100), ("select", 99)):
                for trial in row["runs"][route]:
                    trial[:3] = [time, 10, 1]
        versioned_rows(data, {"H-VROWS": "SUPPORTED", "H-ADMIT": "SUPPORTED"})
        for row in data["rows"]:
            if row["graph"] == "pato" and row["seed"] <= 712:
                for trial in row["runs"]["fifo"]:
                    trial[0] = 101 if row["mode"] == "hot" else 99
        versioned_rows(data, {"H-VROWS": "REFUTED", "H-ADMIT": "REFUTED"})

    def test_shared_speed_claim_must_match_recomputed_gate(self):
        registry = deepcopy(self.registry)
        next(h for h in registry["hypotheses"] if h["id"] == "H-ROWS")["status"] = "SUPPORTED"
        with self.assertRaisesRegex(ValueError, "registry decision mismatch"):
            render(ROOT, registry)

    def test_checked_rows_report(self):
        block = self.blocks["checked-rows"]
        for line in (
            "| ENVO | short | 768 | 30.12 / 3.18 | 32.30 / 3.20 | 41.94 / 4.14 |",
            "| PATO | full | 84,188 | 216.93 / 2.07 | 178.93 / 2.34 | 118.28 / 2.82 |",
            "| ENVO | 207,476 | 51,205/51,205 | 51,205/51,205 | 0/51,205 | 795 |",
            "| PATO | 84,188 | 19,794/19,794 | 19,794/19,794 | 0/19,794 | 1,359 |",
            "半分以下が 0/6 回（基準は5回以上）",
            "索引＋BFSの 1.36 倍（基準は2倍以下）",
            "**REFUTED**",
            "1.25倍を超えたのは 2/6 回",
            "汎用採用を見送り",
        ):
            with self.subTest(line=line):
                self.assertIn(line, block)

    @staticmethod
    def checked_rows_data():
        return json.loads((ROOT / "results/checked-rows-v1.json").read_text(encoding="utf-8"))

    def test_checked_rows_rejects_bad_evidence(self):
        cases = (
            (("sources", 0, 1), "0" * 40, "wrong release sources"),
            (("rows", 1, "denominator"), 0, "invalid graph counts"),
            (("rows", 1, "positives"), True, "invalid count"),
            (("rows", 1, "questions"), 1, "invalid question counts"),
            (("rows", 1, "lost"), 1, "inconsistent reachability counts"),
            (("audit", "indexed", "positive"), 1, "inconsistent audit counts"),
            (("audit", "cached", "lost"), 1, "inconsistent audit counts"),
            (("audit", "shared", "empty_accepted"), 1, "invalid empty witness acceptance"),
            (("audit", "cached", "empty_accepted"), 20000, "invalid empty witness acceptance"),
            (("short", "runs", "cached"), [], "wrong repetition count"),
            (("short", "peaks", "shared"), -1, "invalid count"),
            (("short", "runs", "cached", 0, "tips", 1), "0" * 64, "inconsistent tips"),
            (("short", "runs", "cached", 0, "times", 0, 1), 1, "timing without questions"),
            (("full", "runs", "shared", 0, "ns"), 0, "inconsistent total time"),
            (("full", "runs", "shared", 0, "times", 0, 0), 100.0, "invalid count"),
        )
        original = self.checked_rows_data()
        for path, value, message in cases:
            record = deepcopy(original)
            target = record["pato"]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, message):
                checked_rows(record)

    def test_checked_rows_applies_preregistered_boundaries(self):
        record = self.checked_rows_data()
        panel = record["pato"]
        # Full compares against the faster control in the same repetition.
        # Five pairs meet the half-time criterion exactly. The sixth would
        # pass if the calculation used the slower indexed control.
        for mode, totals in (
            ("full", {"indexed": [120] * 6, "cached": [100] * 6, "shared": [50] * 5 + [51]}),
            ("short", {"indexed": [100] * 6, "cached": [200] * 6, "shared": [125] * 5 + [126]}),
        ):
            for route, values in totals.items():
                for trial, total in zip(panel[mode]["runs"][route], values, strict=True):
                    trial["times"] = [[total, 0], [0, 0], [0, 0]]
                    trial["ns"] = total
        peaks = panel["full"]["peaks"]
        peaks["shared"] = 2 * peaks["indexed"]
        block = checked_rows(record)
        self.assertIn("半分以下が 5/6 回", block)
        self.assertIn("1.25倍を超えたのは 1/6 回", block)
        self.assertIn("**SUPPORTED**", block)
        peaks["shared"] += 1
        self.assertIn("**REFUTED**", checked_rows(record))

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

    def test_checked_rows_moved_to_other_claim(self):
        first, second = self.full_block("envo"), self.full_block("checked-rows")
        text = self.paper.replace(second, "").replace(first, first + "\n" + second)
        self.assertNotEqual(text, self.paper)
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
