from copy import deepcopy
import json
from pathlib import Path
import unittest

from reproduction.platform_replay import compare, verify


class PlatformReplay(unittest.TestCase):
    def test_saved_archives(self):
        root = Path(__file__).resolve().parents[1] / "results"
        folders = sorted(root.glob("platform-*"))
        self.assertGreaterEqual(len(folders), 2)
        trees = {folder.name: verify(folder, root)["tree"] for folder in folders}
        # The original Windows/Linux pair was produced from one source tree.
        self.assertEqual(trees["platform-win"], trees["platform-linux"])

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
