import math
import random
import unittest

from logistream.core.guided_search import search
from logistream.core.proof_tasks import Config, SPLITS, generate, oracle, shape
from logistream.core.semantic_core import Snapshot, verify

A, B, C, D, Q = (('likes', 'a', x) for x in 'bcdeq')


def snap(facts, rules):
    return Snapshot(0, frozenset(facts), tuple(rules))


def expected(t):
    return 'VERIFIED' if oracle(t.snapshot, t.query) else 'NONDERIVED'


class TestGenerator(unittest.TestCase):
    def test_deterministic_and_split_disjoint(self):
        self.assertEqual(generate('dev', 3).fingerprint, generate('dev', 3).fingerprint)
        prints = {s: {generate(s, i).fingerprint for i in range(200)} for s in SPLITS}
        self.assertFalse(prints['train'] & prints['dev'])
        self.assertFalse(prints['train'] & prints['test'])
        self.assertFalse(prints['dev'] & prints['test'])

    def test_no_renamed_copies_across_splits(self):
        for cfg in (Config(depth=2), Config(depth=4, constants=14)):
            train = {shape(t.snapshot, t.query) for t in (generate('train', i, cfg) for i in range(1000))}
            for split in ('dev', 'test'):
                held = [generate(split, i, cfg) for i in range(200)]
                self.assertFalse(train & {shape(t.snapshot, t.query) for t in held})

    def test_shape_ignores_constant_names(self):
        t = generate('dev', 0)
        ren = {f'c{i}': f'c{(i * 7 + 3) % 10}' for i in range(10)}
        r = lambda a: (a[0],) + tuple(ren[c] for c in a[1:])
        s2 = snap({r(f) for f in t.snapshot.facts}, [(r(h), tuple(map(r, b))) for h, b in t.snapshot.rules])
        self.assertEqual(shape(s2, r(t.query)), shape(t.snapshot, t.query))
        self.assertNotEqual(shape(t.snapshot, t.query), shape(generate('dev', 1).snapshot, t.query))

    def test_balanced_labels(self):
        labels = [oracle(t.snapshot, t.query) for t in (generate('train', i) for i in range(400))]
        self.assertTrue(0.4 < sum(labels) / len(labels) < 0.6)

    def test_rejects_bad_input(self):
        for args in (('val', 0), ('dev', -1), ('dev', True), ('dev', 10**6)):
            with self.assertRaises(ValueError):
                generate(*args)
        with self.assertRaises(ValueError):
            generate('dev', 0, Config(constants=2, depth=6))


