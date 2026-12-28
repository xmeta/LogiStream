from dataclasses import replace
import json
from pathlib import Path
from random import Random
from sys import getsizeof
import unittest

from logistream.experiments.folding_masks import (
    FoldingAudit, FoldingRows, LARGE, Packed, POLICIES, SMALL,
)
from logistream.experiments.reachability_shortcuts import RowFirst
from reproduction.folding_masks import BUDGET, run, workloads


class FoldingTests(unittest.TestCase):
    def check_space(self, rows):
        payload = sum(getsizeof(e.paths) for e in rows.trees.values())
        self.assertEqual(rows.used, payload)
        if rows.masks is not None:
            payload += rows.masks.size()
        self.assertLessEqual(payload, rows.payload_peak)
        self.assertLessEqual(rows.payload_peak, rows.capacity)
        self.assertEqual(rows.mask_bytes + rows.budget, rows.capacity)

    def test_fold_matches_direct_small_packing(self):
        rng = Random(523)
        masks = {i: rng.getrandbits(256) for i in range(-4096, 4096)}
        large = Packed(LARGE)
        small = Packed(SMALL)
        large.fill(masks)
        small.fill(masks)
        folded = large.fold()
        self.assertEqual(folded.data, small.data)
        for node, mask in masks.items():
            self.assertEqual(folded.get(node) & mask, mask)
        with self.assertRaises(ValueError):
            folded.fold()

    def test_fold_tracks_updates_during_sleep(self):
        for policy in ("drop", "fold"):
            rows = FoldingRows(BUDGET, policy)
            for i in range(300):
                rows.update(i, (False, i, -1))
            rows.update(301, (False, 400, 401))
            rows.update(302, (False, 401, 402))
            rows.update(303, (False, 600, 601))
            for i in range(128):
                self.assertEqual(rows.ask(i, 601).path, ())
            self.assertIsNone(rows.masks)
            for _ in range(128):
                self.assertEqual(rows.ask(400, 402).path, (301, 302))
            self.assertFalse(rows.enabled)
            self.assertEqual(rows.folds, int(policy == "fold"))
            self.check_space(rows)
            rows.update(304, (False, 500, 600))
            rows.update(305, (False, -1, 500))
            for i in range(128, 256):
                self.assertEqual(rows.ask(i, 402).path, ())
            self.assertEqual(rows.ask(0, 601).path, (1, 305, 304, 303))
            self.assertTrue(rows.enabled)
            self.assertEqual(rows.resumes, int(policy == "fold"))
            self.assertEqual(rows.compilations, 1 if policy == "fold" else 2)
            rows.update(305, None)
            self.assertFalse(rows.ask(0, 601).path)
            self.check_space(rows)

    def test_payload_and_exact_evidence(self):
        rng = Random(478)
        nodes = [-1, 255, 256, 257, 2049, 1, 0, 4096]
        writer = RowFirst()
        engines = [FoldingRows(cap, p) for p in POLICIES for cap in (0, Packed(LARGE).size(), BUDGET)]
        for _ in range(50):
            for _ in range(5):
                edge = (rng.randrange(4) == 0, rng.choice(nodes), rng.choice(nodes))
                slot = rng.randrange(32)
                fact = edge if rng.randrange(4) else None
                for m in [writer, *engines]:
                    m.update(slot, fact)
            for x in nodes:
                for y in nodes:
                    expected = writer.ask(x, y)
                    for m in engines:
                        self.assertEqual(m.ask(x, y), expected)
            for m in engines:
                self.check_space(m)

    def test_admission_evicts_rows(self):
        m = FoldingRows(Packed(LARGE).size() + 300, "fold")
        for i in range(150):
            m.update(i, (False, i, -1))
        m.update(151, (False, -2, -3))
        for i in range(128):
            m.ask(i, -3)
        self.assertEqual(len(m.trees), 128)
        m.ask(129, -3)
        self.assertTrue(m.enabled)
        self.assertLessEqual(len(m.trees), 1)
        self.check_space(m)

    def test_pinned_evidence_and_colliding_sources(self):
        writer = RowFirst()
        audit = FoldingAudit(BUDGET, "small")
        for i, (x, y) in enumerate(((0, 1), (1, 2), (256, 257), (257, 258))):
            writer.update(i, (False, x, y))
        tip = writer.tip
        self.assertTrue(audit.advance(bytes(32), writer.history, tip))
        q = (0, 2)
        a = writer.ask(*q)
        self.assertTrue(audit.verify(tip, [(q, a)]))
        self.assertFalse(audit.verify(tip, [(q, replace(a, path=()))]))
        self.assertFalse(audit.verify(tip, [(q, replace(a, path=(3, 4)))]))
        writer.update(1, None)
        self.assertTrue(audit.advance(tip, writer.history[4:], writer.tip))
        self.assertFalse(audit.verify(writer.tip, [(q, replace(a, tip=writer.tip))]))
        self.assertTrue(audit.verify(writer.tip, [(q, writer.ask(*q))]))

    def test_replay(self):
        before = (list(range(32)), {(0, 1), (1, 2)})
        after = (before[0], {(0, 1), (1, 3)})
        for _, initial, base, groups in workloads(before, after):
            for policy in POLICIES:
                run(initial, base, groups, policy)
