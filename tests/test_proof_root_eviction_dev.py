"""#206: one eviction over two LSRA/1 frames plus one checked sidecar only.

Not a persistent capacity: source ledger, locators, staging, recovery and
physical allocation are unmeasured, not free. No policy or layout selection.
"""
import json
import unittest

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.semantic_core import derive, verify
from logistream.core.snapshot_txn import admit, retract
from reproduction import proof_root_layouts_dev as frames
from reproduction import proof_root_manifest_dev as m
from reproduction import proof_root_sidecar_dev as sidecar
from tests.test_proof_alternative_origin_dev import C, pinned
from tests.test_proof_root_manifest_dev import A, AB, B1, BOTH, C1, GOAL, PREFIX, RULES


class ProofEviction(unittest.TestCase):
    def test_compaction_rebinds_root_numbers_before_withdrawal(self):
        store = Ledger(":memory:")
        self.addCleanup(store.close)
        common = dict(ledger=store, query=GOAL, rules=RULES)
        old = store.append(GENESIS, PREFIX)
        history = {mode: frames.encode(mode, **common, tip=old, roots=BOTH)
                   for mode in frames.Layout}
        tip = store.append(old, (retract(A, 1), admit(A, 1)))
        a2 = m.Origin(1, 8)
        ab, ac, bc = m.Root(0, (a2, B1)), m.Root(1, (a2, C1)), m.Root(2, (B1, C1))

        # Fixed artifact boundary: exactly the larger compacted payload.
        limit = 1814
        sizes = {frames.Layout.FLAT: (1956, 1766), frames.Layout.INTERNED: (1988, 1814)}
        shared = {}
        for mode in frames.Layout:
            with self.subTest(mode=mode):
                # Protect the historical pair. Drop the first current root if needed.
                candidates = (ab, ac, bc)
                for evicted, expected in enumerate(sizes[mode]):
                    kept = candidates[evicted:]
                    frame = frames.encode(mode, **common, tip=tip, roots=kept)
                    policy = dict(**common, tip=tip, history_version=len(PREFIX),
                                  history_digest=old, historical_frame=history[mode],
                                  historical_roots=BOTH, current_frame=frame, current_roots=kept)
                    meta = sidecar.canonical(mode, **policy)
                    self.assertTrue(sidecar.matches(meta, mode, **policy))
                    self.assertEqual(shared.setdefault(kept, meta), meta)
                    pair = len(history[mode]) + len(frame)
                    self.assertLessEqual(pair, limit)  # omitting the index hides overflow
                    total = pair + len(meta)
                    self.assertEqual(total, expected)
                    if total <= limit:
                        break
                else:
                    self.fail("compacted pair and sidecar must fit")
                self.assertEqual((len(BOTH), len(kept), evicted), (2, 2, 1))
                self.assertEqual(kept, (ac, bc))
                self.assertEqual((len(shared[candidates]), len(meta)), (916, 774))
                self.assertFalse(sidecar.matches(shared[candidates], mode, **policy))
                self.assertGreater(total + len(meta), limit)  # double charge rejects a fit

                # Filling AB's slot with BC instead of renumbering AC,BC swaps
                # which root a B withdrawal invalidates. Same generations,
                # same length, all hits in range, still sorted within each pin.
                wrong = json.loads(meta)
                a_hits, b_hits = wrong["reverse"][1][2], wrong["reverse"][2][2]
                self.assertEqual((a_hits, b_hits), ([[tip, 0]], [[old, 0], [tip, 1]]))
                a_hits[0][1], b_hits[1][1] = 1, 0
                stale = json.dumps(wrong, sort_keys=True, separators=(",", ":")).encode("ascii")
                self.assertEqual(len(stale), len(meta))
                self.assertFalse(sidecar.matches(stale, mode, **policy))

        # Remove C: neither kept path works. The historical A1B1 is not
        # reusable either, even though its atoms still match the evicted A2B1.
        current = store.append(tip, (retract(C, 5),))
        for root in (ac, bc, AB):
            with self.assertRaises(m.InvalidManifest):
                m.encode(**common, tip=current, roots=(root,))
        snap, _, _ = pinned(store, current)
        nodes, seen = derive(snap)
        self.assertIs(type(seen[GOAL]), int)
        self.assertEqual(seen[GOAL], len(nodes) - 1)
        self.assertTrue(verify(snap, snap.identity, GOAL, nodes))
        goal, rule, refs = nodes[-1]
        self.assertEqual(rule, ab.rule)
        swapped = nodes[:-1] + ((goal, rule, refs[::-1]),)
        self.assertFalse(verify(snap, snap.identity, GOAL, swapped))
        # Admission generations are a separate check, not a proof of the search output.
        self.assertTrue(m.encode(**common, tip=current, roots=(ab,)))
