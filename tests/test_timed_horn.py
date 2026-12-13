"""Budget integrity checks. The live signal test only runs on Linux."""
import json
import signal
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

if sys.platform == "linux":
    from reproduction import timed_horn as th


@unittest.skipUnless(sys.platform == "linux", "Linux ITIMER_REAL pilot")
class TimeBudgetTests(unittest.TestCase):
    def test_late_result_veto(self):
        # Simulate a timer still pending when the native operation returns.
        with patch.object(signal, "setitimer"), patch.object(th, "CLOCK", side_effect=[0, 500001]):
            self.assertEqual(th.timed(lambda: "VERIFIED", 500), (None, 500001, "late"))

    def test_at_deadline_and_no_deadline(self):
        with patch.object(signal, "setitimer"), patch.object(th, "CLOCK", side_effect=[0, 500000, 0, 3000000]):
            self.assertEqual(th.timed(lambda: "ok", 500), ("ok", 500000, ""))
            self.assertEqual(th.timed(lambda: "ok", 0), ("ok", 3000000, ""))

    def test_real_interrupt_and_cleanup(self):
        if signal.getitimer(signal.ITIMER_REAL) != (0.0, 0.0):
            self.skipTest("an existing ITIMER_REAL is active")
        previous = signal.signal(signal.SIGALRM, th.alarm)
        try:
            result, _, reason = th.timed(lambda: time.sleep(0.2), 10000)
            self.assertIsNone(result)
            self.assertEqual(reason, "alarm")
            self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)

    def test_paired_workers_and_non_decision(self):
        tiny = dict(th.P, routes=["demand", "slice_resume"], start=1, n=1, deadlines_us=[500], repeats=1)
        def worker(route):
            return dict(route=route, deadline_us=500, repeat=0, as_bytes=256*1024**2,
                        peak_rss_kib=9999, rows=[dict(i=1, sha="a", gold="VERIFIED",
                        status="UNKNOWN", stop="alarm", ns=600000, work=None)])
        with patch.object(th, "P", tiny):
            a,b = [worker(r) for r in tiny["routes"]]
            self.assertEqual(th.aggregate([a,b])["table"][0]["unknown"], 1)
            with self.assertRaisesRegex(ValueError,"missing worker"):
                th.aggregate([a])
            with self.assertRaisesRegex(ValueError,"repeated worker"):
                th.aggregate([a,a])
            b["rows"][0]["sha"]="b"
            with self.assertRaisesRegex(ValueError,"different inputs"):
                th.aggregate([a,b])
            b["rows"][0].update(sha="a",status="VERIFIED",stop="")
            with self.assertRaisesRegex(ValueError,"late acceptance"):
                th.aggregate([a,b])
            b["rows"][0].update(status="NONDERIVED",ns=400000)
            with self.assertRaisesRegex(ValueError,"incorrect decisive answer"):
                th.aggregate([a,b])

    def test_archived_summary_identity(self):
        path=Path(__file__).resolve().parents[1]/"results"/"timed-horn-pilot.json"
        data=json.loads(path.read_text())
        self.assertEqual(data["protocol_sha256"], th.hashlib.sha256((th.HERE/"timed_horn_protocol.json").read_bytes()).hexdigest())
        self.assertEqual(len(data["table"]),len(th.P["routes"])*th.P["repeats"]*len(th.P["deadlines_us"]))
        for row in data["table"]:
            self.assertEqual(sum(row[k] for k in ("positive","negative","unknown")),th.P["n"])
            self.assertEqual(sum(row["reasons"].values()), row["unknown"])
            self.assertLessEqual(row["positive"],data["gold"]["VERIFIED"])
            self.assertLessEqual(row["negative"],data["gold"]["NONDERIVED"])

if __name__ == "__main__":
    unittest.main()
