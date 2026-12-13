import copy
import json
import unittest

from reproduction.verify_issue_relationships import DEFAULT, unique_keys, validate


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
