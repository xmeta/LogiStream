"""Negative controls for the registry gate (no repository mutations)."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from reproduction.verify_research_registry import (
    ROOT, load, main, validate, unique_object, check_report_execution, check_hme, check_decision_claims, check_roadmap,
    _check_metadata,
)


class RootDiagnosticsTests(unittest.TestCase):
    def test_root_shape_failure_names_only_known_schema_keys(self):
        cases = (
            (["synthetic note"], "expected a JSON object at the root"),
            ({"schema_version": 2, "baseline_commit": None, "architecture": [],
              "hypotheses": [], "experiments": [], "acceptance": [], "paper_mapping": [],
              "extra_note": "synthetic note"},
             "missing required keys: claims; unexpected key count: 1"),
        )
        for value, expected in cases:
            with self.subTest(expected=expected):
                with patch("sys.argv", ["verify_research_registry"]), patch.object(
                    Path, "read_text", autospec=True, return_value=json.dumps(value)
                ) as read, redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()) as err:
                    self.assertEqual(main(), 1)
                read.assert_called_once_with(ROOT / "research/registry.json", encoding="utf-8")
                self.assertEqual(output.getvalue(), "")
                self.assertEqual(err.getvalue(),
                                 f"research registry FAIL: registry: wrong fields; {expected}\n")


    def test_json_syntax_failure_names_fixed_file_without_content(self):
        paths = ("research/registry.json", "research/roadmap.json", "research/issue_relationships.json")
        malformed = '{\n  "synthetic_note": }\n'
        for label in paths:
            def read(path, *, encoding):
                name = path.relative_to(ROOT).as_posix()
                self.assertIn(name, paths)
                self.assertEqual(encoding, "utf-8")
                return malformed if name == label else "{}"

            with self.subTest(label=label), patch("sys.argv", ["verify_research_registry"]), patch.object(
                Path, "read_text", autospec=True, side_effect=read
            ), patch("reproduction.verify_research_registry.validate", side_effect=_check_metadata), patch(
                "reproduction.verify_research_registry.local_file", side_effect=lambda root, name: root / name
            ), patch("reproduction.verify_research_registry.check_roadmap") as roadmap, patch(
                "reproduction.verify_research_registry.check_development_evidence"
            ) as evidence, redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()) as err:
                self.assertEqual(main(), 1)
            roadmap.assert_not_called()
            evidence.assert_not_called()
            self.assertEqual(output.getvalue(), "")
            self.assertEqual(err.getvalue(),
                             f"research registry FAIL: {label}: invalid JSON at line 2, column 21\n")


class RoadmapTests(unittest.TestCase):
    def setUp(self):
        self.registry = load(ROOT)
        self.rows = json.loads((ROOT / "research/roadmap.json").read_text(encoding="utf-8"))
        self.graph = json.loads((ROOT / "research/issue_relationships.json").read_text(encoding="utf-8"))

    def check(self):
        check_roadmap(self.rows, self.registry, self.graph)

    def test_aliases_not_decisions(self):
        self.rows["items"].reverse()
        self.check()
        by_id = {r["id"]: r for r in self.rows["items"]}
        self.assertIn("LS-BINDING", by_id["R02"]["context"])
        self.assertEqual(by_id["R05"]["context"], [])
        self.assertEqual(self.rows["decision"], "UNRESOLVED")

    def test_alias_omission_duplicate_swap(self):
        original = self.rows["items"]
        for change in ("omit", "duplicate", "swap", "float"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                rows = self.rows["items"] = deepcopy(original)
                if change == "omit":
                    rows.pop()
                elif change == "duplicate":
                    rows.append(rows[0])
                elif change == "swap":
                    rows[2]["issue"], rows[3]["issue"] = rows[3]["issue"], rows[2]["issue"]
                else:
                    rows[0]["issue"] = 77.0
                self.check()

    def test_unrelated_missing_or_duplicate_context(self):
        first = self.rows["items"][0]
        original = first["context"]
        for change in (original + ["LS-CD"], original[1:], original * 2):
            with self.subTest(context=change), self.assertRaises(ValueError):
                first["context"] = change
                self.check()

    def test_no_implicit_promotion(self):
        for key, value in (("proposal", "EXECUTED"), ("decision", "SUPPORTED"),
                           ("adoption", "ACCEPTED"), ("implemented", True)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_roadmap({**self.rows, key: value}, self.registry, self.graph)

    def test_graph_drift(self):
        for key in ("hard_dependencies", "scoped_dependencies", "condition"):
            graph = deepcopy(self.graph)
            if key == "hard_dependencies":
                graph[key]["122"].remove(75)
            elif key == "condition":
                next(r for r in graph["scoped_dependencies"] if r["requires"] == 119)["condition"] = "always"
            else:
                graph[key].pop()
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_roadmap(self.rows, self.registry, graph)


class ResearchRegistryTests(unittest.TestCase):
    def setUp(self):
        self.data = load(ROOT)

    def test_current_registry(self):
        validate(ROOT, self.data)

    def test_hme_source_and_plan_boundaries(self):
        text = (ROOT / "docs/hme.md").read_text(encoding="utf8")
        plan = json.loads(text.split("~~~json")[1].split("~~~")[0])
        h = {x["id"]: x for x in self.data["hypotheses"]}
        c = {x["id"]: x for x in self.data["claims"]}
        for field, value in (("sha256", "0" * 64), ("independently_verified", True),
                             ("author_reports", [])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_hme(dict(plan, source={**plan["source"], field: value}), h, c)
        for field, value in (("manifest", "run"), ("result", "success"), ("acceptance", "ACCEPTED"),
                             ("controls", ""), ("issue", 110)):
            changed = deepcopy(plan)
            changed["plans"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_hme(changed, h, c)
        self.rejected(lambda d: next(x for x in d["claims"] if x["id"] == "LS-HME-E").update(issues=[109]))
        self.rejected(lambda d: next(x for x in d["architecture"] if x["id"] == "A-HME")["issues"].remove(49))

    def test_rows_adoption_and_pin(self):
        self.rejected(lambda d: next(x for x in d["acceptance"] if x["component"] == "A-ROWS").update(status="PENDING"))
        self.rejected(lambda d: self.experiment(d, "E-ROWS")["artifacts"][0].update(execution_commit="0"*40))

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

    def test_report_execution_swap(self):
        for ident in ("E-POINT", "E-CUTS"):
            with self.subTest(ident=ident):
                data = deepcopy(self.data)
                first, second = [a for a in self.experiment(data, ident)["artifacts"]
                                 if a["version_source"] == "REPORT"]
                first["execution_commit"], second["execution_commit"] = (
                    second["execution_commit"], first["execution_commit"])
                with self.assertRaisesRegex(ValueError, "artifact execution contract mismatch"):
                    validate(ROOT, data)

    def test_report_execution_downgrade(self):
        data = deepcopy(self.data)
        self.experiment(data, "E-POINT")["artifacts"][0].update(
            version_source="UNRECORDED", execution_commit=None)
        with self.assertRaisesRegex(ValueError, "missing required REPORT"):
            validate(ROOT, data)

    def test_report_execution_omission(self):
        data = deepcopy(self.data)
        self.experiment(data, "E-CUTS")["artifacts"].pop()
        with self.assertRaisesRegex(ValueError, "missing required REPORT"):
            validate(ROOT, data)

    def test_full_report_citation(self):
        version = "1234567" + "a" * 33
        check_report_execution("execution 1234567", version, "test")
        check_report_execution("execution " + version, version, "test")
        wrong = "1234567" + "b" * 33
        for text in (wrong, "1234567 " + wrong):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "conflicting"):
                check_report_execution(text, version, "test")

    def test_unrecorded_execution_head_not_null(self):
        self.rejected(lambda d: self.experiment(d, "E-STAGEA")["artifacts"][0].update(execution_commit="0"*40))

    def test_plan_with_result_artifact(self):
        data = deepcopy(self.data)
        self.experiment(data, "E-HME").update(artifacts=self.experiment(data, "E-PHASE5")["artifacts"])
        with self.assertRaisesRegex(ValueError, "E-HME: plan"):
            validate(ROOT, data)

    def test_plan_only_cannot_support_hypothesis(self):
        data = deepcopy(self.data)
        next(h for h in data["hypotheses"] if h["id"] == "H-CENTRAL").update(status="SUPPORTED", evidence=["E-HME"])
        with self.assertRaisesRegex(ValueError, "H-CENTRAL: resolved without evidence"):
            validate(ROOT, data)

    def test_stage_c_decision_required(self):
        data = deepcopy(self.data)
        self.experiment(data, "E-STAGEC")["decision"] = None
        with self.assertRaisesRegex(ValueError, "E-STAGEC: required decision binding"):
            validate(ROOT, data)

    def test_plan_only_cannot_support_observation(self):
        self.rejected(lambda d: next(c for c in d["claims"] if c["id"] == "LS-DIRECT").update(evidence=["E-HME"]))

    def test_plan_only_cannot_support_acceptance(self):
        self.rejected(lambda d: next(c for c in d["acceptance"] if c["component"] == "A-DIRECT").update(evidence=["E-HME"]))

    def test_phase5_acceptance_requires_its_own_evidence(self):
        for section, key, name in (("acceptance", "component", "A-DIRECT"),
                                   ("claims", "id", "LS-DIRECT")):
            data = deepcopy(self.data)
            row = next(r for r in data[section] if r[key] == name)
            row["evidence"] = ["E-POINT"]  # another result for the same component
            with self.subTest(section=section), self.assertRaisesRegex(ValueError, "Phase 5"):
                validate(ROOT, data)
            row["evidence"].append("E-PHASE5")
            validate(ROOT, data)

    def test_phase5_acceptance_keeps_both_execution_heads(self):
        for suffix in ("first", "reviewed"):
            for action in ("remove", "downgrade"):
                data = deepcopy(self.data)
                rows = self.experiment(data, "E-PHASE5")["artifacts"]
                item = next(r for r in rows if r["path"].endswith(f"integration-{suffix}.json"))
                if action == "remove":
                    rows.remove(item)
                else:
                    item.update(version_source="UNRECORDED", execution_commit=None)
                with self.subTest(run=suffix, action=action), self.assertRaisesRegex(ValueError, "Phase 5"):
                    validate(ROOT, data)

    def test_decision_mismatch(self):
        self.rejected(lambda d: next(h for h in d["hypotheses"] if h["id"] == "H-CD").update(status="SUPPORTED"))

    def test_required_decision_removed(self):
        data = deepcopy(self.data)
        self.experiment(data, "E-STAGEB")["decision"] = None
        with self.assertRaisesRegex(ValueError, "required decision binding"):
            validate(ROOT, data)

    def test_required_decision_reassigned(self):
        for field, value in (("hypothesis", "H-DEPTH"),
                             ("artifact_path", "results/transfer-v2.json")):
            with self.subTest(field=field):
                data = deepcopy(self.data)
                self.experiment(data, "E-STAGEB")["decision"][field] = value
                with self.assertRaisesRegex(ValueError, "required decision binding"):
                    validate(ROOT, data)

    def test_required_stage_b_claim_reassigned(self):
        data = deepcopy(self.data)
        next(c for c in data["claims"] if c["id"] == "LS-CD")["hypothesis"] = "H-DEPTH"
        with self.assertRaisesRegex(ValueError, "required Stage B claim binding"):
            validate(ROOT, data)

    def test_decision_claims_allow_additional_citations(self):
        claims = {c["id"]: c for c in self.data["claims"]}
        check_decision_claims(claims)
        claims["LS-DEPTH"]["evidence"].append("E-STAGEB")
        check_decision_claims(claims)

    def test_same_status_claim_swaps(self):
        for left, right in (("LS-DEPTH", "LS-CENTRAL"), ("LS-BINDING", "LS-FRONTIER")):
            with self.subTest(left=left):
                data = deepcopy(self.data)
                claims = {c["id"]: c for c in data["claims"]}
                a, b = claims[left], claims[right]
                self.assertEqual(a["status"], b["status"])
                for field in ("component", "hypothesis", "evidence"):
                    a[field], b[field] = b[field], a[field]
                with self.assertRaisesRegex(ValueError, left + ": required .* claim binding"):
                    validate(ROOT, data)

    def test_required_claim_or_citation_missing(self):
        for name in ("LS-CD", "LS-DEPTH", "LS-BINDING"):
            with self.subTest(name=name):
                claims = {c["id"]: c for c in deepcopy(self.data["claims"])}
                claims[name]["evidence"] = ["E-PHASE5"]
                with self.assertRaisesRegex(ValueError, name + ": required"):
                    check_decision_claims(claims)
                del claims[name]
                with self.assertRaisesRegex(ValueError, name + ": required"):
                    check_decision_claims(claims)

    def test_stage_d_requires_its_own_hypothesis_and_evidence(self):
        for case in ("swap", "hypothesis", "both", "claim", "issue"):
            data = deepcopy(self.data)
            claims = {c["id"]: c for c in data["claims"]}
            claim, other = claims["LS-DEEPEN"], claims["LS-FRONTIER"]
            hyp = next(h for h in data["hypotheses"] if h["id"] == "H-DEEPEN")
            if case == "swap":
                self.assertEqual(claim["status"], other["status"])
                self.assertEqual(claim["component"], other["component"])
                for key in ("hypothesis", "evidence"):
                    claim[key], other[key] = other[key], claim[key]
            elif case == "hypothesis":
                hyp["evidence"] = ["E-FRONTIER"]
                claim["evidence"].append("E-FRONTIER")
            elif case == "both":
                hyp["evidence"] = claim["evidence"] = ["E-FRONTIER"]
            elif case == "claim":
                claim["evidence"] = ["E-FRONTIER"]
            else:
                hyp["issues"] = claim["issues"] = [44]
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "LS-DEEPEN:"):
                validate(ROOT, data)

    def test_stage_d_retains_report_and_unrecorded_artifacts(self):
        for case in ("report", "decision.json", "selection.json"):
            data = deepcopy(self.data)
            report = self.experiment(data, "E-STAGED")
            if case == "report":
                other = self.experiment(data, "E-FRONTIER")
                for key in ("path", "blob_sha", "snapshot"):
                    report[key], other[key] = other[key], report[key]
            else:
                report["artifacts"] = [a for a in report["artifacts"] if not a["path"].endswith(case)]
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "required Stage D"):
                validate(ROOT, data)

    def test_stage_d_cannot_borrow_stage_b_decision(self):
        report = self.experiment(self.data, "E-STAGED")
        stage_b = self.experiment(self.data, "E-STAGEB")
        path = stage_b["decision"]["artifact_path"]
        report["artifacts"].append(next(a for a in stage_b["artifacts"] if a["path"] == path))
        report["decision"] = {"hypothesis": "H-DEEPEN", "artifact_path": path}
        with self.assertRaisesRegex(ValueError, "required Stage D"):
            validate(ROOT, self.data)

    def test_stage_d_allows_corroborating_citations(self):
        claim = next(c for c in self.data["claims"] if c["id"] == "LS-DEEPEN")
        hyp = next(h for h in self.data["hypotheses"] if h["id"] == "H-DEEPEN")
        claim["evidence"].append("E-STAGEC")
        validate(ROOT, self.data)
        hyp["evidence"].append("E-STAGEC")
        validate(ROOT, self.data)

    def test_decision_artifact_not_pinned(self):
        self.rejected(lambda d: self.experiment(d, "E-STAGEB")["decision"].update(artifact_path="results/transfer-v2.json"))

if __name__ == "__main__":
    unittest.main()
