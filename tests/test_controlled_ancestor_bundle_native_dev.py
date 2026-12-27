"""Finite E/native integration tests for disposable synthetic SQLite stores.

Not a product adapter, real authorization or delivery-time freshness claim.
All I/O in these tests is limited to their own temporary fixture DB/body
directories; no model, network, shared store or cached accepted packet.
"""
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from hashlib import sha256
from itertools import product
import json
import re
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import Outcome, SnapshotStore, raw, admit, retract
from reproduction import controlled_ancestor_bundle_dev as e
from reproduction import controlled_ancestor_query_gate_dev as a
from reproduction import controlled_answer_flow_dev as c
from reproduction import follow_answer_packet_dev as b
from reproduction import snapshot_follow_batch_dev as batch
from reproduction import snapshot_follow_view_dev as single

Q1 = ("ancestor(a,c)",)
Q2 = ("ancestor(a,b)", "ancestor(a,c)")
Q8 = ("ancestor(a,b)", "ancestor(a,c)", "ancestor(c,a)", "ancestor(b,c)",
      "ancestor(a,a)", "ancestor(d,e)", "ancestor(h,h)", "ancestor(h,a)")
Q64 = tuple("ancestor(%s,%s)" % pair for pair in product("abcdefgh", repeat=2))
STABLE = (
    (Q1, (0,), "c96afdcfcb7ddae2fbb0ab61a34e426ddafffe23b17539f3ddb00f519c5b16e1"),
    (Q2, (0,), "325267bae8b8baf8d7129ff0a0e49e198ac8b65c389177b97d00dde3dcdf5937"),
    (Q8, (0, 2, 7), "954505d9486b10792a1bffd18fb7c98b437a0c9e2f5b442bbe3928db671a15aa"),
    (Q64, (1, 2, 63), "1e7cecefa9a819d1413cc43efdbe13fa4c03a4625b3ed7efccb43b94c48710f6"),
)
MUTATIONS = ("acl", "delete", "acl_aba", "withdraw", "lag", "tip", "epoch",
             "support", "raw_aba", "verifier")
A_SUPPORT = {"ancestor(a,b)": (1,), "ancestor(b,c)": (3,), "ancestor(a,c)": (1, 3)}
B_SUPPORT = {"ancestor(a,c)": (1,)}
GROUP_DOMAIN = "controlled-ancestor-atomic-bundle@1"
PARSER = "controlled-ancestor-question@1"
VERIFIED_TEXT = "Supported in the rechecked read view."
ABSENT_TEXT = "Not in the rechecked snapshot; not a claim of falsity."


def require(condition, message):
    # Assertions in delegated functions can be caught by E/B2. Recorder
    # catches unexpected errors, records them, and rethrows. Tests check
    # the ledger of audit errors OUTSIDE those wrappers, even on UNKNOWN.
    if not condition:
        raise AssertionError(message)


def candidate_serial(ids, count):
    """Exactly the fixed B2 c<positive serial>.<ordinal> envelope, no content."""
    require(type(ids) is tuple and len(ids) == count and 1 <= count <= 64,
            "opaque ID count")
    require(all(type(x) is str for x in ids), "opaque ID type")
    first = re.fullmatch(r"c([1-9][0-9]*)\.[0-9]+", ids[0], flags=re.ASCII)
    require(first is not None, "opaque ID syntax")
    serial = first.group(1)
    require(ids == tuple("c%s.%d" % (serial, i) for i in range(count)),
            "opaque ID group/ordinal")
    return serial


def require_native_open(database, args, kwargs, path, sqlite_api):
    require(type(database) is str and database == path.as_uri()+"?mode=ro"
            and type(args) is tuple and not args, "wrong native URI/arguments")
    keys = {"uri", "isolation_level"}
    modern = hasattr(sqlite_api, "LEGACY_TRANSACTION_CONTROL")
    if modern:
        keys.add("autocommit")
    require(type(kwargs) is dict and set(kwargs) == keys
            and kwargs["uri"] is True and kwargs["isolation_level"] is None,
            "wrong owned-reader options")
    if modern:
        expected = sqlite_api.LEGACY_TRANSACTION_CONTROL
        require(type(kwargs["autocommit"]) is type(expected)
                and kwargs["autocommit"] == expected, "wrong native autocommit")


def literal_rows(texts, state, principal, literal, watermark, *, blocked=(), reason=None):
    """Independent writer-state/finite-fact oracle, never using native replies."""
    tip, epoch, snapshot, seq = state
    result = []
    for text in texts:
        support = literal.get(text, ())
        if reason is not None or set(support).intersection(blocked):
            result.append(single.FollowAnswer(
                Outcome("UNKNOWN", reason if reason is not None
                        else "support withdrawn or not visible", ""), None))
        else:
            status = "VERIFIED" if support else "NOT_IN_SNAPSHOT"
            detail = ",".join(map(str,support)) if support else "absent at watermark %d"%watermark
            result.append(single.FollowAnswer(Outcome(status,detail,snapshot),
                single.ReadView(tip,epoch,snapshot,seq,query_tuple(text),principal)))
    return tuple(result)


