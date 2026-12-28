"""#520 (refs #358): save and resume the incremental verifier state."""
from dataclasses import replace
import json
import os
from pathlib import Path
from random import Random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from logistream.experiments import audit_checkpoint
from logistream.experiments.audit_checkpoint import (
    CheckpointedAudit, durable_rename_supported, state)
from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import RowFirst

ROOT = Path(__file__).resolve().parents[1]
NODES = 6
SEEDS = (923, 924, 925)
STEPS = 200
POINTS = ("body-temp", "body-renamed", "register-temp", "register-written", "pruned")


def random_fact(rng):
    if rng.randrange(4) == 0:
        return None
    return rng.randrange(4) == 0, rng.randrange(NODES), rng.randrange(NODES)


def ledger(seed, steps):
    rng = Random(seed)
    m = RowFirst()
    for _ in range(steps):
        m.update(rng.randrange(24), random_fact(rng))
    return m


def replay(m, *, retain=False, cls=CheckpointedAudit):
    audit = cls(retain=retain)
    assert audit.advance(bytes(32), m.history, m.tip)
    return audit


def tampered(rng, claims, tip):
    q, a = rng.choice(claims)
    out = [(q, replace(a, tip=bytes(32) if a.tip != bytes(32) else tip[::-1]))]
    if a.path:
        out.append((q, replace(a, path=a.path[:-1])))
        out.append((q, replace(a, path=a.path + (a.path[-1],))))
    out.append((q, replace(a, objection=(a.objection or 0) + 1)))
    return out


def shortest_alternatives(m, query, length):
    """Other routes of the same length over canonical (smallest live) supports."""
    edges = {}
    for fact, n in m.active.values():
        if not fact[0]:
            row = edges.setdefault(fact[1], {})
            row[fact[2]] = min(n, row.get(fact[2], n))
    root, target = query
    found = []

    def walk(x, path):
        if len(path) == length:
            if x == target:
                found.append(tuple(path))
            return
        for y, n in sorted(edges.get(x, {}).items()):
            walk(y, path + [n])

    walk(root, [])
    return found


def crash_writer(directory, register, point):
    """Checkpoint at 20 records, advance to 30, then die at ``point``."""
    full = ledger(7, 30)
    audit = CheckpointedAudit(retain=True)
    first = RowFirst()
    for slot, fact in (json.loads(raw) for raw in full.history[:20]):
        first.update(slot, None if fact is None else tuple(fact))
    assert audit.advance(bytes(32), first.history, first.tip)
    audit.checkpoint(directory, register)
    assert audit.advance(first.tip, full.history[20:], full.tip)

    def die():
        os._exit(7)

    audit.checkpoint(directory, register, {point: die})
    os._exit(0)


