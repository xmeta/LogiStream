"""Negative controls for immutable historical numerical table audit."""
from copy import deepcopy
import unittest

from reproduction.audit_historical_tables import (
    ROOT, HISTORICAL_PAPER, load_sources, audit, check_table, section_tables,
)


class HistoricalTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_sources(ROOT)
        cls.paper = (ROOT / HISTORICAL_PAPER).read_text(encoding="utf-8")

    def test_archive(self):
        tables, cells = audit(self.paper, self.data)
        self.assertEqual(tables, 16)
        self.assertGreater(cells, 300)

    def test_changed_number(self):
        text = self.paper.replace("| 均衡 | 16 | 25.00 |", "| 均衡 | 16 | 26.00 |")
        self.assertNotEqual(text, self.paper)
        with self.assertRaisesRegex(ValueError, "paper="):
            audit(text, self.data)

    def test_source_metric_changed(self):
        data = deepcopy(self.data)
        data["results"]["rows"][0]["methods"]["entity_only"]["accuracy"] = .26
        with self.assertRaisesRegex(ValueError, "archived="):
            audit(self.paper, data)

    def test_duplicate_summary(self):
        data = deepcopy(self.data)
        data["structured_results"]["summary"].append(data["structured_results"]["summary"][0])
        with self.assertRaisesRegex(ValueError, "duplicate result"):
            audit(self.paper, data)

    def test_row_count(self):
        t = "| header |\n| --- |\n| 1 |\n"
        tables = {"10.2": section_tables("## 10.2 test\n" + t, "10.2")}
        with self.assertRaisesRegex(ValueError, "row count"):
            check_table(tables, "10.2", 0, ["header"], [["1"], ["2"]])

    def test_swapped_labels(self):
        text = self.paper.replace("| 均衡 | 16 | 25.00 |", "| 偏り | 16 | 25.00 |")
        with self.assertRaisesRegex(ValueError, "paper="):
            audit(text, self.data)

    def test_nonintegral_archived_rule_mean(self):
        data = deepcopy(self.data)
        data["demand_results"]["summary"][0]["total_rules"] += .5
        with self.assertRaisesRegex(ValueError, "nonintegral archived rule means"):
            audit(self.paper, data)

    def test_duplicate_section(self):
        with self.assertRaisesRegex(ValueError, "ambiguous section"):
            section_tables(self.paper + "\n## 10.2 duplicate\n", "10.2")


if __name__ == "__main__":
    unittest.main()
