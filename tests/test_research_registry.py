"""Negative controls for the registry gate (no repository mutations)."""
from copy import deepcopy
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

    def experiment(self, data, ident):
        return next(x for x in data["experiments"] if x["id"] == ident)

    def test_missing_result_artifact(self):
        self.rejected(lambda d: self.experiment(d, "E-PHASE5").update(artifacts=[]))

    def test_raw_result_hash_changed(self):
        self.rejected(lambda d: self.experiment(d, "E-PHASE5")["artifacts"][0].update(blob_sha="0"*40))

    def test_raw_result_missing(self):
        self.rejected(lambda d: self.experiment(d, "E-PHASE5")["artifacts"][0].update(path="results/nonexistent"))

    def test_artifact_outside_results(self):
        self.rejected(lambda d: self.experiment(d, "E-PHASE5")["artifacts"][0].update(path="docs/phase5.md"))

    def test_duplicate_artifact(self):
        self.rejected(lambda d: self.experiment(d, "E-PHASE5")["artifacts"].append(self.experiment(d, "E-PHASE5")["artifacts"][0]))

    def test_recorded_execution_head_mismatch(self):
        self.rejected(lambda d: self.experiment(d, "E-PHASE5")["artifacts"][0].update(execution_commit="0"*40))

    def test_report_execution_head_not_cited(self):
        self.rejected(lambda d: self.experiment(d, "E-ENVO")["artifacts"][0].update(execution_commit="0"*40))

    def test_unrecorded_execution_head_not_null(self):
        self.rejected(lambda d: self.experiment(d, "E-STAGEA")["artifacts"][0].update(execution_commit="0"*40))

    def test_plan_with_result_artifact(self):
        self.rejected(lambda d: self.experiment(d, "E-STAGEC").update(artifacts=self.experiment(d, "E-PHASE5")["artifacts"]))

    def test_plan_only_cannot_support_hypothesis(self):
        self.rejected(lambda d: next(h for h in d["hypotheses"] if h["id"] == "H-DEPTH").update(status="SUPPORTED"))

    def test_plan_only_cannot_support_observation(self):
        self.rejected(lambda d: next(c for c in d["claims"] if c["id"] == "LS-DIRECT").update(evidence=["E-STAGEC"]))

    def test_plan_only_cannot_support_acceptance(self):
        self.rejected(lambda d: next(c for c in d["acceptance"] if c["component"] == "A-DIRECT").update(evidence=["E-STAGEC"]))

    def test_decision_mismatch(self):
        self.rejected(lambda d: next(h for h in d["hypotheses"] if h["id"] == "H-CD").update(status="SUPPORTED"))

    def test_decision_artifact_not_pinned(self):
        self.rejected(lambda d: self.experiment(d, "E-STAGEB")["decision"].update(artifact_path="results/transfer-v2.json"))

if __name__ == "__main__":
    unittest.main()
