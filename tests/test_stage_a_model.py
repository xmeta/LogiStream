import importlib.util
import unittest

from logistream.core.proof_tasks import Config, generate, least_model
from logistream.core.semantic_core import Snapshot

HAS_TORCH = importlib.util.find_spec('torch') is not None


@unittest.skipUnless(HAS_TORCH, 'optional PyTorch pilot')
class TestStageAModel(unittest.TestCase):
    def setUp(self):
        import torch
        from logistream.experiments import stage_a_model
        self.torch, self.m = torch, stage_a_model

    def test_parameter_count_matches_manifest(self):
        self.assertEqual(sum(p.numel() for p in self.m.Recurrent().parameters()), 17057)

    def test_features_ignore_constant_names(self):
        # Inputs carry no constant identity: a renamed copy has the same feature rows.
        t = generate('dev', 0)
        ren = {f'c{i}': f'c{(i * 7 + 3) % 10}' for i in range(10)}
        r = lambda a: (a[0],) + tuple(ren[c] for c in a[1:])
        s2 = Snapshot(0, frozenset(map(r, t.snapshot.facts)),
                      tuple((r(h), tuple(map(r, b))) for h, b in t.snapshot.rules))
        x, head, body = self.m.features(t)
        x2, _, _ = self.m.features(type(t)(t.split, t.seed, t.config, s2, r(t.query)))
        self.assertEqual(x.shape[1], 10)
        self.assertEqual(len(head), len(t.snapshot.rules))
        self.assertEqual(sorted(map(tuple, x.tolist())), sorted(map(tuple, x2.tolist())))

    def test_targets_are_useful_derivable_slice_rules(self):
        for i in range(30):
            t = generate('dev', i, Config(depth=4, constants=14))
            model = least_model(t.snapshot)
            for useful, (h, b) in zip(self.m.target(t), t.snapshot.rules):
                if useful:
                    self.assertTrue(h in model and all(a in model for a in b))

    def test_batch_equals_single_and_shared_depth(self):
        torch = self.torch
        torch.manual_seed(0)
        model = self.m.Recurrent().eval()
        tasks = [generate('dev', i, c) for i, c in enumerate(self.m.GRID)]
        x, head, body, _, owner = self.m.batch(tasks, labels=False)
        with torch.no_grad():
            joint = model(x, head, body, 4)
            for k, t in enumerate(tasks):
                single = self.m.scores(model, t, (1, 4))
                for r in (1, 4):
                    self.assertTrue(torch.allclose(joint[r - 1][owner == k].double(),
                                                   torch.tensor(single[r], dtype=torch.float64), atol=1e-5))
            # Shared block: depth-2 logits are a prefix of depth-4 logits.
            short = model(x, head, body, 2)
            self.assertTrue(torch.equal(short[1], joint[1]))

    def test_save_load_roundtrip(self):
        import tempfile, os
        model = self.m.Recurrent()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'w.npz')
            self.m.save(model, path)
            self.assertEqual(self.m.weights_sha(self.m.load(path)), self.m.weights_sha(model))

    def test_selection_rule_tiebreak(self):
        rows = [{'route': 'model', 'variant': v, 'depth': r, 'accuracy': a}
                for v, r, a in (('final', 4, .7), ('perdepth', 2, .7), ('final', 2, .7), ('final', 8, .6))]
        self.assertEqual(self.m.select(rows)['variant'], 'final')
        self.assertEqual(self.m.select(rows)['depth'], 2)


if __name__ == '__main__':
    unittest.main()
