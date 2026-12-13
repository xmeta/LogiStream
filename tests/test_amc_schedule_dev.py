import unittest
from unittest.mock import patch

from reproduction import amc_schedule_dev as dev


class ScheduleTests(unittest.TestCase):
    def test_event_rows(self):
        reports = dev.run()
        self.assertEqual([(r["policy"], r["width"]) for r in reports],
                         [(p, q) for q in (12, 64) for p in ("periodic", "threshold")])
        for r in reports:
            periodic = r["policy"] == "periodic"
            published = (4, 5, 7) if periodic else (4, 7)
            online = 7 if periodic else 5
            self.assertEqual(r["online"], [4] if periodic else [3])
            self.assertEqual(r["publications"], len(published))
            self.assertEqual(r["questions"], 5 * r["width"])
            self.assertEqual(r["failures"], [])
            # Independent count from the five hand-specified prefix lengths.
            self.assertEqual(r["event_rows"], dict(
                ingest=0 + 4 + 5, consolidate=4 * sum(published),
                query=(4 + 4 + 5 + 7 + 7 - online) * r["width"] + online,
                rebuild=7 * len(published), retention=7 * 5))

    def test_deferrals_remain_in_denominator(self):
        with patch.object(dev, "_online", side_effect=ValueError):
            reports = dev.run()
        for r in reports:
            self.assertEqual(r["questions"], 5 * r["width"])
            self.assertEqual(r["failures"], [(r["online"][0], q)
                                             for q in dev.QUESTIONS[:r["width"]]])
