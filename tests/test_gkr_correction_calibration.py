import unittest
from datetime import timedelta

from logistream.core.gkr import Context, Query, Store, evaluate
from reproduction.gkr_correction_calibration import START, manifest, stream


class CalibrationInputs(unittest.TestCase):
    def test_prefix_and_axes(self):
        self.assertEqual(manifest(), dict(schema="gkr-cal-v2", seed=208, mode="mixed",
                                          length=6, density=1, scope="local"))
        short = list(stream())
        long = list(stream(8, 4))
        broad = list(stream(8, 4, "global"))
        self.assertEqual(len(short), 6)
        self.assertEqual(len(long), 8)
        self.assertEqual(long, list(stream(8, 4)))
        self.assertEqual(short, [(b, qs[:1]) for b, qs in long[:6]])
        self.assertEqual(long[:4], broad[:4])
        self.assertEqual([qs for _, qs in long], [qs for _, qs in broad])
        for i, ((local, qs), (wide, _)) in enumerate(zip(long, broad)):
            self.assertEqual(len(qs), 4)
            now = START + timedelta(days=i)
            self.assertTrue(all(r.known_at == now for r in local + wide))
            self.assertTrue(all(q.t_known <= now and q.t_valid == START for q in qs))
            if i >= 4:
                self.assertEqual([r.entity for r in local], ["B"])
                self.assertEqual([r.entity for r in wide], ["*"])

    def test_matched_rounds(self):
        for scope in ("local", "global"):
            low = list(stream(8, 4, scope, mode="matched"))
            high = list(stream(8, 8, scope, mode="matched"))
            self.assertEqual(low, list(stream(8, 4, scope)))
            self.assertEqual(len(high), len(low))
            for i, ((batch, one), (other, two)) in enumerate(zip(low, high)):
                self.assertEqual(batch, other)
                self.assertEqual(two, one * 2)
                self.assertEqual({q.entity for q in one[:3]}, set("ABC"))
                now = batch[0].known_at
                self.assertEqual(sum(q.t_known < now for q in one), int(i > 0))
                if not i:
                    self.assertEqual(one[-1], one[0])

    def test_no_partial_or_mixed_rounds(self):
        for n in (1, 5, 6):
            with self.assertRaises(ValueError):
                next(stream(density=n, mode="matched"))
        with self.assertRaises(ValueError):
            manifest(density=8, mode="mixed")

    def test_prefix_visibility(self):
        for scope in ("local", "global"):
            store = Store()
            for i, (batch, requests) in enumerate(stream(8, 4, scope), 1):
                for record in batch:
                    store.append(record)
                current, previous = (evaluate(store, requests[j]) for j in (0, -1))
                if i == 2:
                    self.assertEqual((previous.value, current.value), (31, 32))
                if i == 3:
                    self.assertEqual((previous.status, current.value), ("UNKNOWN", 24))
                if i == 4:
                    self.assertEqual((previous.value, current.status), (24, "UNKNOWN"))
                    self.assertIn("undo-late", current.deps)
                control = evaluate(store, Query("C", "age", START, batch[0].known_at,
                                                Context("UTC")))
                self.assertEqual(control.value, 35)
                version = (i - 1) // 2 if scope == "global" and i in (5, 7) else 1
                self.assertEqual(control.rule, (f"r{version}", version))
                if scope == "global" and i in (6, 8):
                    self.assertIn(f"undo-r{(i - 1) // 2}", control.deps)