@unittest.skipUnless(durable_rename_supported(), "checkpoint writes are POSIX only")
class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.reg = self.dir / "register.json"

    def tearDown(self):
        self.tmp.cleanup()

    def body_path(self):
        return self.dir / (json.loads(self.reg.read_bytes())["digest"] + ".json")

    def test_restore_every_step_matches_uninterrupted(self):
        checked = alternatives = widened = 0
        for retain in (False, True):
            for seed in SEEDS:
                rng = Random(seed)
                m = RowFirst()
                strict = IncrementalAudit(retain=retain)
                plain = CheckpointedAudit(retain=retain)
                resumed = CheckpointedAudit(retain=retain)
                for _ in range(STEPS):
                    old = m.tip
                    m.update(rng.randrange(24), random_fact(rng))
                    self.assertTrue(strict.advance(old, m.history[-1:], m.tip))
                    self.assertTrue(plain.advance(old, m.history[-1:], m.tip))
                    self.assertTrue(resumed.advance(old, m.history[-1:], m.tip))
                    self.assertIsNotNone(resumed.checkpoint(self.dir, self.reg))
                    resumed = CheckpointedAudit.restore(self.dir, self.reg, retain=retain)
                    self.assertIsNotNone(resumed)
                    self.assertEqual(state(resumed), state(plain))
                    claims = [((x, y), m.ask(x, y)) for x in range(NODES) for y in range(NODES)]
                    self.assertTrue(verify_batch(m.history, m.tip, claims))
                    self.assertTrue(strict.verify(m.tip, claims))
                    self.assertTrue(plain.verify(m.tip, claims))
                    self.assertTrue(resumed.verify(m.tip, claims))
                    extra = tampered(rng, claims, m.tip)
                    for q, a in claims:
                        for path in shortest_alternatives(m, q, len(a.path)):
                            if path != a.path:
                                extra.append((q, replace(a, path=path)))
                                alternatives += 1
                    for claim in extra:
                        verdict = resumed.verify(m.tip, [claim])
                        self.assertEqual(verdict, plain.verify(m.tip, [claim]))
                        reference = verify_batch(m.history, m.tip, [claim])
                        self.assertEqual(reference, strict.verify(m.tip, [claim]))
                        # Only another shortest route may pass here and not there.
                        if verdict != reference:
                            self.assertTrue(verdict)
                            self.assertNotEqual(claim[1].path, m.ask(*claim[0]).path)
                            self.assertEqual(len(claim[1].path), len(m.ask(*claim[0]).path))
                            widened += 1
                        checked += 1
                self.assertEqual(len(list(self.dir.glob("*.json"))), 2)
        self.assertGreater(checked, 3 * 2 * STEPS * 2)
        self.assertGreater(alternatives, 0)
        self.assertEqual(widened, alternatives)

    def test_rows_rebuilt_after_restore_and_change(self):
        m = RowFirst()
        audit = CheckpointedAudit(retain=True)
        for slot, fact in ((0, (False, 0, 1)), (1, (False, 1, 2)), (2, (False, 2, 3))):
            old = m.tip
            m.update(slot, fact)
            self.assertTrue(audit.advance(old, m.history[-1:], m.tip))
        self.assertTrue(audit.verify(m.tip, [((0, 3), m.ask(0, 3))]))
        audit.checkpoint(self.dir, self.reg)
        resumed = CheckpointedAudit.restore(self.dir, self.reg, retain=True)
        stale = m.ask(0, 3)
        self.assertTrue(resumed.verify(m.tip, [((0, 3), stale)]))
        old = m.tip
        m.update(1, None)
        self.assertTrue(resumed.advance(old, m.history[-1:], m.tip))
        current = m.ask(0, 3)
        self.assertEqual(current.path, ())
        self.assertTrue(resumed.verify(m.tip, [((0, 3), current)]))
        self.assertFalse(resumed.verify(m.tip, [((0, 3), replace(stale, tip=m.tip))]))

    def test_rejected_inputs_fall_back_to_replay(self):
        m = ledger(11, 60)
        audit = replay(m)
        audit.checkpoint(self.dir, self.reg)
        good_reg, body = self.reg.read_bytes(), self.body_path()
        good_body = body.read_bytes()
        entry = json.loads(good_reg)
        data = json.loads(good_body)

        def reset():
            for p in self.dir.glob("*.json"):
                p.unlink()
            body.write_bytes(good_body)
            self.reg.write_bytes(good_reg)

        def forge(new_data, raw=None):
            raw = raw if raw is not None else json.dumps(
                new_data, sort_keys=True, separators=(",", ":")).encode()
            from hashlib import sha256
            digest = sha256(raw).hexdigest()
            (self.dir / f"{digest}.json").write_bytes(raw)
            self.reg.write_bytes(json.dumps(dict(entry, digest=digest)).encode())

        live = data["live"]
        cases = {
            "no register": lambda: self.reg.unlink(),
            "no body": lambda: body.unlink(),
            "truncated": lambda: body.write_bytes(good_body[:-5]),
            "flipped": lambda: body.write_bytes(good_body[:40] + bytes([good_body[40] ^ 1]) + good_body[41:]),
            "register digest": lambda: self.reg.write_bytes(
                json.dumps(dict(entry, digest="0" * 64)).encode()),
            "register tip": lambda: self.reg.write_bytes(
                json.dumps(dict(entry, tip="1" * 64)).encode()),
            "register length": lambda: self.reg.write_bytes(
                json.dumps(dict(entry, length=entry["length"] + 1)).encode()),
            "register extra key": lambda: self.reg.write_bytes(
                json.dumps(dict(entry, extra=1)).encode()),
            "register bool length": lambda: self.reg.write_bytes(
                json.dumps(dict(entry, length=True)).encode()),
            "register garbage": lambda: self.reg.write_bytes(b"\xff{"),
            "noncanonical body": lambda: forge(data, json.dumps(data).encode()),
            "duplicate key": lambda: forge(None, good_body[:-1] + b',"tip":"' + entry["tip"].encode() + b'"}'),
            "wrong format": lambda: forge(dict(data, format="v0")),
            "record after length": lambda: forge(dict(data, live=live + [[data["length"] + 1, 999, [False, 0, 1]]])),
            "duplicate slot": lambda: forge(dict(data, live=live + [[data["length"], live[0][1], [False, 0, 1]]])),
            "decreasing number": lambda: forge(dict(data, live=live[::-1])),
            "bool number": lambda: forge(dict(data, live=[[True, 0, [False, 0, 1]]])),
            "short fact": lambda: forge(dict(data, live=[[1, 0, [False, 0]]])),
            "int negative flag": lambda: forge(dict(data, live=[[1, 0, [0, 0, 1]]])),
        }
        self.assertTrue(all(1 <= n <= data["length"] for n, _, _ in live))
        for name, damage in cases.items():
            with self.subTest(name):
                reset()
                damage()
                self.assertIsNone(CheckpointedAudit.restore(self.dir, self.reg), name)
                # The caller's fallback is a full replay from genesis.
                fresh = replay(m)
                self.assertEqual(state(fresh), state(audit))
        reset()
        self.assertIsNone(CheckpointedAudit.restore(self.dir, self.reg, retain=True))
        self.assertIsNotNone(CheckpointedAudit.restore(self.dir, self.reg))

    def test_foreign_or_stale_checkpoint(self):
        mine, other = ledger(21, 80), ledger(22, 80)
        replay(other).checkpoint(self.dir, self.reg)
        foreign = CheckpointedAudit.restore(self.dir, self.reg)
        self.assertIsNotNone(foreign)
        self.assertFalse(foreign.verify(mine.tip, []))
        self.assertFalse(foreign.advance(mine.tip, [], mine.tip))
        # The register's own tip is no prefix of mine: the suffix cannot match.
        foreign = CheckpointedAudit.restore(self.dir, self.reg)
        self.assertFalse(foreign.advance(foreign.tip, mine.history[foreign.length:], mine.tip))
        self.assertFalse(foreign.verify(mine.tip, []))

        prefix = RowFirst()
        for slot, fact in (json.loads(raw) for raw in mine.history[:30]):
            prefix.update(slot, None if fact is None else tuple(fact))
        replay(prefix).checkpoint(self.dir, self.reg)
        stale = CheckpointedAudit.restore(self.dir, self.reg)
        self.assertEqual(stale.length, 30)
        self.assertTrue(stale.advance(stale.tip, mine.history[30:], mine.tip))
        self.assertEqual(state(stale), state(replay(mine)))

    def test_unready_verifier_writes_nothing(self):
        m = ledger(31, 10)
        audit = replay(m)
        audit.checkpoint(self.dir, self.reg)
        before = sorted(p.name for p in self.dir.iterdir()), self.reg.read_bytes()

        def broken():
            yield m.history[0]
            raise OSError("interrupted")

        with self.assertRaises(OSError):
            audit.advance(m.tip, broken(), m.tip)
        self.assertFalse(audit.ready)
        self.assertIsNone(audit.checkpoint(self.dir, self.reg))
        self.assertEqual((sorted(p.name for p in self.dir.iterdir()), self.reg.read_bytes()), before)
        self.assertFalse(audit.advance(m.tip, [], m.tip))

    def test_process_exit_at_each_write_point(self):
        full = ledger(7, 30)
        target = replay(full, retain=True)
        for point in POINTS:
            with self.subTest(point), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                register = directory / "register.json"
                child = subprocess.run(
                    [sys.executable, "-B", "-c",
                     "import sys; from tests.test_audit_checkpoint import crash_writer; "
                     "crash_writer(*sys.argv[1:])", str(directory), str(register), point],
                    cwd=ROOT, capture_output=True, timeout=60)
                self.assertEqual(child.returncode, 7, child.stderr)
                resumed = CheckpointedAudit.restore(directory, register, retain=True)
                self.assertIsNotNone(resumed, point)
                expected = 30 if point in ("register-written", "pruned") else 20
                self.assertEqual(resumed.length, expected, point)
                if expected == 20:
                    self.assertTrue(resumed.advance(resumed.tip, full.history[20:], full.tip))
                self.assertEqual(state(resumed), state(target))
                claims = [((x, y), full.ask(x, y)) for x in range(NODES) for y in range(NODES)]
                self.assertTrue(resumed.verify(full.tip, claims))
                # The next checkpoint removes bodies and temporary files left behind.
                resumed.checkpoint(directory, register)
                self.assertEqual(len(list(directory.glob("*.json"))), 2)
                self.assertEqual(len(list(directory.iterdir())), 2)

    def test_only_managed_names_are_cleaned(self):
        m = ledger(41, 40)
        audit = replay(m)
        first = audit.checkpoint(self.dir, self.reg)
        crashed = "e" * 64 if first[0] != "e" else "f" * 64
        keep = ["notes.json", "A" * 64 + ".json", "0" * 63 + ".json",
                "0" * 64 + ".json.bak", ".tmp-notes.json", ".tmp-" + "A" * 64 + ".json"]
        for name in keep:
            (self.dir / name).write_bytes(b"{}")
        (self.dir / ("0" * 64 + ".json")).mkdir()
        (self.dir / f".tmp-{crashed}.json").write_bytes(b"partial")
        (self.dir / f".tmp-{first}.json").write_bytes(b"partial")
        old = m.tip
        m.update(0, (False, 1, 2))
        self.assertTrue(audit.advance(old, m.history[-1:], m.tip))
        second = audit.checkpoint(self.dir, self.reg)
        self.assertNotEqual(first, second)
        names = sorted(p.name for p in self.dir.iterdir())
        self.assertEqual(names, sorted(keep + ["0" * 64 + ".json", f"{second}.json", "register.json"]))
        restored = CheckpointedAudit.restore(self.dir, self.reg)
        self.assertEqual(state(restored), state(replay(m)))


class PlatformTests(unittest.TestCase):
    def test_unsupported_platform_refuses_before_writing(self):
        m = ledger(51, 10)
        audit = replay(m)
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(audit_checkpoint, "durable_rename_supported", lambda: False):
            directory = Path(tmp)
            with self.assertRaises(NotImplementedError):
                audit.checkpoint(directory, directory / "register.json")
            self.assertEqual(list(directory.iterdir()), [])
        self.assertTrue(audit.verify(m.tip, []))


if __name__ == "__main__":
    unittest.main()
