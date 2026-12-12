from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import unittest

from reproduction.platform_replay import compare


class PlatformReplay(unittest.TestCase):
    def test_both_archives(self):
        root = Path(__file__).resolve().parents[1] / "results"
        trees = set()
        for system in ("win", "linux"):
            folder = root / ("platform-" + system)
            manifest = json.loads((folder / "manifest.json").read_bytes())
            self.assertEqual(manifest["status"], "pass")
            trees.add(manifest["tree"])
            for followup, name in enumerate(("role-controls", "role-minimum")):
                expected = (root / (name + ".json")).read_bytes()
                actual = (folder / (name + ".json")).read_bytes()
                metrics = compare(json.loads(expected)["runs"], json.loads(actual), followup)
                self.assertEqual(manifest[name], dict(metrics, original=sha256(expected).hexdigest(),
                                                       replay=sha256(actual).hexdigest()))
        self.assertEqual(len(trees), 1)

    def test_drift_rejected(self):
        path = Path(__file__).resolve().parents[1] / "results/platform-linux/role-minimum.json"
        original = json.loads(path.read_bytes())
        for field in ("data", "weights", "correct", "banks"):
            replica = deepcopy(original)
            row = replica[0]["rows"][0]
            if field == "data":
                replica[0]["data"]["held"] = "changed"
            elif field == "weights":
                row["weights"][0][0] += 1e-6
            elif field == "correct":
                row["correct"]["iid"] -= 1
            else:
                replica[0]["setup"]["independent"]["banks"][0] ^= 1
            with self.assertRaises(ValueError):
                compare(original, replica, True)
