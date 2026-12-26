"""Synthetic batch/native-single equivalence and actual shared-work counts."""
from collections import Counter
from contextlib import contextmanager
import itertools
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core import ledger
from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import Outcome, SnapshotStore, admit, raw, retract
from reproduction import snapshot_follow_batch_dev as batch
from reproduction import snapshot_follow_view_dev as single
from reproduction.snapshot_follow_view_dev import FollowAnswer, ReadView, _LedgerView, _SnapshotView


Q = "ancestor(a,c)"
FIRST = "ancestor(a,b)"
ABSENT = "ancestor(c,a)"
QUERIES = (Q, FIRST, ABSENT, Q, "parent(a,c)", None)
WHOLE = tuple("ancestor(%s,%s)" % pair for pair in itertools.product("abcdefgh", repeat=2))


class SnapshotFollowBatchTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "synthetic # batch.sqlite"
        self.writer = SnapshotStore(self.path)
        self.addCleanup(self.writer.close)
        self.reader = SnapshotStore(self.path)
        self.addCleanup(self.reader.close)
        self.tip = self.writer.append(
            GENESIS, (raw(("a", "b")), admit(("a", "b"), 1),
                      raw(("b", "c")), admit(("b", "c"), 3)))

    def publish(self, job):
        staged = self.writer.stage(job, self.tip)
        self.assertEqual(staged.status, "STAGED")
        committed = self.writer.publish(job, self.tip)
        self.assertEqual(committed.status, "COMMITTED")
        self.assertEqual(committed.snapshot, staged.snapshot)
        return committed.snapshot

    def follow(self, texts=QUERIES, principal="public", tip=None, path=None):
        return batch.answer_current_many(self.path if path is None else path, texts,
                                         tip=self.tip if tip is None else tip,
                                         principal=principal)

    def native_singles(self, texts=QUERIES, principal="public", tip=None, path=None):
        return tuple(single.answer_current(self.path if path is None else path, text,
                                           tip=self.tip if tip is None else tip,
                                           principal=principal) for text in texts)

    def assertMatches(self, texts=QUERIES, principal="public", tip=None, path=None):
        expected = self.native_singles(texts, principal, tip, path)
        result = self.follow(texts, principal, tip, path)
        self.assertIs(type(result), tuple)
        self.assertEqual(len(result), len(texts))
        self.assertEqual(result, expected)
        return result

    def assertUnknown(self, answer, reason=None):
        self.assertEqual(answer.outcome.status, "UNKNOWN")
        self.assertEqual(answer.outcome.snapshot, "")
        self.assertIsNone(answer.view)
        if reason is not None:
            self.assertEqual(answer.outcome.detail, reason)

    def assertAllValidDeferred(self, result, reason):
        self.assertEqual(len(result), len(QUERIES))
        for index, item in enumerate(result):
            self.assertUnknown(item, reason if index < 4 else "invalid query")

    def test_envelope_empty_and_invalid_inputs_do_not_read(self):
        class TupleSubclass(tuple):
            pass

        class UnusablePath:
            def __fspath__(self):
                raise AssertionError("path must not be inspected")

        with patch.object(batch, "_open_reader", side_effect=AssertionError("reader")):
            self.assertEqual(batch.answer_current_many(
                UnusablePath(), (), tip=None, principal=None), ())
            for texts in ([], [Q], iter((Q,)), TupleSubclass((Q,)), (Q,) * 65):
                with self.subTest(type=type(texts)):
                    with self.assertRaises(ValueError):
                        batch.answer_current_many(UnusablePath(), texts, tip=self.tip,
                                                  principal="public")
            bad = ("parent(a,b)", None, b"ancestor(a,b)", "ancestor(a,z)", "\ud800")
            results = batch.answer_current_many(UnusablePath(), bad, tip=self.tip,
                                                principal="public")
            for item in results:
                self.assertUnknown(item, "invalid query")
            # Common input validation precedes parsing, as in answer_current.
            for tip, principal in ((None, "public"), ("f"*63, "public"),
                                   ("Z"*64, "public"), (self.tip, None), (self.tip, "")):
                results = batch.answer_current_many(UnusablePath(), QUERIES, tip=tip,
                                                    principal=principal)
                self.assertEqual(len(results), len(QUERIES))
                for item in results:
                    self.assertUnknown(item, "invalid caller pin or principal")

    def test_static_full_denominators_order_and_views(self):
        snapshot = self.publish("a")
        for k in (1, 8, 32, 64):
            groups = ((Q,) * k, WHOLE[:k],
                      tuple(QUERIES[i % len(QUERIES)] for i in range(k)))
            for number, texts in enumerate(groups):
                with self.subTest(k=k, group=number):
                    results = self.assertMatches(texts)
                    self.assertEqual(len(results), k)
                    for text, result in zip(texts, results, strict=True):
                        if result.view is not None:
                            self.assertEqual(
                                result.outcome, self.reader.answer(snapshot, text, self.tip))
                            self.assertEqual(result.view, ReadView(
                                self.tip, 1, snapshot, 0, ledger.parse(text, "ancestor"),
                                "public"))
                        elif result.outcome.status == "UNKNOWN":
                            self.assertUnknown(result, "invalid query")
        results = self.assertMatches()
        self.assertEqual(results[0], results[3])
        self.assertEqual(results[0].outcome.detail, "1,3")
        self.assertEqual(results[1].outcome.detail, "1")
        self.assertEqual(results[2].outcome.status, "NOT_IN_SNAPSHOT")
        self.assertEqual(results[2].outcome.detail, "absent at watermark 4")
        self.assertFalse(self.reader.db.in_transaction)

    def test_unpublished_empty_raw_and_lagging_raw_retract_readmit(self):
        self.assertAllValidDeferred(self.assertMatches(), "no published snapshot")
        self.writer.stage("a", self.tip)
        self.assertAllValidDeferred(self.assertMatches(), "no published snapshot")
        self.assertEqual(self.writer.publish("a", self.tip).status, "COMMITTED")
        self.assertMatches()
        old_tip = self.tip
        self.tip = self.writer.append(
            self.tip, (raw(("c", "d")), admit(("c", "d"), 5)))
        self.assertAllValidDeferred(self.assertMatches(), "current raw cut not established")
        self.assertAllValidDeferred(self.assertMatches(tip=old_tip),
                                    "current raw cut not established")
        self.publish("b")
        self.assertEqual(self.assertMatches(("ancestor(a,d)",))[0].outcome.detail, "1,3,5")
        self.tip = self.writer.append(self.tip, (retract(("b", "c"), 3),))
        self.assertAllValidDeferred(self.assertMatches(), "current raw cut not established")
        self.publish("c")
        self.assertEqual(self.assertMatches()[0].outcome.status, "NOT_IN_SNAPSHOT")
        # Same immutable raw ID, new admission event; old cut still lags.
        self.tip = self.writer.append(self.tip, (admit(("b", "c"), 3),))
        self.assertAllValidDeferred(self.assertMatches(), "current raw cut not established")
        self.publish("d")
        self.assertEqual(self.assertMatches()[0].outcome.detail, "1,3")

        empty_path = self.path.with_name("empty.sqlite")
        empty = SnapshotStore(empty_path)
        self.addCleanup(empty.close)
        empty.policy("ACL", 1, "admin")
        self.assertEqual(empty.stage("empty", GENESIS).status, "STAGED")
        committed = empty.publish("empty", GENESIS)
        self.assertEqual(committed.status, "COMMITTED")
        results = self.assertMatches((Q, ABSENT), tip=GENESIS, path=empty_path)
        for text, result in zip((Q, ABSENT), results, strict=True):
            self.assertEqual(result.outcome, Outcome("NOT_IN_SNAPSHOT",
                                                    "absent at watermark 0",
                                                    committed.snapshot))
            self.assertEqual(result.view, ReadView(
                GENESIS, 1, committed.snapshot, 1, ledger.parse(text, "ancestor"),
                "public"))

    def test_policy_and_other_principals_never_reuse_previous_view(self):
        snapshot = self.publish("a")
        baseline = self.assertMatches()
        self.writer.policy("ACL", 3, "admin")
        public = self.assertMatches()
        self.assertUnknown(public[0], "support withdrawn or not visible")
        self.assertEqual(public[1].outcome.detail, "1")
        self.assertEqual(public[2].view.policy_seq, 1)
        admin = self.assertMatches(principal="admin")
        self.assertEqual(admin[0].outcome.detail, "1,3")
        self.assertEqual(admin[0].view.principal, "admin")
        self.assertUnknown(self.assertMatches(principal="other")[0],
                           "support withdrawn or not visible")
        self.writer.policy("ACL", 3, "admin,public")
        after = self.assertMatches()
        self.assertEqual(after[0].outcome, baseline[0].outcome)
        self.assertEqual(after[0].view.policy_seq, 2)
        self.assertNotEqual(after[0].view, baseline[0].view)
        self.writer.policy("DELETE", 1)
        for principal in ("public", "admin"):
            result = self.assertMatches(principal=principal)
            self.assertUnknown(result[0], "support withdrawn or not visible")
            self.assertUnknown(result[1], "support withdrawn or not visible")
            self.assertEqual(result[2].view.snapshot, snapshot)

    def test_rollback_epoch_and_verifier_reselection(self):
        old = self.publish("a")
        first = self.assertMatches()
        newer = self.publish("b")
        self.assertNotEqual(newer, old)
        middle = self.assertMatches()
        self.assertEqual(middle[0].view.epoch, 2)
        self.assertEqual(self.writer.rollback(newer, old).status, "COMMITTED")
        back = self.assertMatches()
        self.assertEqual(back[0].outcome, first[0].outcome)
        self.assertEqual(back[0].view.epoch, 3)
        self.assertNotEqual(first[0].view, back[0].view)
        self.writer.set_verifier("replay-v1")
        self.assertAllValidDeferred(self.assertMatches(), "unsupported verifier state")
        self.publish("c")
        self.assertAllValidDeferred(self.assertMatches(), "unsupported verifier state")
        self.writer.set_verifier("replay-v2")
        self.writer.set_verifier("replay-v1")
        self.assertAllValidDeferred(self.assertMatches(), "unsupported verifier state")

    def test_manifest_and_policy_sequence_gates(self):
        self.writer.policy("ACL", 3, "admin,public")
        snapshot = self.publish("a")
        self.assertMatches()
        # Synthetic invalid committed manifest: hash/ID validation precedes
        # verifier, raw and body access. The runtime does not trust this edit.
        with self.writer.db:
            payload = self.writer.db.execute(
                "SELECT manifest FROM snapshots WHERE id=?", (snapshot,)).fetchone()[0]
            self.writer.db.execute("UPDATE snapshots SET manifest=? WHERE id=?",
                                   ("{}", snapshot))
        self.assertAllValidDeferred(self.assertMatches(),
                                    "committed manifest does not match snapshot")
        with self.writer.db:
            self.writer.db.execute("UPDATE snapshots SET manifest=? WHERE id=?",
                                   (payload, snapshot))
        self.assertMatches()
        # Simulate incomplete policy history: the manifest's observed policy
        # watermark must not be ahead of the current policy history.
        with self.writer.db:
            self.writer.db.execute("DELETE FROM policy WHERE seq=1")
        self.assertAllValidDeferred(self.assertMatches(), "policy history not established")

    def test_wrong_tip_corrupt_body_and_internal_history_digest(self):
        snapshot = self.publish("a")
        self.assertAllValidDeferred(self.assertMatches(tip=GENESIS),
                                    "current raw cut not established")
        manifest, _ = self.writer._committed_manifest(snapshot)
        body = self.writer.bodies / manifest["body"]
        body.write_bytes(b"corrupt")
        self.assertAllValidDeferred(self.assertMatches(),
                                    "corrupt derived body; rebuild from raw")
        self.assertEqual(self.writer.rebuild(snapshot, self.tip).status, "COMMITTED")
        self.assertMatches()
        # Synthetic fault: corrupt an intermediate digest, preserving the tail
        # that passed the initial manifest/tip gate. Full native replay is needed.
        with self.writer.db:
            original = self.writer.db.execute(
                "SELECT digest FROM events WHERE n=2").fetchone()[0]
            self.writer.db.execute("UPDATE events SET digest=? WHERE n=2", ("0"*64,))
        self.assertAllValidDeferred(
            self.assertMatches(), "raw tip or history unavailable; retry on a fresh reader")
        with self.writer.db:
            self.writer.db.execute("UPDATE events SET digest=? WHERE n=2", (original,))
        self.assertMatches()

    def test_read_only_open_and_rollback_failure_never_fall_back(self):
        self.publish("a")
        missing = self.path.with_name("missing # store.sqlite")
        self.assertAllValidDeferred(self.assertMatches(path=missing),
                                    "fresh read view unavailable")
        self.assertFalse(missing.exists())
        self.assertFalse(missing.with_name(missing.name + ".bodies").exists())
        self.assertAllValidDeferred(self.assertMatches(path=self.reader.db), "invalid store path")
        options = {"uri": True, "isolation_level": None}
        if hasattr(sqlite3, "LEGACY_TRANSACTION_CONTROL"):
            options["autocommit"] = sqlite3.LEGACY_TRANSACTION_CONTROL
        with patch.object(single.sqlite3, "connect",
                          side_effect=sqlite3.OperationalError("read-only unavailable")) as connect:
            self.assertAllValidDeferred(self.follow(), "fresh read view unavailable")
        connect.assert_called_once_with(self.path.absolute().as_uri() + "?mode=ro", **options)

        real_open = single._open_reader
        connections = []

        class RollbackFault:
            def __init__(self, db):
                self.db = db

            def execute(self, sql, *args):
                if sql == "ROLLBACK":
                    raise sqlite3.OperationalError("synthetic rollback failure")
                return self.db.execute(sql, *args)

        @contextmanager
        def broken_open(path):
            with real_open(path) as view:
                connections.append(view.db)
                view.db = RollbackFault(view.db)
                yield view

        with patch.object(batch, "_open_reader", side_effect=broken_open):
            result = self.follow()
        self.assertAllValidDeferred(result, "fresh read view unavailable")
        self.assertEqual(len(connections), 1)
        with self.assertRaises(sqlite3.ProgrammingError):
            connections[0].execute("SELECT 1")
        self.assertMatches()

    def test_caller_active_transaction_and_unconsumed_cursor_are_untouched(self):
        self.publish("a")
        baseline = self.assertMatches()
        self.reader.db.execute("BEGIN")
        try:
            self.reader.db.execute("INSERT INTO policy(kind,raw,value) VALUES('ACL',3,'admin')")
            self.assertEqual(self.follow(), baseline)
            self.assertTrue(self.reader.db.in_transaction)
            self.assertEqual(self.reader._policy_seq(), 1)
            self.assertEqual(self.writer._policy_seq(), 0)
        finally:
            self.reader.db.rollback()

        cursor = self.reader.db.execute("SELECT n FROM events ORDER BY n")
        try:
            self.assertEqual(cursor.fetchone(), (1,))
            self.writer.policy("ACL", 3, "admin")
            public = self.assertMatches()
            self.assertUnknown(public[0], "support withdrawn or not visible")
            self.assertEqual(self.assertMatches(principal="admin")[0].outcome.detail, "1,3")
            self.assertEqual(cursor.fetchall(), [(2,), (3,), (4,)])
        finally:
            cursor.close()
        self.assertFalse(self.reader.db.in_transaction)

    def test_pointer_read_pins_all_requests_across_writer_commit(self):
        old = self.publish("a")
        old_tip = self.tip
        texts = (Q, FIRST, "ancestor(a,d)", "bad", Q, ABSENT)
        before = self.native_singles(texts)
        current = _SnapshotView.current
        updates = []

        def pin_then_commit(view):
            self.assertIsNot(view.db, self.writer.db)
            self.assertIsNot(view.db, self.reader.db)
            pinned = current(view)
            self.assertTrue(view.db.in_transaction)
            self.assertEqual(pinned, (old, 1))
            self.tip = self.writer.append(
                self.tip, (raw(("c", "d")), admit(("c", "d"), 5)))
            self.writer.policy("ACL", 3, "admin")
            updates.append(self.publish("b"))
            return pinned

        with patch.object(_SnapshotView, "current", autospec=True,
                          side_effect=pin_then_commit) as pin:
            result = self.follow(texts, tip=old_tip)
        pin.assert_called_once()
        self.assertEqual(len(updates), 1)
        self.assertEqual(result, before)
        for answer in result:
            if answer.view is not None:
                self.assertEqual((answer.view.tip, answer.view.epoch, answer.view.snapshot,
                                  answer.view.policy_seq), (old_tip, 1, old, 0))
        later = self.assertMatches(texts)
        self.assertUnknown(later[0], "support withdrawn or not visible")
        self.assertEqual(later[1].view.epoch, 2)
        self.assertEqual(later[1].view.policy_seq, 1)
        old_again = self.follow(texts, tip=old_tip)
        for index, answer in enumerate(old_again):
            self.assertUnknown(answer, "invalid query" if index == 3 else
                               "current raw cut not established")
        admin = self.assertMatches(texts, principal="admin")
        self.assertEqual(admin[2].outcome.detail, "1,3,5")
        self.assertEqual(admin[2].view.snapshot, updates[0])

    def test_prepared_lookup_retains_native_first_match_and_support_order(self):
        # Direct synthetic rows exercise the native lookup semantics, not a
        # claim that native closure emits duplicate facts or unsorted support.
        query = ledger.parse(Q, "ancestor")
        facts = [[list(query), [3, 1]], [list(query), [5]]]
        answer = batch._answer_prepared(facts, set(), query, self.tip, 1,
                                        "snapshot", 0, "public", 4)
        self.assertEqual(answer.outcome, Outcome("VERIFIED", "3,1", "snapshot"))
        # A later alternative in the body cannot bypass the native first hit.
        blocked = batch._answer_prepared(facts, {3}, query, self.tip, 1,
                                         "snapshot", 0, "public", 4)
        self.assertUnknown(blocked, "support withdrawn or not visible")
        absent = batch._answer_prepared(facts, {3}, ledger.parse(ABSENT, "ancestor"),
                                        self.tip, 1, "snapshot", 0, "public", 4)
        self.assertEqual(absent.outcome,
                         Outcome("NOT_IN_SNAPSHOT", "absent at watermark 4", "snapshot"))

    def counted(self, function):
        """Count actual read calls and parse classes, not elapsed time/RSS."""
        counts = Counter()
        original_open = single._open_reader
        original_load = _LedgerView._load
        original_manifest = _SnapshotView._committed_manifest
        original_body = _SnapshotView._body
        original_json = json.loads
        original_parse = ledger.parse
        statements = {
            "SELECT current, epoch FROM pointer": "pointer",
            "SELECT seq, version FROM verifier ORDER BY seq": "verifier",
            "SELECT n, digest FROM events ORDER BY n DESC LIMIT 1": "tail",
            "SELECT COALESCE(MAX(seq), 0) FROM policy": "policy_seq",
            "SELECT * FROM events ORDER BY n": "raw_select",
            "SELECT kind, raw, value FROM policy ORDER BY seq": "policy_rows",
        }

        def trace(statement):
            # Ignore parameterized native prefix/manifest reads in this count
            # (the relevant actual method count is captured separately).
            if statement in statements:
                counts[statements[statement]] += 1

        @contextmanager
        def counted_open(path):
            counts["reader"] += 1
            with original_open(path) as view:
                view.db.set_trace_callback(trace)
                yield view

        def counted_json(value, *args, **kwargs):
            # Native body is bytes; manifest and raw payloads are decoded str.
            counts["json_body" if type(value) is bytes else "json_text"] += 1
            return original_json(value, *args, **kwargs)

        def counted_query_parse(text, predicate):
            counts["query_parse"] += 1
            return original_parse(text, predicate)

        def counted_raw_parse(text, predicate):
            counts["raw_parse"] += 1
            return original_parse(text, predicate)

        with (patch.object(single, "_open_reader", side_effect=counted_open),
              patch.object(batch, "_open_reader", side_effect=counted_open),
              patch.object(_LedgerView, "_load", autospec=True, side_effect=original_load) as load,
              patch.object(_SnapshotView, "_committed_manifest", autospec=True,
                           side_effect=original_manifest) as manifest,
              patch.object(_SnapshotView, "_body", autospec=True, side_effect=original_body) as body,
              patch.object(batch, "_answer_prepared",
                           wraps=batch._answer_prepared) as lookup,
              patch.object(json, "loads", side_effect=counted_json),
              patch.object(single, "parse", side_effect=counted_query_parse),
              patch.object(batch, "parse", side_effect=counted_query_parse),
              patch.object(ledger, "parse", side_effect=counted_raw_parse)):
            results = function()
        counts.update({"load": load.call_count, "manifest": manifest.call_count,
                       "body": body.call_count, "batch_lookup": lookup.call_count})
        return results, counts

    def test_static_shared_work_counts_same_input_no_wall_claim(self):
        self.publish("a")
        for k in (1, 8, 32, 64):
            for texts in ((Q,) * k, WHOLE[:k],
                          tuple(QUERIES[i % len(QUERIES)] for i in range(k))):
                with self.subTest(k=k, texts=texts):
                    expected, singles = self.counted(lambda: self.native_singles(texts))
                    actual, shared = self.counted(lambda: self.follow(texts))
                    self.assertEqual(actual, expected)
                    n = sum(result.view is not None for result in expected)
                    self.assertGreater(n, 0)
                    self.assertEqual(singles["query_parse"], k)
                    self.assertEqual(shared["query_parse"], k)
                    self.assertEqual(singles["batch_lookup"], 0)
                    self.assertEqual(shared["batch_lookup"], n)
                    for key in ("reader", "pointer", "verifier", "tail", "policy_seq",
                                "raw_select", "policy_rows", "load", "body", "json_body"):
                        self.assertEqual(singles[key], n, key)
                        self.assertEqual(shared[key], 1, key)
                    # Native single reads the manifest twice; batch uses once.
                    self.assertEqual(singles["manifest"], 2 * n)
                    self.assertEqual(shared["manifest"], 1)
                    # Four actual raw event payloads, plus manifest parse(s).
                    self.assertEqual(singles["json_text"], 6 * n)
                    self.assertEqual(shared["json_text"], 5)
                    self.assertEqual(singles["raw_parse"], 4 * n)
                    self.assertEqual(shared["raw_parse"], 4)
        # No extra index or query-result cache: each request still scans
        # native ordered facts. Counts do not measure that scan's wall cost.
        result, counts = self.counted(lambda: self.follow(()))
        self.assertEqual(result, ())
        self.assertTrue(all(value == 0 for value in counts.values()))
