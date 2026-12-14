import unittest

from reproduction import gkr_correction_attempt_receipt_dev as receipt
from reproduction import gkr_correction_routes_dev as routes
from reproduction.gkr_correction_dev import run as oracle


class CorrectionAttemptReceipt(unittest.TestCase):
    def test_all_real_routes_same_input_and_order(self):
        direct = receipt.run("direct")
        expected = [entry["expected"] for entry in oracle()["ledger"]]
        for route in routes.ROUTES:
            with self.subTest(route=route):
                result = receipt.run(route)
                receipt.require_same_inputs(direct, result)
                self.assertEqual([a["operation"] for a in result["attempts"]], list(range(25)))
                self.assertEqual([a["outcome"] for a in result["attempts"]], ["committed"] * 25)
                self.assertTrue(all(a["observe_started"] == a["observe_returned"]
                                    for a in result["attempts"]))
                reads = [x["detail"]["answer"] for x in result["committed"] if x["kind"] == "read"]
                self.assertEqual(reads, expected)
                publishes = [x["detail"] for x in result["committed"] if x["kind"] == "publish"]
                self.assertEqual([p["copied"] for p in publishes], [0, 3, 5, 6, 7])
                self.assertEqual([p["appended"] for p in publishes], [3, 2, 1, 1, 1])
                self.assertIsNone(result["scope"]["elapsed_time"])
                self.assertIsNone(result["scope"]["peak_rss"])

    def test_eager_attempt_counts_and_committed_trace_are_separate(self):
        clean = receipt.run("full")
        op = next(x["operation"] for x in clean["committed"]
                  if x["kind"] == "publish" and x["generation"] == 5)
        receipts = [receipt.run(route, fault=(op, "B")) for route in ("full", "limited")]
        receipt.require_same_inputs(*receipts)
        for result in receipts:
            with self.subTest(route=result["route"]):
                failed, retry = [a for a in result["attempts"] if a["operation"] == op]
                self.assertEqual([(a["attempt"], a["generation_before"], a["outcome"],
                                   a["observe_started"], a["observe_returned"]) for a in (failed, retry)],
                                 [(1, 4, "injected_observe_failure", 2, 1), (2, 4, "committed", 3, 3)])
                committed, = [x for x in result["committed"] if x["operation"] == op]
                self.assertEqual((committed["attempt"], committed["generation"]), (2, 5))
                self.assertEqual(committed["detail"]["refreshed"], list("ABC"))
                self.assertEqual(len(result["attempts"]), 26)
                self.assertEqual(len(result["committed"]), 25)
                with self.assertRaisesRegex(ValueError, "inputs differ"):
                    receipt.require_same_inputs(clean, result)

    def test_failed_lazy_read_is_not_the_committed_unknown(self):
        op = 2  # first B read before any B fact has arrived
        result = receipt.run("lazy", fault=(op, "B"))
        failed, good = [a for a in result["attempts"] if a["operation"] == op]
        self.assertEqual((failed["observe_started"], failed["observe_returned"]), (1, 0))
        self.assertEqual((good["observe_started"], good["observe_returned"]), (1, 1))
        answer, = [x for x in result["committed"] if x["operation"] == op]
        self.assertEqual((answer["attempt"], answer["detail"]["path"],
                          answer["detail"]["answer"]["status"]), (2, "miss", "UNKNOWN"))

    def test_manifest_rejects_reordered_input_and_changed_metering_scope(self):
        result = receipt.run("direct")
        reversed_digest = receipt._digest([result["schema"], tuple(reversed(tuple(receipt._plan())))])
        self.assertNotEqual(result["input_sha256"], reversed_digest)
        with self.assertRaisesRegex(ValueError, "inputs differ"):
            receipt.require_same_inputs(result, dict(result, input_sha256=reversed_digest))
        with self.assertRaisesRegex(ValueError, "metadata"):
            receipt.require_same_inputs(result, dict(result, scope={}))
