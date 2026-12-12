import importlib.util
import json
from pathlib import Path
import unittest

from reproduction.check_compact import summarize


class Archive(unittest.TestCase):
    def test_measurements(self):
        root = Path(__file__).resolve().parents[1] / "results"
        rows = list(map(json.loads, (root / "compact-v1.jsonl").read_bytes().splitlines()))
        fits = list(map(json.loads, (root / "pilot-v1/role.jsonl").read_bytes().splitlines()))
        report = summarize(rows, fits)
        for variant in report.values():
            self.assertEqual(variant["changed"], 0)
            self.assertLessEqual(variant["max_error"], 1e-4)
        with self.assertRaises(ValueError):
            summarize(rows[:-1], fits)
        rows[0]["timings"]["1-iid"]["gram"].pop()
        with self.assertRaises(ValueError):
            summarize(rows, fits)


@unittest.skipUnless(importlib.util.find_spec("torch"), "optional CPU experiment")
class Projection(unittest.TestCase):
    def test_all_queries(self):
        import torch
        from logistream.experiments.learning import Sequence
        from logistream.experiments.compact import CompactRecall
        torch.manual_seed(987)
        model = Sequence("role").eval()
        for gram in (False, True):
            frozen = CompactRecall(model, gram=gram)
            for length in (0, 1, 128):
                ids = torch.randint(16, (16, length + 1))
                values = torch.randint(8, ids.shape)
                ids[:, -1] = torch.arange(16)
                values[:, -1] = 8
                torch.testing.assert_close(model(ids, values), frozen(ids, values), atol=1e-5, rtol=0)
            before = frozen(ids, values)
            with torch.no_grad():
                model.out.bias.add_(1)
            self.assertTrue(torch.equal(before, frozen(ids, values)))

    def test_invalid_inputs(self):
        import torch
        from logistream.experiments.compact import CompactRecall
        from logistream.experiments.learning import Sequence
        for model in (Sequence("role"), Sequence("role", True).eval(), Sequence("shared").eval()):
            with self.assertRaises(ValueError):
                CompactRecall(model)
        frozen = CompactRecall(Sequence("role").eval())
        for ids, vals in (([-1], [8]), ([16], [8]), ([1], [2]), ([0, 1], [8, 8]), ([0], [8, 8])):
            with self.assertRaises(ValueError):
                frozen(torch.tensor([ids]), torch.tensor([vals]))
