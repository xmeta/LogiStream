"""#206: two candidate historical cuts under one pinned current ledger and budget."""
import unittest

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import admit, raw
from reproduction import proof_root_layouts_dev as frames
from reproduction import proof_root_manifest_dev as m
from reproduction import proof_root_sidecar_dev as sidecar


class HistoricalBudget(unittest.TestCase):
    def test_history_locator_digit_changes_budget_fit_under_the_same_current_tip(self):
        store = Ledger(":memory:")
        self.addCleanup(store.close)
        edges = (("a", "b"), ("b", "c"), ("c", "d"), ("d", "e"), ("e", "f"), ("f", "g"))
        events = tuple(e for i, edge in enumerate(edges)
                       for e in (raw(edge), admit(edge, 2*i + 1)))
        goal = ("ancestor", "a", "g")
        # Same origin triples and labels as the per-cut workset fixture (#311).
        bodies = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3),
                  (0, 1, 4), (0, 1, 5), (0, 4, 5), (1, 4, 5))
        rules = tuple((goal, tuple(("parent", *edges[j]) for j in body)) for body in bodies)
        roots = tuple(m.Root(i, tuple(m.Origin(2*j + 1, 2*j + 2) for j in body))
                      for i, body in enumerate(bodies))
        common = dict(ledger=store, query=goal, rules=rules)
        cases = {
            (0, 1, 2, 3): ((4218, 4170), (4219, 4171)),  # shared smaller
            (0, 1, 2, 4): ((4218, 4218), (4219, 4219)),  # same bytes
            (0, 1, 4, 5): ((4218, 4234), (4219, 4235)),  # flat smaller
        }
        old_roots = {ids: tuple(roots[i] for i in ids) for ids in cases}
        limit = 4218
        # Create both historical frames while their respective tips are live.
        tip = store.append(GENESIS, events)
        filler = raw(("g", "h"))  # Never admitted; existing origins remain active.
        pins, archived = {}, {}
        for version, count in ((99, 99 - len(events)), (100, 1)):
            tip = store.append(tip, (filler,) * count)
            pins[version] = tip
            for ids, kept in old_roots.items():
                for layout in frames.Layout:
                    archived[version, ids, layout] = frames.encode(layout, **common, tip=tip, roots=kept)
        tip = store.append(tip, (filler,))
        current, _, _ = store.read(tip)
        self.assertEqual(current.version, 101)
        for version, pin in pins.items():
            old, _, digest = store.read(tip, version)
            self.assertEqual((old.facts, old.version, digest), (current.facts, version, pin))

        admitted = {}
        for ids, expected_costs in cases.items():
            now = tuple(r for i, r in enumerate(roots) if i not in ids)
            self.assertEqual((len(old_roots[ids]), len(now)), (4, 4))
            index = {}
            for layout, costs in zip(frames.Layout, zip(*expected_costs, strict=True), strict=True):
                # Both historical lookups see the exact same current frame/ledger pin.
                current_frame = frames.encode(layout, **common, tip=tip, roots=now)
                for (version, digest), expected in zip(pins.items(), costs, strict=True):
                    with self.subTest(old_rules=ids, layout=layout, version=version):
                        old_frame = archived[version, ids, layout]
                        policy = dict(**common, tip=tip, history_version=version, history_digest=digest,
                                      historical_frame=old_frame, historical_roots=old_roots[ids],
                                      current_frame=current_frame, current_roots=now)
                        metadata = sidecar.canonical(layout, **policy)
                        self.assertTrue(sidecar.matches(metadata, layout, **policy))
                        self.assertEqual(index.setdefault(version, metadata), metadata)
                        if version == 100:
                            self.assertFalse(sidecar.matches(index[99], layout, **policy))
                            self.assertEqual(len(old_frame), len(archived[99, ids, layout]))
                        total = len(old_frame) + len(current_frame) + len(metadata)
                        self.assertEqual(total, expected)
                        admitted[ids, layout, version] = total <= limit
            self.assertEqual((len(index[99]), len(index[100])), (1930, 1931))
            normalized = index[100].replace(pins[100].encode("ascii"), pins[99].encode("ascii"))
            self.assertEqual(normalized.replace(b'"historical":[100,', b'"historical":[99,', 1),
                             index[99])
        flat, shared = frames.Layout.FLAT, frames.Layout.INTERNED
        self.assertEqual({(ids, layout, v) for (ids, layout, v), ok in admitted.items() if ok},
                         {(ids, flat, 99) for ids in cases} |
                         {((0, 1, 2, 3), shared, 99), ((0, 1, 2, 3), shared, 100),
                          ((0, 1, 2, 4), shared, 99)})
