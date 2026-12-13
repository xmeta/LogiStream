import copy
import json
import unittest

from reproduction.verify_issue_relationships import DEFAULT, scoped_cycle_warning, unique_keys, validate


class IssueRelationshipsTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(DEFAULT.read_text(encoding="utf-8"))

    def test_current_graph(self):
        self.assertEqual(validate(self.data), (29, 7, 12))

    def reject(self, change):
        data = copy.deepcopy(self.data)
        change(data)
        with self.assertRaises(ValueError):
            validate(data)

    def test_multiple_parents(self):
        self.reject(lambda d: d["parents"]["86"].append(72))

    def test_parent_cycle(self):
        self.reject(lambda d: d["parents"].update({"72": [71]}))

    def test_dependency_cycle(self):
        self.reject(lambda d: d["hard_dependencies"].update({"77": [115]}))

    def test_combined_cycle(self):
        self.reject(lambda d: d["hard_dependencies"].update({"72": [71]}))

    def test_duplicate_edge(self):
        self.reject(lambda d: d["hard_dependencies"]["122"].append(77))

    def test_self_edge(self):
        self.reject(lambda d: d["parents"]["71"].append(71))

    def test_bad_id(self):
        self.reject(lambda d: d["parents"]["71"].append(True))

    def test_missing_condition(self):
        self.reject(lambda d: d["scoped_dependencies"][0].update(condition=""))

    def test_duplicate_scoped_edge(self):
        self.reject(lambda d: d["scoped_dependencies"].append(d["scoped_dependencies"][0]))

    def test_scoped_unconditional_conflict(self):
        self.reject(lambda d: d["hard_dependencies"].update({"75": [119]}))

    def test_duplicate_json_key(self):
        with self.assertRaises(ValueError):
            json.loads('{"a":1,"a":2}', object_pairs_hook=unique_keys)

    def test_unknown_root_field(self):
        self.reject(lambda d: d.update(extra="unknown"))

    def test_current_scoped_graph_no_warning(self):
        validate(self.data)
        self.assertIsNone(scoped_cycle_warning(self.data))

    def test_mandatory_plus_conditional_cycle_warns(self):
        self.data["hard_dependencies"]["119"].append(75)
        validate(self.data)
        warning = scoped_cycle_warning(self.data)
        self.assertIn("#75 -> #119 -> #75", warning)
        self.assertIn("condition compatibility not evaluated", warning)

    def test_conditional_only_cycle_warns(self):
        self.data["scoped_dependencies"].extend([
            {"issue": 200, "requires": 201, "condition": "A"},
            {"issue": 201, "requires": 200, "condition": "not A"},
        ])
        validate(self.data)
        self.assertIn("#200 -> #201 -> #200", scoped_cycle_warning(self.data))

    def test_parent_completion_plus_scoped_cycle_warns(self):
        self.data["scoped_dependencies"].append(
            {"issue": 72, "requires": 71, "condition": "integration only"})
        validate(self.data)
        self.assertIn("#71 -> #72 -> #71", scoped_cycle_warning(self.data))
