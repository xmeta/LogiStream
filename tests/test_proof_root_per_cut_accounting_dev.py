"""#206: a pooled origin count can reverse a two-frame byte comparison.

Only two LSRA/1 frames and one checked sidecar. Not a cross-version codec,
persistent storage total, retention policy or capacity comparison.
"""
from collections import Counter
from itertools import combinations
import unittest

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import admit, raw
from reproduction import proof_root_layouts_dev as frames
from reproduction import proof_root_manifest_dev as m
from reproduction import proof_root_sidecar_dev as sidecar


class PerCutAccounting(unittest.TestCase):
    def test_same_global_roots_opposite_local_pool_deltas(self):
        store = Ledger(":memory:")
        self.addCleanup(store.close)
        edges = (("a", "b"), ("b", "c"), ("c", "d"), ("d", "e"), ("e", "f"), ("f", "g"))
        events = tuple(event for i, edge in enumerate(edges)
                       for event in (raw(edge), admit(edge, 2*i + 1)))
        old = store.append(GENESIS, events)
        goal = ("ancestor", "a", "g")
        # Two families of four triples: ABC/ABD/ACD/BCD and ABE/ABF/AEF/BEF.
        bodies = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3),
                  (0, 1, 4), (0, 1, 5), (0, 4, 5), (1, 4, 5))
        rules = tuple((goal, tuple(("parent", *edges[j]) for j in body)) for body in bodies)
        all_roots = tuple(m.Root(i, tuple(m.Origin(2*j + 1, 2*j + 2) for j in body))
                          for i, body in enumerate(bodies))
        common = dict(ledger=store, query=goal, rules=rules)
        # Keep four roots per version. Each of the eight occurs exactly once
        # across cuts in all 70 assignments; global R=24 and global U=6.
        cuts = tuple(combinations(range(8), 4))
        prior = {ids: tuple(all_roots[i] for i in ids) for ids in cuts}
        history = {(ids, mode): frames.encode(mode, **common, tip=old, roots=prior[ids])
                   for ids in cuts for mode in frames.Layout}
        # A distinct pin without changing any live origin.
        tip = store.append(old, (raw(("g", "h")),))
        self.assertEqual(store.read(tip)[0].facts, store.read(tip, len(events))[0].facts)
        metadata = {}
        sizes = {}
        for ids in cuts:
            now = tuple(root for i, root in enumerate(all_roots) if i not in ids)
            for mode in frames.Layout:
                previous = history[ids, mode]
                current = frames.encode(mode, **common, tip=tip, roots=now)
                policy = dict(**common, tip=tip, history_version=len(events),
                              history_digest=old, historical_roots=prior[ids],
                              historical_frame=previous, current_roots=now, current_frame=current)
                index = sidecar.canonical(mode, **policy)
                self.assertTrue(sidecar.matches(index, mode, **policy))
                self.assertEqual(metadata.setdefault(ids, index), index)
                self.assertEqual(len(index), 1930)
                for frame, roots in ((previous, prior[ids]), (current, now)):
                    unique = len({j for root in roots for j in bodies[root.rule]})
                    delta = 0 if mode is frames.Layout.FLAT else 8 + 16*unique - 8*12
                    self.assertEqual(len(frame), 1144 + delta)
                sizes[ids, mode] = len(previous) + len(current) + len(index)
                if ids != cuts[0]:
                    # Same length and global fanout do not authorize another cut's index.
                    self.assertFalse(sidecar.matches(metadata[cuts[0]], mode, **policy))

        # Each frame pays its own count and table. With 12 references per
        # frame, 4 vs 6 local origins give 2*(8+16*U-8*12) = -48 vs +16.
        flat, shared = frames.Layout.FLAT, frames.Layout.INTERNED
        self.assertEqual({sizes[ids, flat] for ids in cuts}, {2*1144 + 1930})
        deltas = {ids: sizes[ids, shared] - sizes[ids, flat] for ids in cuts}
        self.assertEqual(deltas[0, 1, 2, 3], -48)
        self.assertEqual(deltas[0, 1, 4, 5], 16)
        self.assertEqual(Counter(deltas.values()), {-48: 2, -16: 8, 0: 16, 16: 44})
