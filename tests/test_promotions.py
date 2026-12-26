import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from reproduction import promotions as pr

ROOT = Path(__file__).resolve().parents[1]
F = "F-HORN-ALTERNATIVES"
REPORT = "docs/horn-alternatives-dev.md"


def load(name):
    return json.loads((ROOT / "research" / name).read_text(encoding="utf-8"))


class PromotionTests(unittest.TestCase):
    def setUp(self):
        self.data = load("promotions.json")
        self.registry = load("registry.json")
        self.documents = load("documents.json")["documents"]
        self.findings = {r["id"]: r for r in load("findings.json")["findings"]}
        # A deferred review and a registry without this report, whatever the current records say.
        self.review = next(r for r in self.data["reviews"] if r["finding"] == F)
        self.review.update(decision="DEFERRED", claim=None)
        self.review["conditions"]["paper"]["met"] = False
        self.data["reviews"] = [self.review]
        reports = {r["report"]["path"] for r in self.findings.values()}
        used = {r["id"] for r in self.registry["experiments"] if r["path"] in reports}
        self.registry["experiments"] = [r for r in self.registry["experiments"] if r["id"] not in used]
        self.registry["claims"] = [r for r in self.registry["claims"] if not used & set(r["evidence"])]

    def run_checks(self):
        reviews = pr.check_reviews(ROOT, self.data, self.findings)
        return pr.check_stages(ROOT, self.documents, self.findings, reviews, self.registry)

    def refuse(self, message):
        with self.assertRaisesRegex(ValueError, message):
            self.run_checks()

    def promote(self):
        """A complete promotion, which the current records do not contain."""
        self.review.update(decision="PROMOTED", claim="LS-X")
        for item in self.review["conditions"].values():
            item["met"] = True
        self.registry["experiments"].append({
            "id": "E-X", "path": REPORT, "decision": None,
            "artifacts": [{"path": p, "blob_sha": b} for p, b in self.findings[F]["results"].items()]})
        self.claim = {"id": "LS-X", "hypothesis": None, "status": "OBSERVED",
                      "statement": self.review["statement"], "evidence": ["E-X"]}
        self.registry["claims"].append(self.claim)

    def test_current_records(self):
        reviews = pr.check_reviews(ROOT, load("promotions.json"), self.findings)
        pr.check_stages(ROOT, self.documents, self.findings, reviews, load("registry.json"))
        self.assertEqual(self.run_checks(), set())

    def test_complete_promotion(self):
        self.promote()
        self.assertEqual(self.run_checks(), {REPORT})

    def test_registry_entry_without_a_promotion_review(self):
        self.promote()
        self.review.update(decision="DEFERRED", claim=None)
        self.review["conditions"]["paper"]["met"] = False
        self.refuse("development report without a promotion review")
        self.data["reviews"].clear()
        self.refuse("development report without a promotion review")

    def test_dev_report_cannot_be_relabelled(self):
        self.promote()
        self.data["reviews"].clear()
        self.documents[REPORT][1] = "RESULT"
        self.refuse("development report without a promotion review")
        self.registry["experiments"][-1].update(path="docs/amc-schedule-dev.md", artifacts=[])
        self.documents["docs/amc-schedule-dev.md"][1] = "RESULT"
        self.refuse("development report without a promotion review")

    def test_other_spellings_of_a_path_are_refused(self):
        for path in ("docs/./horn-alternatives-dev.md", "docs//amc-schedule-dev.md"):
            self.setUp()
            self.promote()
            self.registry["experiments"][-1]["path"] = path
            self.refuse("plain form")
        self.setUp()
        name = next(iter(self.findings[F]["results"]))
        self.registry["experiments"][0]["artifacts"].append({"path": name.replace("/", "//"), "blob_sha": "0" * 40})
        self.refuse("plain form")

    def test_name_marks_a_development_report_outside_the_catalogue(self):
        self.documents.pop("docs/amc-schedule-dev.md")
        self.registry["experiments"][0]["path"] = "docs/amc-schedule-dev.md"
        self.refuse("development report without a promotion review")

    def test_finding_cannot_use_a_registered_report(self):
        self.findings[F]["report"]["path"] = "docs/versioned-rows.md"
        self.review["pins"]["docs/versioned-rows.md"] = self.review["pins"].pop(REPORT)
        self.refuse("E-VROWS: .*development report without a promotion review")

    def test_results_cannot_ride_on_other_evidence(self):
        name, pin = next(iter(self.findings[F]["results"].items()))
        self.registry["experiments"][0]["artifacts"].append({"path": name, "blob_sha": pin})
        self.refuse("belongs to a development finding")

    def test_every_condition_is_needed(self):
        for name in pr.CONDITIONS:
            with self.subTest(name):
                self.setUp()
                self.promote()
                self.review["conditions"][name]["met"] = False
                self.refuse(f"conditions not met: {name}")

    def test_decision_must_fit_the_conditions(self):
        for item in self.review["conditions"].values():
            item["met"] = True
        self.refuse("must name an unmet condition")
        self.setUp()
        self.review["claim"] = "LS-X"
        self.refuse("deferred finding has no claim")

    def test_review_is_bound_to_report_test_and_second_party(self):
        self.review["conditions"]["rerun"]["by"] = self.review["conditions"]["rerun"]["author"] + " "
        self.refuse("cannot be the second party")
        self.setUp()
        self.review["conditions"]["recompute"]["results"] = ["results/results.json"]
        self.refuse("not a result of this finding")
        self.setUp()
        self.findings[F]["tests"].append("tests/test_row_first.py")
        self.review["pins"]["tests/test_row_first.py"] = pr.blob_sha(ROOT / "tests/test_row_first.py")
        self.review["conditions"]["recompute"]["test"] = "tests/test_row_first.py"
        self.refuse("does not read")

    def test_any_reviewed_file_that_changed_needs_a_new_review(self):
        name = "results/horn-alternatives-dev.jsonl"
        self.promote()
        # Updating the finding and the registry together must not carry the old review along.
        self.findings[F]["results"][name] = "0" * 40
        self.registry["experiments"][-1]["artifacts"] = [{"path": name, "blob_sha": "0" * 40}]
        self.refuse(f"changed after this review; review it again: {name}")
        self.setUp()
        self.findings[F]["report"]["blob_sha"] = "0" * 40
        self.refuse(f"review it again: {REPORT}")
        for name in ("tests/test_horn_alternatives.py", "reproduction/horn_alternatives.py"):
            self.setUp()
            current = pr.blob_sha
            with patch.object(pr, "blob_sha", side_effect=lambda path: (
                    "0" * 40 if path.name == Path(name).name else current(path))):
                self.refuse(f"review it again: {name}")
            self.setUp()
            del self.review["pins"][name]
            self.refuse(f"review it again: {name}")
        self.setUp()
        self.review["pins"]["README.md"] = "0" * 40
        self.refuse("review it again: README.md")

    def test_claim_matches_the_review(self):
        for change, message in (({"statement": "faster"}, "differs from the reviewed statement"),
                                ({"status": "SUPPORTED"}, "only its reviewed OBSERVED claim"),
                                ({"hypothesis": "H-ROWS"}, "only its reviewed OBSERVED claim"),
                                ({"evidence": ["E-X", "E-ROWS"]}, "cite only the reviewed report"),
                                ({"id": "LS-Y"}, "is not in the registry")):
            with self.subTest(message):
                self.setUp()
                self.promote()
                self.claim.update(change)
                self.refuse(message)
        self.setUp()
        self.promote()
        self.registry["claims"].append({**copy.deepcopy(self.claim), "id": "LS-Y"})
        self.refuse("LS-Y: a development report supports only")
        self.setUp()
        self.promote()
        self.registry["experiments"][-1]["artifacts"] = []
        self.refuse("registry evidence omits")

    def test_promotion_is_not_a_decision_or_adoption(self):
        for group in ("hypotheses", "acceptance"):
            self.setUp()
            self.promote()
            self.registry[group][0]["evidence"].append("E-X")
            self.refuse("cannot support a hypothesis decision or adoption")
        self.setUp()
        self.promote()
        self.registry["experiments"][-1]["decision"] = {"hypothesis": "H-ROWS"}
        self.refuse("cannot decide a hypothesis")


if __name__ == "__main__":
    unittest.main()
