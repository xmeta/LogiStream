from dataclasses import replace
from itertools import product
import json
from pathlib import Path
from random import Random
import unittest

from logistream.experiments.reachability_masks import MaskAudit, MaskRows, bit, closure_masks
from logistream.experiments.reachability_shortcuts import RowFirst
from reproduction.reachability_masks import MODES, inputs, replay


class MaskTests(unittest.TestCase):
    def test_all_three_vertex_graphs_and_single_edits(self):
        pairs = list(product(range(3), repeat=2))
        for flags in range(512):
            ref = RowFirst()
            rows = MaskRows(512, "paired")
            for i, (x, y) in enumerate(pairs):
                if flags >> i & 1:
                    for m in (ref, rows):
                        m.update(i, (False, x, y))
            original = closure_masks(rows.out)
            for x in range(3):
                expected = sum(bit(y) for y in range(3) if ref.ask(x, y).path)
                self.assertEqual(original.get(x, 0), expected)
            for i, (x, y) in enumerate(pairs):
                rows._compile()
                edge = (False, x, y)
                present = flags >> i & 1
                for m in (ref, rows):
                    m.update(i, None if present else edge)
                for q in pairs:
                    self.assertEqual(rows.ask(*q), ref.ask(*q))
                for m in (ref, rows):
                    m.update(i, edge if present else None)

    def test_additions_in_reverse_order_and_cycles(self):
        for mode in ("once", "paired", "demand", "adaptive"):
            m = MaskRows(32768, mode)
            m.update(0, (False, 0, 1))
            m.update(1, (False, 4, 5))
            m._compile()
            for i in (3, 2, 1):
                m.update(i + 1, (False, i, i + 1))
            self.assertEqual(m.ask(0, 5).path, (1, 5, 4, 3, 2))
            self.assertFalse(m.ask(0, 0).path)
            m.update(5, (False, 5, 0))
            self.assertEqual(len(m.ask(0, 0).path), 6)
            m.update(2, None)
            self.assertFalse(m.ask(0, 5).path)
            self.assertFalse(m.ask(0, 0).path)

    def test_collisions_and_live_supports(self):
        m = MaskRows(0, "paired")
        m.update(0, (False, 0, 1))
        m.update(1, (False, 0, 1))
        m.update(2, (False, 3, 257))
        m.update(3, (True, 0, 257))
        self.assertEqual(bit(1), bit(257))
        a = m.ask(0, 257)
        self.assertEqual((a.path, a.objection, m.builds), ((), 4, 1))
        m.update(0, None)
        self.assertEqual(m.ask(0, 1).path, (2,))
        m.update(1, (True, 0, 1))
        self.assertEqual(m.ask(0, 1).path, ())
        self.assertNotIn(1, m.incoming)

    def test_adaptive_rebuild_after_spill(self):
        m = MaskRows(0, "adaptive")
        m.update(0, (False, 0, 1))
        m.update(1, (False, 2, 3))
        for _ in range(2):
            m.ask(0, 3)
        self.assertEqual(m.compilations, 1)
        m.update(2, (False, 1, 4))
        m.update(3, (False, 5, 6))
        for _ in range(3):
            self.assertFalse(m.ask(0, 6).path)
        self.assertEqual((m.compilations, m.starts, m.spill), (2, 0, 0))

    def test_multiple_mutations_per_batch(self):
        rng = Random(523)
        nodes = (-1, 0, 1, 2, 256, 257, 512, 1024)
        ref = RowFirst()
        engines = [MaskRows(1024, mode) for mode in ("gate", "once", "paired", "demand", "adaptive")]
        for _ in range(100):
            for _ in range(5):
                slot = rng.randrange(32)
                fact = (rng.random() < .2, rng.choice(nodes), rng.choice(nodes)) if rng.randrange(4) else None
                for m in [ref, *engines]:
                    m.update(slot, fact)
            for q in product(nodes, repeat=2):
                expected = ref.ask(*q)
                for m in engines:
                    self.assertEqual(m.ask(*q), expected)

    def test_pinned_audit_rejects_stale_and_forged_claims(self):
        writer = RowFirst()
        audit = MaskAudit(0, "paired")
        for i, edge in enumerate(((0, 1), (2, 3))):
            writer.update(i, (False, *edge))
        base = writer.tip
        self.assertTrue(audit.advance(bytes(32), writer.history, base))
        q = (0, 3)
        old = writer.ask(*q)
        self.assertTrue(audit.verify(base, [(q, old)]))
        self.assertFalse(audit.verify(base, [(q, replace(old, path=(1, 2)))]))
        writer.update(2, (False, 1, 2))
        self.assertTrue(audit.advance(base, writer.history[2:], writer.tip))
        self.assertFalse(audit.verify(writer.tip, [(q, old)]))
        self.assertFalse(audit.verify(writer.tip, [(q, replace(old, tip=writer.tip))]))
        self.assertTrue(audit.verify(writer.tip, [(q, writer.ask(*q))]))

    def test_replay_and_report_shape(self):
        before = (list(range(32)), {(0, 1), (1, 2)})
        after = (before[0], {(0, 1), (1, 3)})
        for kind in ("bulk", "step", "hot", "prior"):
            args = inputs(before, after, kind)
            for mode in MODES:
                replay(*args, mode)
        file = Path(__file__).resolve().parents[1] / "results/reachability-masks-dev.jsonl"
        rows = [json.loads(line) for line in file.read_text().splitlines()]
        self.assertEqual({(d["graph"], d["kind"]) for d in rows},
                         set(product(("ENVO", "PATO"), ("bulk", "step", "hot", "prior"))))
        for d in rows:
            for mode in MODES:
                self.assertEqual(len(d["times_ns"][mode]), 2 * len(MODES))
                budget = d["wide_budget"] if mode == "wide" else d["budget"]
                self.assertLessEqual(d["stats"][mode]["row_peak"], budget)