def mutation_expected_rows(name, state):
    """Literal post-mutation complete native rows; raw support/cut fixed in test."""
    if name == "lag":
        return literal_rows(Q2,state,"public",A_SUPPORT,5,
                            reason="current raw cut not established")
    if name == "verifier":
        return literal_rows(Q2,state,"public",A_SUPPORT,4,
                            reason="unsupported verifier state")
    if name in ("acl","delete"):
        return literal_rows(Q2,state,"public",A_SUPPORT,4,blocked=(3,))
    if name == "withdraw":
        return literal_rows(Q2,state,"public",{"ancestor(a,b)":(1,)},5)
    if name == "support":
        return literal_rows(Q2,state,"public",{"ancestor(a,b)":(1,),
                                             "ancestor(a,c)":(1,6),
                                             "ancestor(b,c)":(6,)},7)
    require(name in ("acl_aba","tip","epoch","raw_aba"), "unknown mutation oracle")
    cut = {"acl_aba":4,"tip":5,"epoch":4,"raw_aba":6}[name]
    return literal_rows(Q2,state,"public",A_SUPPORT,cut)


def claim_rows(texts):
    result = []
    for i, text in enumerate(texts):
        left, right = text[9], text[11]
        require(text == "ancestor(%s,%s)" % (left, right), "fixture query")
        language = ("ir", "english", "japanese")[i % 3]
        question = (text if language == "ir" else
                    "Is %s an ancestor of %s?" % (left, right) if language == "english"
                    else "%sは%sの祖先ですか？" % (left, right))
        result.append((question, language, json.dumps({"query": text})))
    return tuple(result)


def query_tuple(text):
    return ("ancestor", text[9], text[11])


def group_digest(claims, texts):
    # Independent literal domain/version/frame, not E's private helper.
    frame = [GROUP_DOMAIN, [[i, sha256(claim[0].encode("utf-8")).hexdigest(),
                             claim[1], PARSER, text]
                            for i, (claim, text) in enumerate(zip(claims, texts, strict=True))]]
    return sha256(json.dumps(frame, ensure_ascii=True,
                            separators=(",", ":")).encode("ascii")).hexdigest()


class Fixture:
    def __init__(self, case, store="store-A", scope="scope-A", principal="public"):
        self.store, self.scope, self.principal = store, scope, principal
        folder = TemporaryDirectory()
        case.addCleanup(folder.cleanup)
        self.path = (Path(folder.name) / "synthetic # E-native.sqlite").absolute()
        self.writer = SnapshotStore(self.path)
        self.closed = False
        case.addCleanup(self.close)
        # Each TestCase has a per-test history across every distinct fixture
        # and session, without assuming the process's first B2 serial.
        if not hasattr(case, "_native_e2_serials"):
            case._native_e2_serials = set()
        self.candidate_serials = case._native_e2_serials
        self.tip, self.n, self.snapshot, self.epoch, self.seq = GENESIS, 0, "", 0, 0
        self.job = 0
        if store == "store-A":
            self.append((raw(("a", "b")), admit(("a", "b"), 1),
                         raw(("b", "c")), admit(("b", "c"), 3)))
            self.literal = A_SUPPORT
        else:
            require(store == "store-B", "unknown synthetic store")
            self.append((raw(("a", "c"), source="B-sensor"), admit(("a", "c"), 1)))
            self.literal = B_SUPPORT
        self.publish()
        self.verify()

    def close(self):
        if not self.closed:
            self.writer.close()
            self.closed = True

    def state(self):
        return (self.tip, self.epoch, self.snapshot, self.seq)

    def pin(self):
        self.verify()
        return a.ExpectedView(*self.state(), self.principal)

    def host(self):
        return e.HostBinding(self.store, self.scope, self.principal, self.pin())

    def verify(self):
        require(self.writer.current() == (self.snapshot, self.epoch), "writer publication")
        require(self.writer._policy_seq() == self.seq, "writer policy")
        tail = self.writer.db.execute(
            "SELECT n,digest FROM events ORDER BY n DESC LIMIT 1").fetchone()
        require(tail == ((self.n, self.tip) if self.n else None), "writer tail")

    def append(self, records):
        old = self.tip
        self.tip = self.writer.append(old, records)
        self.n += len(records)
        require(type(self.tip) is str and len(self.tip) == 64 and self.tip != old,
                "writer append did not produce new tip")
        self.verify()
        _, history, digest = self.writer.ledger.read(self.tip)
        require(digest == self.tip and history[-len(records):] == tuple(records),
                "appended records not independently re-read")

    def publish(self):
        self.job += 1
        job = "native-E-%d" % self.job
        staged = self.writer.stage(job, self.tip)
        require(staged.status == "STAGED", "writer stage")
        committed = self.writer.publish(job, self.tip)
        require(committed.status == "COMMITTED" and committed.snapshot == staged.snapshot,
                "writer publish")
        require(committed.snapshot != self.snapshot, "writer publication identity")
        self.snapshot = committed.snapshot
        self.epoch += 1
        self.verify()

    def policy(self, kind, rid, value=""):
        self.writer.policy(kind, rid, value)
        self.seq += 1
        self.verify()
        row = self.writer.db.execute(
            "SELECT seq,kind,raw,value FROM policy ORDER BY seq DESC LIMIT 1").fetchone()
        require(row == (self.seq, kind, rid, value), "policy event did not commit")

    def mutate(self, name):
        require(self.store == "store-A", "mutation fixture")
        before, old_n = self.state(), self.n
        if name == "acl":
            self.policy("ACL", 3, "admin")
        elif name == "delete":
            self.policy("DELETE", 3)
        elif name == "acl_aba":
            self.policy("ACL", 3, "admin")
            self.policy("ACL", 3, "admin,public")
        elif name == "withdraw":
            self.append((retract(("b", "c"), 3),))
            self.publish()
        elif name == "lag":
            self.append((raw(("e", "f")),))
        elif name == "tip":
            self.append((raw(("e", "f")),))
            self.publish()
        elif name == "epoch":
            rolled = self.writer.rollback(self.snapshot, self.snapshot)
            require(rolled.status == "COMMITTED" and rolled.snapshot == self.snapshot,
                    "same-snapshot rollback")
            self.epoch += 1
        elif name == "support":
            self.append((retract(("b", "c"), 3), raw(("b", "c"), source="sensor2"),
                         admit(("b", "c"), 6)))
            self.publish()
        elif name == "raw_aba":
            self.append((retract(("b", "c"), 3), admit(("b", "c"), 3)))
            self.publish()
        elif name == "verifier":
            self.writer.set_verifier("replay-v1")
            require(self.writer.db.execute("SELECT seq,version FROM verifier ORDER BY seq")
                    .fetchall() == [(1, "replay-v1"), (2, "replay-v1")],
                    "verifier reselection")
        else:
            raise AssertionError("unknown planned mutation")
        self.verify()
        after = self.state()
        if name in ("acl", "delete", "acl_aba"):
            require(after[:3] == before[:3] and after[3] == before[3] +
                    (2 if name == "acl_aba" else 1) and self.n == old_n, "policy delta")
        elif name == "epoch":
            require(after == (before[0], before[1]+1, before[2], before[3])
                    and self.n == old_n, "epoch delta")
        elif name == "lag":
            require(after[0] != before[0] and after[1:] == before[1:]
                    and self.n == old_n+1, "lag delta")
        elif name == "verifier":
            require(after == before and self.n == old_n, "verifier delta")
        else:
            increments = {"withdraw":1, "tip":1, "support":3, "raw_aba":2}
            require(after[0] != before[0] and after[2] != before[2]
                    and after[1] == before[1]+1 and after[3] == before[3]
                    and self.n == old_n+increments[name], "published raw delta")
        return (name, before, after)