class TestSearch(unittest.TestCase):
    def test_matches_oracle_under_any_order(self):
        cfgs = (Config(), Config(depth=4, constants=14), Config(distractors=4, constants=14))
        for k, cfg in enumerate(cfgs):
            for i in range(60):
                t = generate('dev', i, cfg)
                rng = random.Random(i)
                for order in (None, lambda s, ids: [rng.random() for _ in ids],
                              lambda s, ids: [-x for x in ids]):
                    for fair in (0, 3):
                        r = search(t.snapshot, t.query, order, budget=10**6, fair_every=fair)
                        self.assertEqual(r.status, expected(t))
                        if r.status == 'VERIFIED':
                            self.assertTrue(verify(t.snapshot, t.snapshot.identity, t.query,
                                                   r.proof, len(r.proof)))

    def test_budget_and_zero_budget(self):
        s = snap({A}, [(B, (A,)), (C, (B,)), (Q, (C,))])
        self.assertEqual(search(s, Q, budget=0).status, 'UNKNOWN')
        self.assertEqual(search(s, Q, budget=2).reason, 'budget')
        r = search(s, Q, budget=3)
        self.assertEqual((r.status, r.firings), ('VERIFIED', 3))
        self.assertEqual(search(s, A, budget=0).status, 'VERIFIED')  # fact needs no firing

    def test_nonderived_only_after_saturation(self):
        s = snap({A}, [(B, (A,)), (Q, (B, D))])
        self.assertEqual(search(s, Q, budget=1).status, 'NONDERIVED')
        s = snap({A}, [(B, (A,)), (C, (B,)), (Q, (C, D))])
        self.assertEqual(search(s, Q, budget=1).status, 'UNKNOWN')

    def test_cycle_and_duplicate_heads(self):
        s = snap({A}, [(B, (A,)), (C, (B,)), (B, (C,)), (Q, (B,)), (Q, (C,))])
        for order in (None, lambda st, ids: [1.0] * len(ids)):
            r = search(s, Q, order, budget=10)
            self.assertEqual(r.status, 'VERIFIED')
        self.assertEqual(search(snap({A}, [(B, (C,)), (C, (B,))]), Q, budget=10).status, 'NONDERIVED')

    def test_scores_only_order(self):
        s = snap({A}, [(B, (A,)), (C, (A,)), (Q, (A,))])
        low = search(s, Q, lambda st, ids: [-i for i in ids], budget=10)
        high = search(s, Q, lambda st, ids: [i for i in ids], budget=10)
        self.assertEqual((low.firings, high.firings), (3, 1))
        tie = search(s, Q, lambda st, ids: [0.0] * len(ids), budget=1)
        self.assertEqual(tie.status, 'UNKNOWN')  # ties fire the lowest legal ID first

    def test_fair_interleave_overrides_scores(self):
        s = snap({A}, [(Q, (A,)), (B, (A,)), (C, (A,))])
        hide = lambda st, ids: [-10.0 if i == 0 else 0.0 for i in ids]
        self.assertEqual(search(s, Q, hide, budget=10).firings, 3)
        self.assertEqual(search(s, Q, hide, budget=10, fair_every=2).firings, 2)

    def test_bad_scores_abstain(self):
        s = snap({A}, [(Q, (A,)), (B, (A,))])
        for bad in ([math.nan, 0], [math.inf, 0], [0.0], ['x', 0], None, [True, 0],
                    ['1.5', 0], {0: 1, 1: 2}, [10**400, 0], [0, 0, 0], [1 + 0j, 0]):
            r = search(s, Q, lambda st, ids, bad=bad: bad, budget=5)
            self.assertEqual(r.status, 'UNKNOWN', bad)

        def endless(st, ids):
            while True:
                yield 0.0

        def boom(st, ids):
            raise RuntimeError('scorer bug')
        for order in (endless, boom):
            self.assertEqual(search(s, Q, order, budget=5).status, 'UNKNOWN')

    def test_order_cannot_mutate_search_state(self):
        s = snap({A}, [(B, (A,)), (Q, (B,))])
        for target in (Q, B):
            def tamper(st, ids, target=target):
                with self.assertRaises(AttributeError):
                    st.derived.add(target)
                return [0.0] * len(ids)
            self.assertEqual(search(s, Q, tamper, budget=10).status, 'VERIFIED')
        seen = []
        search(s, Q, lambda st, ids: seen.append(st.derived) or [0.0] * len(ids), budget=10)
        self.assertEqual(seen, [frozenset({A}), frozenset({A, B})])

    def test_budget_prefix_property(self):
        # stage_a_baselines derives every budget from one unbounded run.
        from logistream.experiments.stage_a_baselines import orders
        for i in range(30):
            t = generate('dev', i, Config(depth=4, constants=14))
            for name in ('fifo', 'random', 'overlap', 'slice'):
                full = search(t.snapshot, t.query, orders(t)[name], budget=10**9)
                for b in (0, full.firings - 1, full.firings):
                    if b < 0:
                        continue
                    r = search(t.snapshot, t.query, orders(t)[name], budget=b)
                    self.assertEqual(r.status, full.status if b >= full.firings else 'UNKNOWN')

    def test_rejects_invalid_arguments(self):
        s = snap({A}, [(Q, (A,))])
        for kw in (dict(budget=-1), dict(budget=1.0), dict(budget=True, fair_every=-1)):
            with self.assertRaises(ValueError):
                search(s, Q, **kw)
        with self.assertRaises(ValueError):
            search(s, ('likes', 'a'), budget=1)


if __name__ == '__main__':
    unittest.main()
