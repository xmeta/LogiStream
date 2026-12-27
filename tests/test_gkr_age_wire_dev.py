from dataclasses import replace
import os
from tempfile import TemporaryFile
from threading import Thread
import subprocess
import unittest

from tests.test_gkr_month_age import RULE, OLD, WITHDRAW, NEW
from reproduction.gkr_age_wire_dev import canonical, check, encode, derive, parse, sha256, sys, MAX

class WireTests(unittest.TestCase):
    def setUp(self):
        side = replace(OLD, rid="other-month", entity="other")
        self.a = canonical(encode([RULE, OLD, side, WITHDRAW, NEW]))
        self.b = canonical(encode([RULE, replace(OLD, evidence="other coarse source"), side,
                                   WITHDRAW, replace(NEW, evidence="other corrected source")]))
        self.scope = dict(digest=sha256(self.a).hexdigest(), ends=[3, 5], selected=5,
                          entity="p", valid_utc="2026-12-31T12:00:00+00:00",
                          known_through="2026-12-02", clock=dict(version="A",
                          switch_utc="2026-12-29T00:00:00+00:00", before=0, after=0),
                          tz="UTC", calendar="gregorian", leap="feb28", budget=100)
        self.expected = derive(self.a, self.scope)

    def child(self, raw, scope, candidate):
        self.assertLessEqual(len(raw), MAX)
        rd, wr = os.pipe()
        try:
            child = subprocess.Popen([sys.executable, "-B", "-E", "-S", "-m",
                "reproduction.gkr_age_wire_dev", canonical(scope).decode(), str(rd)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(rd,))
        except BaseException:
            os.close(wr)
            raise
        finally:
            os.close(rd)

        def feed():
            try:
                with os.fdopen(wr, "wb") as source:
                    source.write(raw)
            except BrokenPipeError:
                pass  # Closed by an early child rejection, including timeout cleanup.

        writer = Thread(target=feed)
        writer.start()
        try:
            stdout, stderr = child.communicate(candidate, timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate()
            raise
        finally:
            writer.join(timeout=5)
        self.assertFalse(writer.is_alive())
        return subprocess.CompletedProcess(child.args, child.returncode, stdout, stderr)

    def test_independent_source_clock_cross_product(self):
        for raw, clock_b in ((self.a,False), (self.b,False), (self.a,True), (self.b,True)):
            s = dict(self.scope, digest=sha256(raw).hexdigest())
            if clock_b:
                s["clock"] = dict(s["clock"], version="B", after=60)
            claim = derive(raw, s)
            self.assertEqual(parse(claim)["result"]["value"], [26])
            self.assertEqual(parse(claim)["valid_day"], "2026-12-31")
            got = self.child(self.a, self.scope, claim)
            self.assertEqual(got.returncode, 0 if raw == self.a and not clock_b else 1, got.stderr)
            actual = self.child(raw, s, claim)
            self.assertEqual((actual.returncode, actual.stdout), (0, claim), actual.stderr)

    def test_old_and_torn_source(self):
        old = dict(self.scope, selected=3,known_through="2026-12-01")
        claim = derive(self.a, old)
        self.assertEqual(parse(claim)["result"]["value"], [26])
        self.assertEqual(self.child(self.a,self.scope,claim).returncode, 1)
        self.assertEqual(self.child(self.a,old,claim).returncode, 0)
        self.assertEqual(self.child(self.a[:-1],self.scope,self.expected).returncode, 1)

    def test_one_field_at_a_time(self):
        for key, value in (("valid_day","2026-12-30"), ("precision","month"),
                           ("evaluator","old"), ("wire","wrong")):
            cand = parse(self.expected)
            cand[key] = value
            self.assertEqual(self.child(self.a,self.scope,canonical(cand)).returncode, 1)
        for change in ("ages", "origin", "clock"):
            cand = parse(self.expected)
            if change == "ages":
                cand["result"]["value"] = [25,26]
            elif change == "origin":
                cand["sources"][-1][1]["evidence"] = "other"
            else:
                cand["scope"]["clock"]["after"] = 1
            self.assertEqual(self.child(self.a,self.scope,canonical(cand)).returncode, 1)

    def test_source_larger_than_typical_small_pipe(self):
        rows = parse(self.a)
        rows[2][1]["evidence"] = "synthetic trace " * 3000
        raw = canonical(rows)
        self.assertGreater(len(raw), 32768)
        s = dict(self.scope, digest=sha256(raw).hexdigest())
        claim = derive(raw, s)
        replay = self.child(raw, s, claim)
        self.assertEqual((replay.returncode, replay.stdout), (0, claim), replay.stderr)

    def test_derive_response_frame_limit(self):
        # The response repeats the selected evidence and trusted scope. These
        # independently fixed source fixtures size the full canonical response,
        # rather than deriving the limit from the producer's own output.
        for budget, status, first_n in ((100, "VALUE", 64498), (32, "UNKNOWN", 64482)):
            for delta in (-1, 0, 1):
                with self.subTest(budget=budget, delta=delta):
                    rows = [RULE, replace(OLD, evidence="x" * (first_n + delta + 1))]
                    raw = canonical(encode(rows))
                    s = dict(self.scope, digest=sha256(raw).hexdigest(),
                             ends=[2], selected=2, known_through="2026-12-01",
                             budget=budget)
                    result = dict(status=status, value=[26] if budget == 100 else None,
                                  reason="" if budget == 100 else "budget exhausted",
                                  assumptions=[], deps=["r", "m"], rule=["r", 1],
                                  trust="Inferred" if budget == 100 else "Unknown",
                                  kind="Derived")
                    expected = canonical(dict(wire="gkr-age-wire-dev/1",
                                              evaluator="gkr-month-age-reconstruction/1",
                                              scope=s, valid_day="2026-12-31",
                                              precision="month", result=result,
                                              sources=encode(rows)))
                    self.assertLessEqual(len(raw), MAX)
                    self.assertLessEqual(len(canonical(s)), MAX)
                    self.assertEqual(len(expected), MAX + delta)
                    if delta <= 0:
                        actual = derive(raw, s)
                        self.assertEqual(actual, expected)
                        self.assertEqual(parse(actual)["sources"], parse(raw))
                        self.assertEqual(check(raw, s, actual), actual)
                    else:
                        with self.assertRaisesRegex(ValueError, "^response frame too large$"):
                            derive(raw, s)
                        self.assertIsNone(check(raw, s, expected))
                        self.assertIsNone(check(raw, s, self.expected))

    def test_input_archive_limit_is_independent_of_response(self):
        for delta in (-1, 0, 1):
            with self.subTest(delta=delta, selected="large dependency"):
                rows = [RULE, replace(OLD, evidence="x" * (65107 + delta))]
                raw = canonical(encode(rows))
                s = dict(self.scope, digest=sha256(raw).hexdigest(), ends=[2],
                         selected=2, known_through="2026-12-01")
                self.assertEqual(len(raw), MAX + delta)
                why = "response frame too large" if delta <= 0 else "invalid frame size"
                with self.assertRaisesRegex(ValueError, "^" + why + "$"):
                    derive(raw, s)
                self.assertIsNone(check(raw, s, self.expected))

            for selected in (2, 3):
                with self.subTest(delta=delta, selected=selected):
                    side = replace(OLD, rid="other-month", entity="other",
                                   evidence="x" * (64857 + delta))
                    raw = canonical(encode([RULE, OLD, side]))
                    s = dict(self.scope, digest=sha256(raw).hexdigest(), ends=[2, 3],
                             selected=selected, known_through="2026-12-01")
                    self.assertEqual(len(raw), MAX + delta)
                    if delta <= 0:
                        claim = derive(raw, s)
                        self.assertEqual(len(claim), 1062)
                        self.assertEqual(parse(claim)["sources"], parse(raw)[:2])
                        self.assertEqual(parse(claim)["result"]["value"], [26])
                        self.assertEqual(check(raw, s, claim), claim)
                    else:
                        with self.assertRaisesRegex(ValueError, "^invalid frame size$"):
                            derive(raw, s)

    def test_response_limit_also_applies_to_echoed_scope(self):
        raw = canonical(encode([RULE, OLD]))
        for delta in (-1, 0, 1):
            with self.subTest(delta=delta):
                s = dict(self.scope, digest=sha256(raw).hexdigest(), ends=[2], selected=2,
                         known_through="2026-12-01", entity="x" * (64693 + delta))
                result = dict(status="UNKNOWN", value=None, reason="no active birth evidence",
                              assumptions=[], deps=["r"], rule=["r", 1],
                              trust="Unknown", kind="Derived")
                expected = canonical(dict(wire="gkr-age-wire-dev/1",
                                          evaluator="gkr-month-age-reconstruction/1",
                                          scope=s, valid_day="2026-12-31",
                                          precision="none", result=result,
                                          sources=encode([RULE])))
                self.assertLessEqual(len(raw), MAX)
                self.assertLessEqual(len(canonical(s)), MAX)
                self.assertEqual(len(expected), MAX + delta)
                if delta <= 0:
                    actual = derive(raw, s)
                    self.assertEqual(actual, expected)
                    self.assertEqual(parse(actual)["result"]["status"], "UNKNOWN")
                    self.assertEqual(check(raw, s, actual), actual)
                else:
                    with self.assertRaisesRegex(ValueError, "^response frame too large$"):
                        derive(raw, s)
                    self.assertIsNone(check(raw, s, expected))

    def test_response_limit_does_not_relax_archive_canonicality(self):
        raw = canonical(encode([RULE, OLD]))
        s = dict(self.scope, digest=sha256(raw).hexdigest(), ends=[2], selected=2,
                 known_through="2026-12-01")
        claim = derive(raw, s)
        duplicate = canonical(encode([RULE, OLD, OLD]))
        duplicate_key = raw.replace(b'"rid":"m"', b'"rid":"m","rid":"m"')
        for bad, ends, message in (
                (duplicate, [2, 3], "duplicate record id"),
                (raw + b" ", [2], "noncanonical frame"),
                (duplicate_key, [2], "noncanonical frame")):
            with self.subTest(message=message):
                pin = dict(s, digest=sha256(bad).hexdigest(), ends=ends)
                with self.assertRaisesRegex(ValueError, "^" + message + "$"):
                    derive(bad, pin)
                self.assertIsNone(check(bad, pin, claim))
        self.assertEqual(check(raw, s, claim), claim)

    def test_writer_exits_before_trusted_commit_selection_and_replay(self):
        # These commit pins are fixture inputs, independent of the writer and of
        # the claim. The two sealed archives differ only in the committed suffix.
        pins = ("4dc058d07137f504318d29b5157d6ff969c96915bd0a227195329729b2ec26fc",
                "0298efa0ad28118531bcd2c076fd19a0bec916f477cad90472aab9c7cb1418f2")
        writer = """import sys
from dataclasses import replace
from tests.test_gkr_month_age import RULE, OLD, WITHDRAW, NEW
from reproduction.gkr_age_wire_dev import canonical, encode
side = replace(OLD, rid="other-month", entity="other")
different = replace(NEW, evidence="different committed source")
records = [RULE, OLD, side, WITHDRAW, different if sys.argv[1] == "B" else NEW]
if sys.argv[1] == "pending":
    records.append(replace(side, rid="not-committed", known_at=NEW.known_at))
sys.stdout.buffer.write(canonical(encode(records)))
"""
        archives = {}
        for mode in ("A", "B", "pending"):
            with TemporaryFile() as target:
                result = subprocess.run([sys.executable, "-B", "-E", "-S", "-c", writer, mode],
                                        stdout=target, stderr=subprocess.PIPE, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                target.seek(0)
                archives[mode] = target.read(MAX + 1)
        a, b, pending = (archives[k] for k in ("A", "B", "pending"))
        self.assertEqual(tuple(sha256(raw).hexdigest() for raw in (a, b)), pins)
        old_a = dict(self.scope, digest=pins[0], selected=3, known_through="2026-12-01")
        old_b = dict(old_a, digest=pins[1])
        new_a = dict(self.scope, digest=pins[0])
        new_b = dict(new_a, digest=pins[1])
        oa, ob = derive(a, old_a), derive(b, old_b)
        na, nb = derive(a, new_a), derive(b, new_b)
        # The independently selected commits produce valid receipts for themselves.
        for raw, scope, receipt in ((a, old_a, oa), (b, old_b, ob),
                                    (a, new_a, na), (b, new_b, nb)):
            got = self.child(raw, scope, receipt)
            self.assertEqual((got.returncode, got.stdout), (0, receipt), got.stderr)
        self.assertEqual(parse(oa)["result"], parse(ob)["result"])
        self.assertEqual(parse(oa)["sources"], parse(ob)["sources"])
        self.assertEqual(parse(na)["result"]["value"], parse(nb)["result"]["value"])
        self.assertNotEqual(parse(na)["sources"], parse(nb)["sources"])
        # Same archive but different committed cuts; same prefix but distinct full
        # archives; and equal age but different committed correction evidence.
        for raw, scope, receipt in ((a, new_a, oa), (a, old_a, na),
                                    (b, old_b, oa), (b, new_b, na)):
            self.assertEqual(self.child(raw, scope, receipt).returncode, 1)
        # Even if the transport digest is independently supplied for these bytes,
        # the last *committed* end is still 5; no cut at 6 has authority.
        for selected, good in ((3, oa), (5, na), (6, na)):
            s = dict(old_a if selected == 3 else new_a, digest=sha256(pending).hexdigest(),
                     selected=selected)
            claim = parse(good)
            claim["scope"] = s
            self.assertEqual(self.child(pending, s, canonical(claim)).returncode, 1)

    def test_full_log_validation_even_for_early_cut(self):
        bad = parse(self.a)
        bad[3][1]["target"] = "absent"
        raw = canonical(bad)
        s = dict(self.scope, selected=3,digest=sha256(raw).hexdigest())
        good_scope = dict(s, digest=sha256(self.a).hexdigest())
        good = derive(self.a, good_scope)
        self.assertEqual(self.child(self.a, good_scope, good).returncode, 0)
        matching = parse(good)
        matching["scope"]["digest"] = s["digest"]
        claim = canonical(matching)
        self.assertEqual(self.child(raw, s, claim).returncode, 1)

if __name__ == "__main__":
    unittest.main()