class RouteRefused(ValueError):
    pass


class TipFault(RuntimeError):
    pass


class Recorder:
    """Delegate real native operations, retaining an outer audit even on UNKNOWN."""
    def __init__(self, fixture, selected=(0,), *, mode="atomic", mutate_after=None,
                 internal=False, choice="valid", connect_fault=None, tip_fault=None):
        self.f = fixture
        self.route = fixture.store, fixture.scope, fixture.principal
        self.positions, self.mode, self.mutate_after = selected, mode, mutate_after
        self.internal, self.choice = internal, choice
        self.connect_fault, self.tip_fault = connect_fault, tip_fault
        self.errors, self.route_rejects, self.injected = [], [], []
        self.reader_attempts, self.tip_attempts, self.select_calls = [], [], []
        self.select_serials = []
        self.dispatches, self.returned = [], []
        self.open_attempts, self.connect_attempts, self.connects = [], [], []
        self.views, self.batch_lookups, self.single_lookups = [], [], []
        self.mutations, self.pointer_hits = [], []
        self.phase, self.row_ordinal = 0, None
        self.old_state = fixture.state()
        self._connect = sqlite3.connect
        self._open = single._open_reader
        self._current = single._SnapshotView.current
        self._batch_lookup = batch._answer_prepared
        self._single_lookup = single._SnapshotView._answer_in_view
        self._injected_connect = None

    def _error(self, where, exc):
        self.errors.append((where, type(exc).__name__, str(exc)))

    def _route(self, store, scope, principal):
        key = (store, scope, principal)
        if any(type(x) is not str for x in key) or key != self.route:
            self.route_rejects.append(self.phase)
            raise RouteRefused("wrong fixture route")

    def _connect_spy(self, database, *args, **kwargs):
        self.connect_attempts.append(self.phase)
        try:
            require_native_open(database,args,kwargs,self.f.path,sqlite3)
            if self.connect_fault == self.phase:
                self._injected_connect = sqlite3.OperationalError("planned connect failure")
                self.injected.append(("connect", self.phase))
                raise self._injected_connect
            conn = self._connect(database, *args, **kwargs)
            require(conn is not self.f.writer.db and
                    all(conn is not other for _, other in self.connects), "owned connect reused")
            self.connects.append((self.phase, conn))
            return conn
        except Exception as exc:
            if exc is not self._injected_connect:
                self._error("connect", exc)
            raise

    @contextmanager
    def _traced_open(self, path):
        self.open_attempts.append(self.phase)
        item = None
        try:
            require(path == self.f.path, "wrong trusted path")
            with self._open(path) as view:
                require(type(view) is single._SnapshotView, "unexpected native view")
                require(self.connects and view.db is self.connects[-1][1], "not delegated connection")
                item = {"phase":self.phase, "row":self.row_ordinal, "db":view.db,
                        "sql":[], "rollback":False, "closed":False}
                self.views.append(item)
                view.db.set_trace_callback(item["sql"].append)
                try:
                    yield view
                finally:
                    item["rollback"] = not view.db.in_transaction
        except Exception as exc:
            if exc is not self._injected_connect:
                self._error("owned view", exc)
            raise
        finally:
            if item is not None:
                try:
                    item["db"].in_transaction
                except sqlite3.ProgrammingError:
                    item["closed"] = True
                else:
                    self.errors.append(("close", "AssertionError", "connection remained open"))

    def _pointer(self, view):
        try:
            pinned = self._current(view)
            require(view.db is not self.f.writer.db and view.db.in_transaction,
                    "pointer not in owned transaction")
            self.pointer_hits.append((self.phase, self.row_ordinal, pinned))
            if (self.internal and self.phase == 3 and
                    self.row_ordinal in (None, 0) and not self.mutations):
                require(pinned == (self.old_state[2], self.old_state[1]), "old pointer not pinned")
                self.mutations.append(self.f.mutate("acl"))
            return pinned
        except Exception as exc:
            self._error("pointer", exc)
            raise

    def _prepared(self, facts, blocked, query, tip, epoch, snapshot, policy_seq, principal, watermark):
        try:
            result = self._batch_lookup(facts, blocked, query, tip, epoch, snapshot,
                                        policy_seq, principal, watermark)
            self.batch_lookups.append((self.phase, query, result))
            return result
        except Exception as exc:
            self._error("prepared lookup", exc)
            raise

    def _single_eval(self, view, snapshot, query, tip, principal):
        try:
            result = self._single_lookup(view, snapshot, query, tip, principal)
            self.single_lookups.append((self.phase, query, result))
            return result
        except Exception as exc:
            self._error("single lookup", exc)
            raise

    @contextmanager
    def spy(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(sqlite3, "connect", side_effect=self._connect_spy))
            stack.enter_context(patch.object(batch, "_open_reader", new=self._traced_open))
            stack.enter_context(patch.object(single, "_open_reader", new=self._traced_open))
            stack.enter_context(patch.object(single._SnapshotView, "current", autospec=True,
                                             side_effect=self._pointer))
            stack.enter_context(patch.object(batch, "_answer_prepared", side_effect=self._prepared))
            stack.enter_context(patch.object(single._SnapshotView, "_answer_in_view", autospec=True,
                                             side_effect=self._single_eval))
            yield

    def _read(self, store, scope, texts, tip, principal, kind):
        self.reader_attempts.append(kind)
        self.phase += 1
        try:
            self._route(store, scope, principal)
            require(type(texts) is tuple and all(type(x) is str for x in texts), "reader envelope")
            self.dispatches.append((self.phase, kind, texts, tip, principal))
            if kind == "single":
                require(len(texts) == 1, "bad single adapter")
                rows = (single.answer_current(self.f.path, texts[0], tip=tip, principal=principal),)
            elif self.mode == "sequential":
                # Deliberately non-atomic diagnostic, not a valid E callback.
                results = []
                for i, text in enumerate(texts):
                    self.row_ordinal = i
                    results.append(single.answer_current(self.f.path, text, tip=tip,
                                                         principal=principal))
                self.row_ordinal = None
                rows = tuple(results)
            else:
                rows = batch.answer_current_many(self.f.path, texts, tip=tip, principal=principal)
            require(type(rows) is tuple and len(rows) == len(texts), "native return envelope")
            self.returned.append((self.phase, rows))
            if self.mutate_after is not None and self.mutate_after[0] == self.phase:
                require(not self.mutations, "repeated planned mutation")
                self.mutations.append(self.f.mutate(self.mutate_after[1]))
            return rows
        except RouteRefused:
            raise
        except Exception as exc:
            self._error("read or writer mutation", exc)
            raise

    def read_many(self, store, scope, texts, *, tip, principal):
        return self._read(store, scope, texts, tip, principal, "many")

    def read_query(self, store, scope, text, *, tip, principal):
        return self._read(store, scope, (text,), tip, principal, "single")[0]

    def authority(self, store, scope, *, principal):
        self.tip_attempts.append((store, scope, principal))
        try:
            self._route(store, scope, principal)
            if self.tip_fault and len(self.tip_attempts) == self.tip_fault[0]:
                kind = self.tip_fault[1]
                self.injected.append(("tip-"+kind, len(self.tip_attempts)))
                if kind == "raise":
                    raise TipFault("planned authority failure")
                if kind == "invalid":
                    return "invalid"
                if kind == "wrong":
                    require(self.f.tip != "f"*64, "test digest coincided")
                    return "f"*64
                raise AssertionError("unknown planned tip fault")
            return self.f.tip
        except (RouteRefused, TipFault):
            raise
        except Exception as exc:
            self._error("authority", exc)
            raise

    def selector(self, ids):
        self.select_calls.append(ids)
        try:
            require(bool(self.dispatches), "selector without native request")
            serial = candidate_serial(ids,len(self.dispatches[-1][2]))
            require(serial not in self.f.candidate_serials, "reused B2 session serial")
            self.f.candidate_serials.add(serial)
            self.select_serials.append(serial)
            if self.choice == "invented":
                return ("invented",)
            if self.choice == "duplicate":
                return (ids[0], ids[0])
            if self.choice == "reverse":
                return (ids[1], ids[0])
            if self.choice == "header":
                return ({"principal":"admin", "store":"store-B"},)
            require(self.choice == "valid", "unknown planned selector")
            return tuple(ids[i] for i in self.positions)
        except Exception as exc:
            self._error("selector", exc)
            raise

    def counts(self):
        return (len(self.connects), sum(len(x[2]) for x in self.dispatches),
                sum(len(x[1]) for x in self.returned), len(self.batch_lookups),
                len(self.tip_attempts), len(self.select_calls))

    def assert_audit(self, case):
        # Critical: never treat an E/B2-caught AssertionError as an expected
        # negative. Verify instrumentation, I/O delegates and closure outside.
        case.assertEqual(self.errors, [])
        case.assertEqual(len(self.select_serials),len(self.select_calls))
        case.assertEqual(len(set(self.select_serials)),len(self.select_serials))
        case.assertEqual(len(self.open_attempts), len(self.connect_attempts))
        case.assertEqual(len(self.views), len(self.connects))
        case.assertEqual(len(self.connect_attempts),
                         len(self.connects) + sum(x[0]=="connect" for x in self.injected))
        case.assertEqual(len(self.pointer_hits),len(self.views))
        case.assertEqual([(p,row) for p,row,_ in self.pointer_hits],
                         [(v["phase"],v["row"]) for v in self.views])
        case.assertEqual(len(self.reader_attempts),len(self.dispatches)+len(self.route_rejects))
        case.assertEqual(len(self.dispatches),len(self.returned))
        for dispatch, returned in zip(self.dispatches,self.returned,strict=True):
            phase,kind,texts,_,_ = dispatch
            case.assertEqual(phase,returned[0])
            case.assertEqual(len(texts),len(returned[1]))
            native_batch_queries = [q for p,q,_ in self.batch_lookups if p == phase]
            native_single_queries = [q for p,q,_ in self.single_lookups if p == phase]
            expected_queries = [query_tuple(t) for t in texts]
            if kind == "many" and self.mode == "atomic":
                case.assertEqual(native_single_queries,[])
                # Common native preflight may abstain before any lookup.
                case.assertIn(native_batch_queries,([],expected_queries))
            else:
                case.assertEqual(native_batch_queries,[])
                # Single calls can hit common gate independently. The
                # sequential control's exact six successful lookups are
                # asserted separately, not manufactured by this recorder.
                case.assertTrue(all(q in expected_queries for q in native_single_queries))
                case.assertEqual(native_single_queries,
                    [q for q in expected_queries if q in native_single_queries])
        for i, item in enumerate(self.views):
            phase, conn = self.connects[i]
            case.assertEqual(item["phase"],phase)
            case.assertIs(item["db"],conn)
            case.assertTrue(item["rollback"])
            case.assertTrue(item["closed"])
            sql = [" ".join(x.split()).upper() for x in item["sql"]]
            case.assertEqual(sql[0],"BEGIN")
            case.assertEqual(sql[-1],"ROLLBACK")
            case.assertEqual(sql.count("BEGIN"),1)
            case.assertEqual(sql.count("ROLLBACK"),1)
            reads = [x for x in sql if x.startswith("SELECT ")]
            case.assertEqual(reads[0],"SELECT CURRENT, EPOCH FROM POINTER")
            case.assertTrue(all(x in ("BEGIN","ROLLBACK") or
                                x.startswith(("SELECT ","PRAGMA ")) for x in sql))


