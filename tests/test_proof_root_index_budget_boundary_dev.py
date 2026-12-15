"""#206: a decimal sidecar boundary, not persistent or resident capacity."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import admit, raw, retract
from reproduction import proof_root_layouts_dev as frames
from reproduction import proof_root_manifest_dev as m
from reproduction import proof_root_sidecar_dev as sidecar
from tests.test_proof_root_manifest_dev import A, B1, BOTH, C1, GOAL, PREFIX, RULES


class IndexBudgetBoundary(unittest.TestCase):
    def test_same_path_counts_and_frame_lengths_do_not_determine_budget_fit(self):
        limit = 1814  # Existing two-frame fixture boundary (#296).
        filler = raw(("g", "h"))  # Never admitted.
        reactivate = admit(A, 1)
        totals, frame_bytes, indices, pins, snapshots = {}, {}, {}, {}, {}
        with TemporaryDirectory() as directory:
            path = Path(directory)
            # Same number and contents of events; move ADMIT past an inert row.
            for generation, suffix in ((9, (filler, reactivate, filler)),
                                       (10, (filler, filler, reactivate))):
                with closing(Ledger(":memory:")) as store:
                    old = store.append(GENESIS, PREFIX)
                    common = dict(ledger=store, query=GOAL, rules=RULES)
                    historical = {layout: frames.encode(layout, **common, tip=old, roots=BOTH)
                                  for layout in frames.Layout}
                    tip = store.append(old, (retract(A, 1), *suffix))
                    snapshot, events, _ = store.read(tip)
                    self.assertEqual(len(events), 10)
                    self.assertEqual(events[generation - 1], reactivate)
                    self.assertEqual(snapshot.facts, store.read(tip, len(PREFIX))[0].facts)
                    pins[generation] = old, tip
                    snapshots[generation] = snapshot
                    a = m.Origin(1, generation)
                    current_roots = (m.Root(0, (a, B1)), m.Root(1, (a, C1)))
                    self.assertEqual((len(BOTH), len(current_roots)), (2, 2))
                    expected = {
                        "current": tip, "historical": [len(PREFIX), old],
                        "reverse": [[1, 2, [[old, 0], [old, 1]]],
                                    [1, generation, [[tip, 0], [tip, 1]]],
                                    [3, 4, [[old, 0], [tip, 0]]],
                                    [5, 6, [[old, 1], [tip, 1]]]],
                    }
                    index_path = path / f"cut-{generation}.json"
                    for layout in frames.Layout:
                        with self.subTest(generation=generation, layout=layout):
                            files = tuple(path / f"{generation}-{layout.name}-{name}.lsra"
                                          for name in ("old", "now"))
                            files[0].write_bytes(historical[layout])
                            files[1].write_bytes(frames.encode(layout, **common, tip=tip, roots=current_roots))
                            before, after = (file.read_bytes() for file in files)
                            policy = dict(**common, tip=tip, history_version=len(PREFIX), history_digest=old,
                                          historical_frame=before, historical_roots=BOTH,
                                          current_frame=after, current_roots=current_roots)
                            if not index_path.exists():
                                index_path.write_bytes(sidecar.canonical(layout, **policy))
                            data = index_path.read_bytes()
                            indices[generation] = data
                            frame_bytes[generation, layout] = len(before), len(after)
                            totals[generation, layout] = len(before) + len(after) + len(data)
                            self.assertEqual(data, json.dumps(
                                expected, sort_keys=True, separators=(",", ":")).encode("ascii"))
                            self.assertTrue(sidecar.matches(data, layout, **policy))

        self.assertEqual(snapshots[9], snapshots[10])
        (old9, now9), (old10, now10) = pins[9], pins[10]
        self.assertEqual(old9, old10)
        self.assertNotEqual(now9, now10)
        # Only the pin (same width) and the JSON numeral on A's new reverse row differ.
        normalized = indices[10].replace(now10.encode("ascii"), now9.encode("ascii"))
        self.assertEqual(normalized.replace(b"[1,10,", b"[1,9,", 1), indices[9])
        self.assertEqual((len(indices[9]), len(indices[10])), (774, 775))
        flat, shared = frames.Layout.FLAT, frames.Layout.INTERNED
        for layout, sizes in ((flat, (496, 496)), (shared, (520, 520))):
            self.assertEqual(frame_bytes[9, layout], sizes)
            self.assertEqual(frame_bytes[10, layout], sizes)
        self.assertEqual((totals[9, flat], totals[10, flat]), (1766, 1767))
        self.assertEqual((totals[9, shared], totals[10, shared]), (limit, limit + 1))
        # Reusing the short index charge would falsely accept the longer bundle.
        self.assertEqual(sum(frame_bytes[10, shared]) + len(indices[9]), limit)
        self.assertEqual({(g, l): cost <= limit for (g, l), cost in totals.items()},
                         {(9, flat): True, (10, flat): True, (9, shared): True, (10, shared): False})
