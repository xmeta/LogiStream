"""Replay #138's deterministic evidence, never its machine-specific timings."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from reproduction.index_reuse import study


RESULT = Path(__file__).resolve().parents[1] / "results" / "index-reuse.json"
QUERIES = {"same-1": 24, "same-4": 96, "same-16": 384,
           "facts-16": 384, "reorder-16": 384, "edit-16": 384}


class IndexReuseReplayTest(unittest.TestCase):
    def assertReplay(self, record, replay):
        for data in (record, replay):
            self.assertEqual(data["base"], "aa6fcac4a5993030fc0c22af2b3541f3b292b389")
            self.assertEqual(data["cases"], [18800, 18824])
            self.assertEqual(data["trials"], 4)
            for n in [*data["cases"], data["trials"]]:
                self.assertIs(type(n), int)
            self.assertEqual({k: v["queries"] for k, v in data["groups"].items()}, QUERIES)
        for name in QUERIES:
            saved, live = record["groups"][name], replay["groups"][name]
            self.assertRegex(saved["sha256"], r"^[0-9a-f]{64}\Z", name)
            self.assertEqual(saved["sha256"], live["sha256"], name)
            self.assertEqual(saved["counts"], live["counts"], name)
            for row in (saved, live):
                self.assertIs(type(row["queries"]), int, name)
                for value in row["counts"].values():
                    self.assertIs(type(value), int, name)

    def test_reference_replay(self):
        self.assertReplay(json.loads(RESULT.read_text(encoding="utf-8")), study())

    def test_evidence_drift(self):
        original = json.loads(RESULT.read_text(encoding="utf-8"))
        changed = deepcopy(original)
        changed["system"] = "other"
        changed["groups"]["same-1"].pop("median_us", None)
        self.assertReplay(changed, original)
        for field in ("counts", "sha256", "missing", "extra"):
            with self.subTest(field=field):
                groups = deepcopy(original["groups"])
                if field == "counts":
                    groups["same-1"]["counts"]["PROVED"] += 1
                elif field == "sha256":
                    groups["same-1"]["sha256"] = "0" * 64
                elif field == "missing":
                    del groups["same-1"]
                else:
                    groups["extra"] = groups["same-1"]
                with self.assertRaises(AssertionError):
                    self.assertReplay(dict(original, groups=groups), original)