class ControlledAncestorBundleNativeTests(TestCase):
    def unknown(self, packet):
        self.assertIs(type(packet), b.Abstention)
        self.assertEqual(vars(packet), {"status":"UNKNOWN"})

    def run_bundle(self, f, texts=Q2, selected=(0,), *, host=None, claims=None, **kw):
        rec = Recorder(f, selected, **kw)
        host = f.host() if host is None else host
        claims = claim_rows(texts) if claims is None else claims
        with rec.spy():
            packet=e.answer_bundle(claims, host=host, read_many=rec.read_many,
                                   trusted_tip=rec.authority, select_ids=rec.selector)
        rec.assert_audit(self)
        return packet,rec

    def assert_native_rows(self, actual, expected):
        # Do not allow only status/selected fields or whole E UNKNOWN to
        # stand in for an actual native comparison. Check type and ALL fields.
        self.assertIs(type(actual),tuple)
        self.assertEqual(len(actual),len(expected))
        for got,want in zip(actual,expected,strict=True):
            self.assertIs(type(got),single.FollowAnswer)
            self.assertIs(type(got.outcome),Outcome)
            for value in (got.outcome.status,got.outcome.detail,got.outcome.snapshot):
                self.assertIs(type(value),str)
            if want.view is None:
                self.assertIsNone(got.view)
            else:
                self.assertIs(type(got.view),single.ReadView)
                for value in (got.view.tip,got.view.snapshot,got.view.principal):
                    self.assertIs(type(value),str)
                self.assertIs(type(got.view.epoch),int)
                self.assertIs(type(got.view.policy_seq),int)
                self.assertIs(type(got.view.query),tuple)
                for value in got.view.query:
                    self.assertIs(type(value),str)
            self.assertEqual(got,want)

    def assert_native_stable(self, f, rec, texts, expected_state, literal, n):
        expected=literal_rows(texts,expected_state,f.principal,literal,f.n)
        self.assertEqual(len(rec.returned),n)
        for _,rows in rec.returned:
            self.assert_native_rows(rows,expected)

    def assert_selected(self, packet, f, texts, selected, stamp, literal):
        self.assertIs(type(packet),e.BundlePacket)
        self.assertEqual(packet.status,"AS_OF")
        self.assertEqual((packet.tip,packet.epoch,packet.snapshot,packet.policy_seq),stamp)
        claims=claim_rows(texts)
        self.assertEqual(packet.group_sha256,group_digest(claims,texts))
        self.assertEqual(len(packet.rows),len(selected))
        for i, row in zip(selected,packet.rows,strict=True):
            self.assertIs(type(row),e.BoundRow)
            q=row.binding
            support=literal.get(texts[i],())
            self.assertEqual((q.ordinal,q.raw_sha256,q.language,q.parser_version,q.query,q.query_text),
                (i,sha256(claims[i][0].encode("utf-8")).hexdigest(),claims[i][1],PARSER,
                 query_tuple(texts[i]),texts[i]))
            self.assertEqual((row.result,row.template,row.support_ids),
                ("VERIFIED" if support else "NOT_IN_SNAPSHOT",
                 VERIFIED_TEXT if support else ABSENT_TEXT,support))

    def test_stable_K1_K2_K8_K64_real_owned_views(self):
        total=[0]*6
        for texts, selected, digest in STABLE:
            with self.subTest(K=len(texts)):
                f=Fixture(self)
                initial=f.state()
                packet,rec=self.run_bundle(f,texts,selected)
                k=len(texts)
                self.assertEqual(rec.counts(),(3,3*k,3*k,3*k,2,1))
                self.assertEqual(rec.reader_attempts,["many"]*3)
                self.assertEqual(rec.dispatches,[(j,"many",texts,initial[0],"public")
                                                 for j in (1,2,3)])
                self.assertEqual([q for _,q,_ in rec.batch_lookups],
                                 [query_tuple(t) for t in texts]*3)
                self.assertEqual(rec.single_lookups,[])
                self.assertEqual(rec.mutations,[])
                self.assertEqual(rec.route_rejects,[])
                self.assertEqual(rec.injected,[])
                self.assert_native_stable(f,rec,texts,initial,A_SUPPORT,3)
                self.assert_selected(packet,f,texts,selected,initial,A_SUPPORT)
                self.assertEqual(packet.group_sha256,digest)
                f.verify()
                self.assertEqual(f.state(),initial)
                total=[x+y for x,y in zip(total,rec.counts(),strict=True)]
        self.assertEqual(total,[12,225,225,225,8,4])

    def test_K1_A2_B2_C_E_semantic_content_not_equal_packet_bytes(self):
        raw_question,language,proposal=claim_rows(Q1)[0]
        raw_sha=sha256(raw_question.encode("utf-8")).hexdigest()
        expected=a.QuestionBinding(raw_sha,language,PARSER,query_tuple(Q1[0]),Q1[0])
        # Four independent initialized and closed stores. Only deterministic
        # writer-known states and semantic output content are compared.
        fa=Fixture(self)
        start_serials=set(fa.candidate_serials)
        stamp=fa.state()
        pin=fa.pin()
        expected_native=literal_rows(Q1,stamp,"public",A_SUPPORT,4)
        r=Recorder(fa)
        with r.spy():
            aa=a.answer_controlled(raw_question,language=language,proposal_json=proposal,
                 expected_view=pin,read_query=lambda text,**kw:r.read_query(fa.store,fa.scope,text,**kw))
        r.assert_audit(self)
        self.assertEqual((aa.status,aa.binding,aa.reason),("VERIFIED",expected,""))
        self.assert_native_rows((aa.answer,),expected_native)
        self.assertEqual(r.counts(),(1,1,1,0,0,0))
        self.assertEqual(len(r.single_lookups),1)
        self.assert_native_stable(fa,r,Q1,stamp,A_SUPPORT,1)
        fa.verify()
        self.assertEqual(fa.state(),stamp)
        fa.close()

        fb=Fixture(self)
        self.assertEqual(fb.state(),stamp)
        r=Recorder(fb)
        with r.spy():
            session=b.FollowAnswerPacket(lambda:r.authority(fb.store,fb.scope,principal=fb.principal),
                    lambda texts,**kw:r.read_many(fb.store,fb.scope,texts,**kw))
            offer=session.begin(raw_sha,Q1,subject=fb.principal,scope=fb.scope)
            self.assertIs(type(offer),b.Offer)
            bb=session.accept(offer.token,r.selector(offer.candidate_ids),raw_sha,Q1,
                              subject=fb.principal,scope=fb.scope)
        r.assert_audit(self)
        self.assertEqual(r.counts(),(2,2,2,2,2,1))
        self.assert_native_stable(fb,r,Q1,stamp,A_SUPPORT,2)
        fb.verify()
        self.assertEqual(fb.state(),stamp)
        fb.close()

        fc=Fixture(self)
        self.assertEqual(fc.state(),stamp)
        r=Recorder(fc)
        host=c.HostBinding(fc.store,fc.scope,fc.principal,fc.pin())
        with r.spy():
            cc=c.answer_flow(raw_question,language=language,proposal_json=proposal,
                             host=host,read_query=r.read_query,read_many=r.read_many,
                             trusted_tip=r.authority,select_ids=r.selector)
        r.assert_audit(self)
        self.assertEqual(r.counts(),(3,3,3,2,2,1))
        self.assertEqual(len(r.single_lookups),1)
        self.assert_native_stable(fc,r,Q1,stamp,A_SUPPORT,3)
        fc.verify()
        self.assertEqual(fc.state(),stamp)
        fc.close()
        for p in (bb,cc):
            self.assertIs(type(p),b.AsOfPacket)
            self.assertEqual((p.question_sha,p.tip,p.epoch,p.snapshot,p.policy_seq),
                             (raw_sha,*stamp))
            self.assertEqual(p.rows,(b.SelectedRow(query_tuple(Q1[0]),"VERIFIED",
                                                  VERIFIED_TEXT,(1,3)),))
        fe=Fixture(self)
        self.assertEqual(fe.state(),stamp)
        ee,r=self.run_bundle(fe,Q1)
        self.assertEqual(r.counts(),(3,3,3,3,2,1))
        self.assert_native_stable(fe,r,Q1,stamp,A_SUPPORT,3)
        self.assert_selected(ee,fe,Q1,(0,),stamp,A_SUPPORT)
        self.assertNotEqual(ee.group_sha256,raw_sha)
        # Re-offer on the SAME fixture through a new B2 session. Do not assume
        # what process-global serial was first; require no session reuse.
        repeated,rerun=self.run_bundle(fe,Q1)
        self.assertEqual(rerun.counts(),(3,3,3,3,2,1))
        self.assert_native_stable(fe,rerun,Q1,stamp,A_SUPPORT,3)
        self.assert_selected(repeated,fe,Q1,(0,),stamp,A_SUPPORT)
        self.assertNotEqual(r.select_serials,rerun.select_serials)
        fe.verify()
        self.assertEqual(fe.state(),stamp)
        fe.close()
        fixtures=(fa,fb,fc,fe)
        self.assertEqual(len({x.path for x in fixtures}),4)
        for i,f in enumerate(fixtures):
            self.assertTrue(f.closed)
            self.assertTrue(all(f.writer.db is not x.writer.db for x in fixtures[:i]))
            with self.assertRaises(sqlite3.ProgrammingError):
                f.writer.db.in_transaction
        self.assertEqual(len(fe.candidate_serials-start_serials),4) # B, C, E, E re-offer

    def test_invalid_group_and_route_reject_before_native_io(self):
        f=Fixture(self)
        host=f.host()
        claims=claim_rows(Q2)
        invalid=(
            (host, ((claims[0][0],claims[0][1],'{"query":"ancestor(b,a)"}'),claims[1])),
            (host, (claims[0],("Is a an ancestor of b?","english",'{"query":"ancestor(a,b)"}'))),
            (host, (("ancestor(a, b)","ir",claims[0][2]),claims[1])),
            (host, ((claims[0][0],claims[0][1],'{"query":"ancestor(a,b)","store":"store-B"}'),claims[1])),
            (replace(host,expected_view=replace(host.expected_view,principal="admin")),claims),
            (host, (claims[0],)*65),
        )
        for i,(bound,raw_claims) in enumerate(invalid):
            with self.subTest(bad=i):
                packet,r=self.run_bundle(f,host=bound,claims=raw_claims)
                self.unknown(packet)
                self.assertEqual(r.counts(),(0,0,0,0,0,0))
                self.assertEqual(r.reader_attempts,[])
        for bound in (replace(host,store="store-B"),replace(host,scope="scope-B"),
                      replace(host,principal="admin",
                              expected_view=replace(host.expected_view,principal="admin"))):
            with self.subTest(route=bound):
                packet,r=self.run_bundle(f,host=bound)
                self.unknown(packet)
                self.assertEqual(r.counts(),(0,0,0,0,0,0))
                self.assertEqual(r.reader_attempts,["many"])
                self.assertEqual(r.route_rejects,[1])
                self.assertEqual(r.connect_attempts,[])
        other=Fixture(self,"store-B","scope-B","admin")
        packet,r=self.run_bundle(other,Q1)
        self.assertEqual(r.counts(),(3,3,3,3,2,1))
        self.assert_native_stable(other,r,Q1,other.state(),B_SUPPORT,3)
        self.assert_selected(packet,other,Q1,(0,),other.state(),B_SUPPORT)
        self.assertTrue(all(x[4]=="admin" for x in r.dispatches))
        f.verify()

    def test_invalid_selection_no_final_read(self):
        for choice in ("invented","duplicate","reverse","header"):
            with self.subTest(choice=choice):
                f=Fixture(self)
                packet,r=self.run_bundle(f,choice=choice)
                self.unknown(packet)
                self.assertEqual(r.counts(),(2,4,4,4,1,1))
                self.assertEqual(r.reader_attempts,["many","many"])
                self.assertEqual(r.route_rejects,[])
                self.assertEqual(r.mutations,[])
                self.assert_native_stable(f,r,Q2,f.state(),A_SUPPORT,2)

    def test_20_boundary_mutations_whole_UNKNOWN_all_requested_rows(self):
        total=[0]*6
        for name in MUTATIONS:
            for when in (1,2):
                with self.subTest(mutation=name,after=when):
                    f=Fixture(self)
                    old=f.state()
                    p,r=self.run_bundle(f,mutate_after=(when,name))
                    self.unknown(p)
                    expected=(when+1,2*(when+1),2*(when+1),
                              2*(when+1)-(2 if name in ("lag","verifier") else 0),
                              when,when-1)
                    self.assertEqual(r.counts(),expected)
                    self.assertEqual(r.mutations,[(name,old,f.state())])
                    self.assertEqual(r.injected,[])
                    self.assertEqual(r.route_rejects,[])
                    self.assertEqual([x[2] for x in r.dispatches],[Q2]*(when+1))
                    # Compare every native phase and both rows, not just E's terminal
                    # UNKNOWN or the selected row. Expected state is writer-known.
                    first_rows=r.returned[:-1]
                    self.assertEqual(len(first_rows),when)
                    for _,rows in first_rows:
                        self.assert_native_rows(rows,literal_rows(
                            Q2,old,"public",A_SUPPORT,4))
                    last=r.returned[-1][1]
                    self.assert_native_rows(last,mutation_expected_rows(name,f.state()))
                    f.verify()
                    total=[x+y for x,y in zip(total,r.counts(),strict=True)]
        self.assertEqual(total,[50,100,100,92,30,10])

    def test_connect_and_authority_faults_and_valid_wrong_tip(self):
        for phase in (1,2,3):
            with self.subTest(connect=phase):
                f=Fixture(self)
                packet,r=self.run_bundle(f,connect_fault=phase)
                self.unknown(packet)
                self.assertEqual(r.injected,[("connect",phase)])
                self.assertEqual(r.counts(),(phase-1,2*phase,2*phase,2*(phase-1),
                                             phase-1,int(phase==3)))
                self.assertEqual(len(r.connect_attempts),phase)
                for _,rows in r.returned[:-1]:
                    self.assert_native_rows(rows,literal_rows(Q2,f.state(),"public",A_SUPPORT,4))
                self.assert_native_rows(r.returned[-1][1],
                    literal_rows(Q2,f.state(),"public",A_SUPPORT,4,
                                 reason="fresh read view unavailable"))
                self.assertEqual(r.mutations,[])
        for phase in (1,2):  # first/second authority correspond to phase2/3
            for fault in ("raise","invalid","wrong"):
                with self.subTest(authority=phase,fault=fault):
                    f=Fixture(self)
                    packet,r=self.run_bundle(f,tip_fault=(phase,fault))
                    self.unknown(packet)
                    self.assertEqual(r.injected,[("tip-"+fault,phase)])
                    extra=int(fault=="wrong")  # valid wrong digest still reads natively
                    self.assertEqual(r.counts(),(phase+extra,2*(phase+extra),2*(phase+extra),
                                                 2*phase,phase,phase-1))
                    for _,rows in r.returned[:phase]:
                        self.assert_native_rows(rows,literal_rows(Q2,f.state(),"public",A_SUPPORT,4))
                    if extra:
                        self.assertEqual(r.dispatches[-1][3],"f"*64)
                        self.assert_native_rows(r.returned[-1][1],
                            literal_rows(Q2,f.state(),"public",A_SUPPORT,4,
                                         reason="current raw cut not established"))
                    self.assertEqual(r.mutations,[])

    def test_final_phase_first_pointer_old_atomic_vs_mixed_sequential(self):
        f=Fixture(self)
        old=f.state()
        packet,r=self.run_bundle(f,internal=True)
        self.assertEqual(r.counts(),(3,6,6,6,2,1))
        self.assertEqual(r.mutations,[("acl",old,f.state())])
        self.assertEqual(r.pointer_hits,[(j,None,(old[2],old[1])) for j in (1,2,3)])
        self.assertEqual(f.seq,1)
        self.assert_selected(packet,f,Q2,(0,),old,A_SUPPORT)
        expected_old=literal_rows(Q2,old,"public",A_SUPPORT,4)
        for _,rows in r.returned:
            self.assert_native_rows(rows,expected_old)
        # A distinct, later native read is separately counted. It cannot
        # retroactively make the returned old AS_OF packet delivery-current.
        later=Recorder(f)
        with later.spy():
            visible=later.read_many(f.store,f.scope,Q2,tip=f.tip,principal=f.principal)
        later.assert_audit(self)
        self.assertEqual(later.counts(),(1,2,2,2,0,0))
        expected_new=literal_rows(Q2,f.state(),"public",A_SUPPORT,4,blocked=(3,))
        self.assert_native_rows(visible,expected_new)
        self.assert_native_rows(later.returned[0][1],expected_new)

        g=Fixture(self)  # independent old identical fixture; not a latency comparison
        old2=g.state()
        self.assertEqual(old2,old)
        rejected,s=self.run_bundle(g,internal=True,mode="sequential")
        self.unknown(rejected)
        self.assertEqual(s.counts(),(6,6,6,0,2,1))
        self.assertEqual(len(s.single_lookups),6)
        self.assertEqual(s.mutations,[("acl",old2,g.state())])
        self.assertEqual(s.pointer_hits,[(phase,row,(old2[2],old2[1]))
                                         for phase in (1,2,3) for row in (0,1)])
        expected_old2=literal_rows(Q2,old2,"public",A_SUPPORT,4)
        expected_new2=literal_rows(Q2,g.state(),"public",A_SUPPORT,4,blocked=(3,))
        for _,rows in s.returned[:-1]:
            self.assert_native_rows(rows,expected_old2)
        last=s.returned[-1][1]
        self.assert_native_rows(last,(expected_old2[0],expected_new2[1]))
        self.assertEqual(g.seq,1)
        f.verify()
        g.verify()
