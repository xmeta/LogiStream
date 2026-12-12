import importlib.util
import unittest

from reproduction.learning_pilot import KINDS, SEEDS, summarize


class LearningProtocol(unittest.TestCase):
    def test_archived(self):
        from pathlib import Path
        from reproduction.check_pilot import check
        check(Path(__file__).resolve().parents[1] / "results/pilot-v1")

    def test_incomplete_or_unpaired_records_rejected(self):
        rows = []
        for kind in KINDS:
            for seed in SEEDS:
                for lm in (True, False):
                    metrics = ({n: dict(bpb=1., perplexity=2.) for n in ("32", "128")} if lm else
                               {name: dict(correct=100) for name in ("iid", "held", "swap", "random", "long")})
                    rows.append(dict(kind=kind, seed=seed, lm=lm, metrics=metrics, seconds=1.,
                                     weights="ab"*32, data="a", curve=[1.]*(30 if lm else 100)))
        self.assertEqual(summarize(rows)["interval"], [0., 0.])
        for bad in (rows[:-1], rows + rows[:1], rows[:-1] + [dict(rows[-1], data="b")]):
            with self.assertRaises(ValueError):
                summarize(bad)


@unittest.skipUnless(importlib.util.find_spec("torch"), "optional CPU experiment")
class LearningTests(unittest.TestCase):
    def test_causal_prefix(self):
        import torch
        from logistream.experiments.learning import Sequence
        torch.set_num_threads(1)
        for kind in KINDS:
            model = Sequence(kind, True).eval()
            x = torch.arange(20).view(1, -1)
            torch.manual_seed(8)
            first = model(x)
            x[:, 12:] += 100
            torch.manual_seed(8)
            second = model(x)
            torch.testing.assert_close(first[:, :12], second[:, :12], atol=1e-6, rtol=0)

    def test_split_and_exact_memory(self):
        from logistream.experiments.learning import episodes, retrieve
        for name in ("train", "held", "iid", "swap", "long"):
            keys, values, target = episodes(55, name)
            if name == "held":
                self.assertTrue((keys[:, -1] == 15).all())
            if name == "train":
                self.assertFalse((keys == 15).any())
            self.assertTrue((retrieve(keys, values, "exact") == target).all())
            for policy in ("frequency", "lru", "novelty"):
                result = retrieve(keys, values, policy)
                self.assertTrue(((result == -1) | (result == target)).all())
