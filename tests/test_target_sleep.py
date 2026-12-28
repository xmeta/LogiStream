from dataclasses import replace
from itertools import product
from random import Random
import unittest
import json
from pathlib import Path

from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.target_sleep import SleepAudit, SleepRows, WatchRows
from reproduction.target_sleep import BUDGET, cases, compare, delays


class Fast(SleepRows):
    WINDOW = 4
    THRESHOLD = 2
    SKIP_BUILDS = 3


class SleepTests(unittest.TestCase):
    def engine(self):
        m = Fast(BUDGET)
        for i in range(16):
            m.update(i, (False, i, 20))
        m.update(16, (False, 20, 21))
        m.update(17, (False, 30, 31))
        m.update(18, (False, 31, 32))
        return m

    def test_wake_counts_builds_not_queries(self):
        m = self.engine()
        for i in range(4):
            self.assertEqual(m.ask(i, 21).path, (i+1, 17))
        self.assertEqual((m.sleeps, m.resume_at), (1, 7))
        for _ in range(20):
            m.ask(0, 21)
            m.ask(1, 20)
            m.ask(2, 999)
        self.assertEqual((m.builds, m.wakes), (4, 0))
        for i in range(4, 7):
            self.assertFalse(m.ask(i, 32).path)
        self.assertEqual((m.probes, m.counts, m.wakes), (0, {}, 0))
        for i in range(7, 11):
            self.assertFalse(m.ask(i, 32).path)
        self.assertEqual((m.scans, m.wakes), (1, 1))
        self.assertFalse(m.ask(11, 32).path)
        self.assertEqual(m.hits, 1)
        m.update(19, (False, 20, 30))
        self.assertEqual(m.ask(11, 32).path, (12, 20, 18, 19))
        self.assertEqual(m.invalidated, 1)

    def test_release_and_edits_during_sleep(self):
        m = self.engine()
        for i in range(4):
            m.ask(i, 32)
        self.assertTrue(m.cuts)
        for i in range(4, 8):
            m.ask(i, 21)
        self.assertFalse(m.cuts)
        self.assertEqual(m.mask_bytes, m.base_bytes)
        self.assertEqual(m.sleeps, 1)
        m.update(19, (False, 20, 30))
        for i in range(8, 16):
            self.assertEqual(m.ask(i, 32).path, (i+1, 20, 18, 19))
        self.assertGreater(m.wakes, 0)

    def test_full_evidence_across_random_changes(self):
        rng = Random(805)
        nodes = (-1, 0, 1, 2, 4096, 4097)
        writer = RowFirst()
        engines = [Fast(cap) for cap in (0, 8900, BUDGET)] + [WatchRows(BUDGET), WatchRows(BUDGET, recent=True)]
        for _ in range(96):
            slot = rng.randrange(24)
            fact = (rng.random() < .2, rng.choice(nodes), rng.choice(nodes)) if rng.randrange(5) else None
            for m in [writer, *engines]:
                m.update(slot, fact)
            for x, y in product(nodes, repeat=2):
                expected = writer.ask(x, y)
                for m in engines:
                    self.assertEqual(m.ask(x, y), expected)
                    self.assertLessEqual(m.used + m.mask_bytes, m.capacity)
                    if m.resume_at:
                        self.assertFalse(m.cuts or m.counts)
        self.assertTrue(all(m.sleeps and m.wakes for m in engines))

    def test_sleep_does_not_relax_audit(self):
        writer = RowFirst()
        audit = SleepAudit(BUDGET)
        for i in range(2):
            writer.update(i, (False, i, i+1))
        q = (0, 2)
        a = writer.ask(*q)
        self.assertTrue(audit.advance(bytes(32), writer.history, writer.tip))
        self.assertTrue(audit.verify(writer.tip, [(q, a)] * 64))
        self.assertEqual(audit._reference.sleeps, 1)
        self.assertFalse(audit.verify(writer.tip, [(q, replace(a, path=()))]))
        writer.update(1, None)
        self.assertTrue(audit.advance(a.tip, writer.history[2:], writer.tip))
        self.assertFalse(audit.verify(writer.tip, [(q, replace(a, tip=writer.tip))]))

    def test_watch_and_expiry(self):
        for gap in (6, 7):
            m = WatchRows(BUDGET)
            for i in range(80):
                m.update(i, (False, i, 90))
            m.update(81, (False, 90, 91))
            for i in range(9):
                m.update(82+i, (False, 91, 100+i))
            m.update(100, (False, 200, 201))
            m.update(101, (False, 201, 202))
            m.update(102, (False, 201, 203))
            for i in range(64):
                self.assertTrue(m.ask(i, 91).path)
            self.assertEqual(m.sleeps, 1)
            self.assertFalse(m.ask(64, 202).path)
            # Neither repeated row hits nor direct probes count as new misses.
            for _ in range(20):
                m.ask(64, 202)
                m.ask(90, 91)
            for i in range(gap):
                self.assertFalse(m.ask(65+i, 203).path)
            self.assertFalse(m.ask(73, 202).path)
            self.assertEqual(m.sampled, gap+2)
            self.assertEqual(m.early, int(gap == 6))
            m.ask(74, 202)
            self.assertEqual(m.wakes, int(gap == 6))

    def test_positive_builds_expire_only_recent_sample(self):
        for recent in (False, True):
            m = WatchRows(BUDGET, recent=recent)
            for i in range(80):
                m.update(i, (False, i, 90))
            m.update(81, (False, 90, 91))
            m.update(82, (False, 92, 93))
            m.update(83, (False, 93, 94))
            for i in range(64):
                self.assertTrue(m.ask(i, 91).path)
            self.assertFalse(m.ask(64, 94).path)
            for i in range(65, 72):
                self.assertTrue(m.ask(i, 91).path)
            self.assertFalse(m.ask(72, 94).path)
            self.assertEqual(m.early, 0 if recent else 1)

    def test_complete_phases_only_and_missing_hits(self):
        self.assertEqual(delays([0]*32 + [1]*96), [1, None])
        self.assertEqual(delays([0]*63 + [1]*64), [32])
        self.assertEqual(delays([0]*31 + [1]*33), [None])

    def test_replay_and_alignment(self):
        before = (list(range(10)), {(i, i+1) for i in range(8)})
        after = (before[0], before[1] - {(3, 4)})
        for args in cases(before, after, 805):
            result = compare(args, 805, True)
            self.assertEqual(result["questions"], 32)

    def test_paired_result_coverage(self):
        root = Path(__file__).resolve().parents[1] / "results"

        def records(name):
            return list(map(json.loads, (root / name).read_text().splitlines()))

        rows = records("target-sleep-dev.jsonl") + records("target-sleep-seeds.jsonl")
        baseline = {(r["graph"], r["seed"], r["kind"]): r for r in rows}
        self.assertEqual(len(baseline), 40)
        pairs = []
        for r in records("target-watch-dev.jsonl"):
            saved = baseline.pop((r["graph"], r["seed"], r["kind"]))
            self.assertEqual(r["stats"]["sleep"], saved["stats"]["sleep"])
            if r["kind"].endswith("-switch"):
                first = r["first_hit"]
                self.assertEqual(saved["first_hit"]["sleep"], first["sleep"])
                pairs.extend(zip(first["sleep"], first["recent"], strict=True))
        self.assertFalse(baseline)
        self.assertEqual(len(pairs), 72)
        self.assertEqual(sum(a > b for a, b in pairs), 56)
        self.assertEqual(sum(a < b for a, b in pairs), 2)
        timing = records("target-wakeup-time.jsonl")
        self.assertEqual(len(timing), 10)
        for row in timing:
            for mode in ("short", "sleep", "recent"):
                self.assertEqual(len(row["times_ns"][mode]), 6)
                self.assertLessEqual(row["stats"][mode]["payload_peak"], row["budget"])
