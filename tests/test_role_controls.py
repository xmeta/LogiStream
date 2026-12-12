import json
from pathlib import Path
import unittest

import numpy as np

from logistream.experiments.role_controls import designs, digest, inputs, minimum_interference, recall
from reproduction.role_controls import summary


class RoleControls(unittest.TestCase):
    def test_archives_and_pairing(self):
        folder = Path(__file__).resolve().parents[1] / "results"
        for followup, filename in enumerate(("role-controls.json", "role-minimum.json")):
            archive = json.loads((folder / filename).read_bytes())
            runs = archive["runs"]
            self.assertEqual(summary(runs, followup), archive["summary"])
            for run in runs:
                keys, routes = designs(run["seed"])
                for table, field in ((keys, "keys"), (routes, "routes")):
                    for key, matrix in table.items():
                        # libm and vector kernels can differ in the last bits.
                        if field == "routes" and key in ("role", "entity", "balanced", "flip"):
                            self.assertEqual(digest(matrix), run[field][key])
                        np.testing.assert_allclose(np.linalg.norm(matrix, axis=1), 1)
                for split, batch in inputs(run["seed"]).items():
                    self.assertEqual(digest(*batch), run["data"][split])
                    self.assertEqual(bool((batch[0] == 15).any()), split == "held")
                if followup:
                    for key, setup in run["setup"].items():
                        banks, workspace = minimum_interference(keys[key])
                        self.assertEqual(banks.argmax(1).tolist(), setup["banks"])
                        self.assertEqual(workspace, setup["workspace"])
            runs[0]["rows"].pop()
            with self.assertRaises(ValueError):
                summary(runs, followup)

    def test_orthogonal_dictionary_and_partition(self):
        keys = np.tile(np.eye(8), (2, 1))
        routing, _ = minimum_interference(keys)
        np.testing.assert_array_equal(routing[:8], 1 - routing[8:])
        self.assertEqual(int(routing[:, 0].sum()), 8)
        for batch in inputs(122).values():
            np.testing.assert_array_equal(recall(keys, routing, batch), np.eye(8)[batch[-1]])
        for bad in (keys * 2, keys[:8], keys + np.nan):
            with self.assertRaises(ValueError):
                minimum_interference(bad)

    def test_distinct_role_flips(self):
        _, routes = designs(123)
        flip = routes["flip"].argmax(1)
        self.assertEqual(int(flip[:8].sum()), 4)
        np.testing.assert_array_equal(flip[:8], 1 - flip[8:])
