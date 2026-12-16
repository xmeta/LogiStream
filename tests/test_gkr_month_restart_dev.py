"""Two independent Python invocations; the test parent retains source bytes only."""
from dataclasses import replace
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import unittest

from logistream.core import gkr_month_age as month, gkr_replay as local
from reproduction import gkr_month_restart_dev as restart
from tests.test_gkr_month_age import RULE, OLD, WITHDRAW, NEW, query, store

ROWS = (RULE, OLD, WITHDRAW, NEW)
SHA = "a6517c7b65b58d02a3f2ce6c81ad9913b21d4f00614e4294ecaf04843d59414a"
ENDS = (2, 4)
ROOT = Path(__file__).resolve().parents[1]
PYTHON = [sys.executable, "-B", "-E", "-S"]


def read_child(raw, digest=SHA, ends=ENDS, selected=4):
    return subprocess.run(PYTHON + ["-m", "reproduction.gkr_month_restart_dev",
                                     digest, json.dumps(ends), json.dumps(selected)],
                          input=raw, cwd=ROOT, capture_output=True, timeout=30)


class MonthRestartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Producer exits before consumers start. Neither pins nor answers are sent.
        writer = ("import sys; from tests.test_gkr_month_age import RULE, OLD, WITHDRAW, NEW, store; "
                  "from reproduction.gkr_month_restart_dev import encode; "
                  "sys.stdout.buffer.write(encode(store(RULE, OLD, WITHDRAW, NEW).log))")
        cls.raw = subprocess.run(PYTHON + ["-c", writer], cwd=ROOT, capture_output=True,
                                 check=True, timeout=30).stdout
        if sha256(cls.raw).hexdigest() != SHA:
            raise ValueError("unexpected source bytes")

    def test_both_commit_cuts_in_fresh_processes(self):
        for end in ENDS:
            child = read_child(self.raw, selected=end)
            self.assertEqual(child.returncode, 0, child.stderr)
            data = json.loads(child.stdout)
            self.assertEqual(data["ids"], ["r", "m", "u", "d"][:end])
            self.assertEqual(len(data["cells"]), 6)
            for pos, (known, day, before, after) in enumerate((
                    (1, 19, [25, 26], [25]), (1, 20, [25, 26], [26]), (1, 31, [26], [26]),
                    (2, 19, [25, 26], [25]), (2, 20, [25, 26], [26]), (2, 31, [26], [26]))):
                corrected = end == 4 and known == 2
                sources = (RULE, WITHDRAW, NEW) if corrected else (RULE, OLD)
                self.assertEqual(data["cells"][pos], dict(
                    valid=day, known=known, precision="day" if corrected else "month",
                    status="VALUE", value=after if corrected else before, trust="Inferred",
                    rule=["r", 1], deps=[row.rid for row in sources],
                    origins=[row.evidence for row in sources]))

    def test_preserves_types_and_requires_new_owner(self):
        original = store(*ROWS)
        restored = restart.restore(self.raw, SHA, ENDS, 4)
        self.assertEqual(local._key(tuple(restored.log)), local._key(ROWS))
        self.assertIs(type(restored.log[1].value), tuple)
        self.assertIs(type(restored.log[3].value), date)
        for row in restored.log:
            self.assertIs(restored._ids[row.rid], row)
            self.assertIsNot(original._ids[row.rid], row)
        old, live = local.pin(original), local.pin(restored)
        q = query()
        item = month.bind_month_age_v1(original, old, q, 100)
        self.assertIsNotNone(item)
        self.assertIsNone(month.bind_month_age_v1(restored, old, q, 100))
        self.assertIsNone(month.replay_month_age_v1(restored, live, q, 100, item))

    def test_wrong_digest_cut_and_torn_source_fail_in_child(self):
        for raw, digest, ends, selected in (
                (self.raw[:-1], SHA, ENDS, 4), (self.raw, "0" * 64, ENDS, 4),
                (self.raw, SHA, (1, 2, 4), 4), (self.raw, SHA, (2, 3, 4), 4),
                (self.raw, SHA, ENDS, 3), (self.raw, SHA, ENDS, 2.0)):
            child = read_child(raw, digest, ends, selected)
            self.assertNotEqual(child.returncode, 0)
            self.assertEqual(child.stdout, b"")
            self.assertIn(b"ValueError", child.stderr)

    def test_wrong_shapes_are_invalid_even_with_matching_digest(self):
        def reject(raw):
            with self.assertRaises(ValueError):
                restart.restore(raw, sha256(raw).hexdigest(), ENDS, 4)

        data = json.loads(self.raw)
        for bad in (data[:3], data + data[:1], data[::-1], data[:2] + data[3:]):
            reject(json.dumps(bad, separators=(",", ":"), sort_keys=True).encode())
        for changed in (b"true", b"12.0", b"0", b"13", b'"12"', b"null", b"{}"):
            reject(self.raw.replace(b"[2000,12]", b"[2000," + changed + b"]"))
        for old, new in ((b'{"birth_month":[2000,12]}', b"[2000,12]"),
                         (b'{"date":"2000-12-20"}', b'"2000-12-20"'),
                         (b'"target":"m"', b'"target":"u"'),
                         (b'"version":1', b'"version":true'),
                         (b'"rid":"m"', b'"rid":"m","rid":"m"'),
                         (b'"valid_to":null,', b"")):
            reject(self.raw.replace(old, new))
        for bad in ([2000, 12], (2000, True), (2000, 12.0)):
            with self.assertRaises(ValueError):
                restart.encode((RULE, replace(OLD, value=bad), WITHDRAW, NEW))

    def test_invalid_suffix_rejected_for_both_cuts_even_with_matching_digest(self):
        backwards = date(2026, 11, 30)
        for trailing, cause in (
            ((replace(WITHDRAW, known_at=backwards), replace(NEW, known_at=backwards)),
             b"transaction time went backwards"),
            ((replace(WITHDRAW, entity="different_person"), NEW), b"retraction entity mismatch"),
        ):
            raw = restart.encode((RULE, OLD, *trailing))
            digest = sha256(raw).hexdigest()
            self.assertNotEqual(digest, SHA)
            for end in ENDS:
                with self.subTest(cause=cause, end=end):
                    child = read_child(raw, digest, selected=end)
                    self.assertNotEqual(child.returncode, 0)
                    self.assertEqual(child.stdout, b"")
                    self.assertIn(cause, child.stderr)

    def test_changed_source_requires_new_pin_and_changes_result(self):
        raw = restart.encode((RULE, OLD, WITHDRAW, replace(NEW, value=date(2000, 12, 19))))
        with self.assertRaises(ValueError):
            restart.restore(raw, SHA, ENDS, 4)
        # A legitimate suffix change cannot affect a shorter cut, even when
        # the requested knowledge time lies after the missing correction.
        alternative = sha256(raw).hexdigest()
        prefix = read_child(self.raw, selected=2)
        changed_prefix = read_child(raw, digest=alternative, selected=2)
        self.assertEqual(prefix.returncode, 0, prefix.stderr)
        self.assertEqual(changed_prefix.returncode, 0, changed_prefix.stderr)
        self.assertEqual(json.loads(changed_prefix.stdout), json.loads(prefix.stdout))
        self.assertEqual(json.loads(prefix.stdout)["ids"], ["r", "m"])

        child = read_child(raw, digest=alternative)
        self.assertEqual(child.returncode, 0, child.stderr)
        cells = json.loads(child.stdout)["cells"]
        self.assertEqual((cells[0]["value"], cells[3]["value"]), ([25, 26], [26]))
