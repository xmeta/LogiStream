from contextlib import redirect_stderr, redirect_stdout
import copy
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reproduction.verify_issue_relationships import DEFAULT, main, scoped_cycle_warning, unique_keys, validate


class SyntheticDepthTests(unittest.TestCase):
    def setUp(self):
        self.depth = sys.getrecursionlimit() + 25
        self.data = {
            "schema_version": 1, "scope": "synthetic project dependency chain",
            "parents": {}, "hard_dependencies": {str(i): [i + 1] for i in range(self.depth, 0, -1)},
            "scoped_dependencies": [],
        }

    def test_long_acyclic_chain_passes_cli(self):
        with patch.object(Path, "read_text", autospec=True, return_value=json.dumps(self.data)) as read:
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
                main()
        read.assert_called_once_with(DEFAULT, encoding="utf-8")
        self.assertEqual(out.getvalue(), f"validated 0 parent links, {self.depth} mandatory dependencies, "
                         "0 scoped dependencies (offline)\n")
        self.assertEqual(err.getvalue(), "")

    def test_deep_mandatory_cycle_has_closed_witness(self):
        self.data["hard_dependencies"][str(self.depth + 1)] = [self.depth - 1]
        witness = f"#{self.depth - 1} -> #{self.depth} -> #{self.depth + 1} -> #{self.depth - 1}"
        with self.assertRaises(ValueError) as caught:
            validate(self.data)
        self.assertEqual(str(caught.exception), f"hard_dependencies: cycle: {witness}")

    def test_first_sorted_cycle_retains_conditional_labels(self):
        self.data["parents"] = {"1": [4]}
        self.data["hard_dependencies"] = {"10": [11], "4": [9], "1": [7], "7": [8]}
        scoped = self.data["scoped_dependencies"]
        scoped.extend([{"issue": 9, "requires": 4, "condition": "A"},
                       {"issue": 8, "requires": 7, "condition": "B"}])
        scoped.append({"issue": 11, "requires": 10, "condition": "C"})
        self.assertEqual(validate(self.data), (1, 4, 3))
        self.assertEqual(scoped_cycle_warning(self.data),
                         "potential conditional dependency cycle (all scoped edges assumed active; "
                         "condition compatibility not evaluated): #4 -> #9 -> #4 "
                         "[edges: mandatory, conditional]")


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
        self.assertIn("[edges: conditional, mandatory]", warning)
        self.assertIn("condition compatibility not evaluated", warning)

    def test_conditional_only_cycle_warns(self):
        self.data["scoped_dependencies"].extend([
            {"issue": 200, "requires": 201, "condition": "A"},
            {"issue": 201, "requires": 200, "condition": "not A"},
        ])
        validate(self.data)
        self.assertIn("#200 -> #201 -> #200 [edges: conditional, conditional]", scoped_cycle_warning(self.data))

    def test_parent_completion_plus_scoped_cycle_warns(self):
        self.data["scoped_dependencies"].append(
            {"issue": 72, "requires": 71, "condition": "integration only"})
        validate(self.data)
        self.assertIn("#71 -> #72 -> #71 [edges: parent-completion, conditional]", scoped_cycle_warning(self.data))

    def test_overlapping_parent_and_dependency_edge(self):
        self.data["hard_dependencies"].setdefault("71", []).append(72)
        self.data["scoped_dependencies"].append(
            {"issue": 72, "requires": 71, "condition": "integration only"})
        validate(self.data)
        self.assertIn("[edges: parent-completion+mandatory, conditional]",
                      scoped_cycle_warning(self.data))

    def test_cli_warning_and_failure(self):
        # Exercise the actual entry point against a temporary graph, never the registry.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph = root / "research" / DEFAULT.name
            script = root / "reproduction" / "verify_issue_relationships.py"
            graph.parent.mkdir()
            script.parent.mkdir()
            script.write_bytes((DEFAULT.parents[1] / "reproduction" / script.name).read_bytes())

            def check_graph():
                graph.write_text(json.dumps(self.data), encoding="utf-8")
                return subprocess.run([sys.executable, "-I", str(script)],
                                      capture_output=True, text=True, timeout=10)

            clean = check_graph()
            self.assertEqual(clean.returncode, 0, clean.stderr)
            self.assertEqual(clean.stderr, "")
            self.data["hard_dependencies"]["119"].append(75)
            warning = check_graph()
            self.assertEqual(warning.returncode, 0, warning.stderr)
            self.assertIn("WARNING:", warning.stderr)
            self.assertIn("#75 -> #119 -> #75 [edges: conditional, mandatory]", warning.stderr)
            self.data["hard_dependencies"]["77"] = [115]
            failure = check_graph()
            self.assertNotEqual(failure.returncode, 0)
            self.assertIn("hard_dependencies: cycle:", failure.stderr)
            self.assertEqual(failure.stdout, "")
