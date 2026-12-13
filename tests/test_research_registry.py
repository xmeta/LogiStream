"""Negative controls for the registry gate (no repository mutations)."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from reproduction.verify_research_registry import ROOT, load, validate, unique_object

class ResearchRegistryTests(unittest.TestCase):
    def setUp(self):
        self.data = load(ROOT)

    def test_current_registry(self):
        validate(ROOT, self.data)

    def rejected(self, modify):
        data = deepcopy(self.data)
        modify(data)
        with self.assertRaises(ValueError):
            validate(ROOT, data)

    def test_duplicate_id(self):
        self.rejected(lambda d: d["claims"].append(d["claims"][0]))

    def test_duplicate_key(self):
        with self.assertRaises(ValueError):
            unique_object([("id", 1), ("id", 2)])

    def test_dangling_evidence(self):
        self.rejected(lambda d: d["claims"][1]["evidence"].append("E-MISSING"))

    def test_evidence_changed(self):
        self.rejected(lambda d: d["experiments"][0].update(blob_sha="0"*40))

    def test_evidence_missing(self):
        self.rejected(lambda d: d["experiments"][0].update(path="research/nonexistent"))

    def test_path_escape(self):
        self.rejected(lambda d: d["experiments"][0].update(path="../outside"))

    def test_resolved_without_evidence(self):
        self.rejected(lambda d: d["hypotheses"][1].update(evidence=[]))

    def test_contradiction(self):
        self.rejected(lambda d: d["claims"][3].update(status="SUPPORTED"))

    def test_proposed_result(self):
        self.rejected(lambda d: d["claims"][8].update(status="OBSERVED", evidence=["E-PHASE5"]))

    def test_false_adoption(self):
        self.rejected(lambda d: d["acceptance"][2].update(status="ACCEPTED", evidence=["E-PHASE5"]))

    def test_cycle(self):
        self.rejected(lambda d: d["architecture"][0]["depends_on"].append("A-AMC"))

    def test_missing_mapping(self):
        self.rejected(lambda d: d["paper_mapping"].pop())

    def test_stale_statement(self):
        self.rejected(lambda d: d["claims"][0].update(statement="Different policy"))

    def test_wrong_anchor(self):
        self.rejected(lambda d: d["paper_mapping"][0].update(anchor="LS-WRONG"))

if __name__ == "__main__":
    unittest.main()
