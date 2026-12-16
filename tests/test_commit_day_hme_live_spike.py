"""Fixed development splice; keep the native receiver alive when reopening the read view."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core import gkr
from logistream.core.ledger import Record, solve
from logistream.core.snapshot_txn import SnapshotStore
from reproduction import aoe_ground_projection_dev as ground
from reproduction import parent_temporal_commit_dev as temporal
from reproduction.hme_catchup_dev import Reading
from reproduction.snapshot_hme_receive_dev import CatchupSnapshotHandoff

MON = date(2026, 12, 14)
WED = date(2026, 12, 16)
ROWS = (
    Record("parent(a,b)", "report", 7),
    Record("parent(a,b)", "operator", 9, "ADMIT", 1),
    Record("parent(a,b)", "operator", 9, "RETRACT", 1),
    Record("parent(a,b)", "operator", 9, "ADMIT", 1),
)
SIDE = (
    temporal.Annotation(MON, MON, "initial-approval", "Reported"),
    temporal.Annotation(WED, None, "withdrawal", "Reported"),
    temporal.Annotation(WED, MON, "new-approval", "Observed"),
)


def query(day):
    return gkr.Query("a", "parent_b", MON, day, gkr.Context("UTC"))


def build(path, *, split=True):
    writer = temporal.NewFixture(path, "fixed-owner")
    try:
        if split:
            old = writer.append(writer.initial, ROWS[:2], SIDE[:1])
            return old, writer.append(old, ROWS[2:], SIDE[1:])
        return None, writer.append(writer.initial, ROWS, SIDE)
    finally:
        writer.close()


class LiveTemporalHandoff(CatchupSnapshotHandoff):
    """One finite profile, with a trust-side selection, not fields on a reply."""

    def __init__(self, store, tip, authority, cut, day):
        super().__init__(store, tip, 12)
        self.authority, self.cut, self.day = authority, cut, day
        self.retire_wait = False
        self.seen = None

    def _visible_tip(self, reply):
        tip = super()._visible_tip(reply)
        if tip is None:
            return None
        crossed = temporal.reopen(self._store.path, self.authority, self.cut, query(self.day))
        if crossed is None:
            self.seen = ("unavailable", ())
            return None
        self.seen = ("temporal_yes" if crossed.native_and_temporal_yes else "temporal_hold",
                     crossed.temporal_result.deps)
        active, active_at = None, None
        _, records, native_tip = self._store.ledger.read(tip)
        if (tip != native_tip or tip != self.authority.raw_tip or self.cut != len(records)
                or len(records) != 4
                or tuple(row.status for row in records) != ("REPORTED", "ADMIT", "RETRACT", "ADMIT")):
            return None
        # This explicit finite profile has one original. The newest ADMIT ordinal
        # is not the original RID returned by #99. Dereference each control row.
        for ordinal, record in enumerate(records[1:], 2):
            if (record.raw, record.ref) != (records[0].raw, 1):
                return None
            if record.status == "RETRACT":
                active, active_at = None, None
            elif record.status == "ADMIT":
                active, active_at = 1, ordinal
        # #400's fixed reconstruction maps the original + ADMIT ordinal to
        # this Fact RID. The public development result projects each bound
        # dependency to (RID, evidence label, status), not a Fact object.
        expected = None if active is None else f"raw{active}-admit{active_at}"
        bound_inputs = (("retract-3", SIDE[1].evidence, SIDE[1].trust),
                        (expected, SIDE[2].evidence, SIDE[2].trust))
        if (not crossed.native_and_temporal_yes or crossed.temporal_inputs != bound_inputs
                or crossed.temporal_result.deps != ("retract-3", expected) or self.retire_wait):
            return None
        return tip


def year_month_day(day):
    return day.year, day.month, day.day


def compare_columns(expected, actual, path=()):
    """Identify exact typed differences; Python scalar equality is too weak."""
    if type(actual) is not type(expected):
        return (path,)
    if type(expected) is dict:
        # The schema uses only literal str column names.
        if any(type(k) is not str for k in actual) or set(expected) != set(actual):
            return (path,)
        return tuple(d for k in expected for d in
                     compare_columns(expected[k], actual[k], (*path, k)))
    if type(expected) is tuple:
        if len(expected) != len(actual):
            return (path,)
        return tuple(d for i, (x, y) in enumerate(zip(expected, actual))
                     for d in compare_columns(x, y, (*path, i)))
    return () if expected == actual else (path,)


def replay_prefix(commands):
    """Independent model for this finite command set; never uses native objects."""
    from hashlib import sha256
    from json import dumps

    events, cuts, pending = [], [], {}
    publication, pub_epoch, spent = None, 0, 0
    result = None
    publications = {}
    def wire(obj):
        return dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii")
    def source_tip():
        tip = sha256(b"parents-v1/abcdefgh").hexdigest()
        for raw, source, acquired, operation, ref, _ in events:
            row = dict(raw=raw, source=source, acquired=acquired, status=operation, ref=ref)
            tip = sha256(tip.encode("ascii") + wire(row)).hexdigest()
        return tip

    for command, args in commands:
        if command == "raw":
            events.append(args)
        elif command == "commit":
            cuts.append(len(events))
        elif command == "publish":
            if args not in publications:
                # Fixed one-atom manifest; this is not an implementation of closure.
                op = "ancestor-closure-v1"
                payload = dict(operator=op, facts=[[["ancestor", "a", "b"], [1]]])
                manifest = dict(job=args, base=publication or "", watermark=len(events),
                                raw_tip=source_tip(), policy_watermark=0, raw_ids=[1],
                                body=sha256(wire(payload)).hexdigest(), operator=op,
                                verifier="replay-v1", checks={"replay": True})
                publications[args] = sha256(wire(manifest)).hexdigest()
            publication = publications[args]
            pub_epoch += 1
        elif command == "offer":
            pending[args] = [publication, pub_epoch, 4, False, None]
        elif command == "call":
            pending[args][4] = 2
        elif command == "arrive":
            label, day = args
            offered_id, offered_epoch, _, received, fee = pending[label]
            if fee is None:
                raise AssertionError("arrival without called ticket")
            before = (spent, sum(v[2] for v in pending.values()))
            # Model the authoring actions, including the boundary/withdrawal history.
            active, historical, withdrawn = None, None, False
            for ordinal, (_, _, _, operation, _, known) in enumerate(events, 1):
                if operation == "ADMIT":
                    active = ordinal
                    if known <= day:
                        historical = ordinal
                elif operation == "RETRACT":
                    active = None
                    if known <= day:
                        historical = None
                        withdrawn = True
            dependencies = (("retract-3",) if withdrawn else ()) + (f"raw1-admit{historical}",)
            reached = not received and (offered_id, offered_epoch) == (publication, pub_epoch)
            grant = reached and active == historical
            if not received:
                pending[label][2:4] = [0, True]
                spent += fee
            held = sum(v[2] for v in pending.values())
            result = dict(ticket=label, known=day, raw=tuple(r[:5] for r in events), tip=source_tip(),
                          physical_cut=(4, 4 in cuts), historical=("VALUE", True, dependencies, "Reported"),
                          inputs=tuple({
                              "raw1-admit2": ("raw1-admit2", "initial-approval", "Reported"),
                              "retract-3": ("retract-3", "withdrawal", "Reported"),
                              "raw1-admit4": ("raw1-admit4", "new-approval", "Observed"),
                          }[rid] for rid in dependencies),
                          in_band=("temporal_yes", dependencies) if reached else None,
                          in_band_reads=int(reached), observer_args=((4, day),),
                          receipt_read_args=((4, day),) if reached else (),
                          native=("PUBLISHED", "VERIFIED", 0, fee),
                          offer=(offered_id, offered_epoch), now=(publication, pub_epoch),
                          arrival="REJECTED" if received else "PROJECTED" if grant else "RETIRED",
                          projected=int(grant), before=(*before, 12-sum(before)),
                          after=(spent, held, 12-spent-held))
        else:
            raise AssertionError(command)
    if result is None:
        raise AssertionError("no arrival in prefix")
    return result


# Values below describe commands, not calls to the native checker.
MODEL_SEED = (
    ("raw", ("parent(a,b)", "report", 7, "REPORTED", 0, (2026, 12, 14))),
    ("raw", ("parent(a,b)", "operator", 9, "ADMIT", 1, (2026, 12, 14))),
    ("commit", ()),
    ("raw", ("parent(a,b)", "operator", 9, "RETRACT", 1, (2026, 12, 16))),
    ("raw", ("parent(a,b)", "operator", 9, "ADMIT", 1, (2026, 12, 16))),
    ("commit", ()),
    ("publish", "S"), ("publish", "T"), ("publish", "S"),
)


class IndependentReplayGrid(TestCase):
    def test_current_and_historical_at_unchanged_or_aba_publication(self):
        pairs = []
        for day in (MON, WED):
            for aba in (False, True):
                with self.subTest(day=day, aba=aba):
                    rows = self.trace(day, aba)
                    self.assertEqual(len(rows), 2 if day == WED and not aba else 4)
                    for at, (expected, actual) in enumerate(rows):
                        pairs.append((day, aba, at, expected, actual))
                        with self.subTest(arrival=at):
                            self.assertEqual(compare_columns(expected, actual), (), f"arrival {at}")
        self.assertEqual(len(pairs), 14)
        day, aba, at, expected, actual = next(x for x in pairs if x[:3] == (WED, True, 0))
        mutations = (
            (dict(actual, now=(actual["now"][0], actual["offer"][1])), ("now", 1)),
            (dict(actual, now=(actual["now"][0], float(actual["now"][1]))), ("now", 1)),
            (dict(actual, historical=(actual["historical"][0], 1, *actual["historical"][2:])),
             ("historical", 1)),
            (dict(actual, native=(*actual["native"][:3], 2.0)), ("native", 3)),
        )
        for mutant, changed in mutations:
            self.assertEqual(compare_columns(expected, mutant), (changed,))
        _, _, _, expected_old, _ = next(x for x in pairs if x[:3] == (MON, False, 0))
        self.assertEqual(compare_columns(expected_old, dict(expected_old, known=(2026, 12, 15))),
                         (("known", 2),))
        for name in ("observer_args", "receipt_read_args"):
            self.assertEqual(compare_columns(expected_old, dict(expected_old, **{name: ((4, (2026, 12, 15)),)})),
                             ((name, 0, 1, 2),))
            self.assertEqual(compare_columns(expected_old, dict(expected_old, **{name: ((2, (2026, 12, 14)),)})),
                             ((name, 0, 0),))

    def trace(self, day, aba):
        with TemporaryDirectory() as d:
            path = Path(d) / "raw.db"
            _, authority = build(path)
            with_store = SnapshotStore(path)
            try:
                tip = authority.raw_tip
                ids = {}
                for label in ("S", "T"):
                    self.assertEqual(with_store.stage(label, tip).status, "STAGED")
                    out = with_store.publish(label, tip)
                    self.assertEqual(out.status, "COMMITTED")
                    ids[label] = out.snapshot
                self.assertNotEqual(ids["S"], ids["T"])
                self.assertEqual(with_store.rollback(ids["T"], ids["S"]).status, "COMMITTED")
                owner = LiveTemporalHandoff(with_store, tip, authority, 4, day)
                for pos, row in enumerate(ROWS, 1):
                    self.assertEqual(owner.deliver(pos, row), "applied")
                self.assertEqual(owner.read_hme()[1], Reading("VERIFIED", True, (1,)))
                commands = list(MODEL_SEED)
                comparisons = []

                def offer(label):
                    commands.append(("offer", label))
                    native_tip, epoch, offered = owner.versions()
                    key = owner.offer("same-logical-request", 4, route="hme")
                    reply = owner.call(key)
                    commands.append(("call", label))
                    self.assertEqual(reply.tip, native_tip)
                    return key, reply, offered, epoch

                def arrivals(label, bundle, planned_day):
                    key, reply, offer_pub, offer_epoch = bundle
                    for _ in range(2):
                        commands.append(("arrive", (label, planned_day)))
                        expected = replay_prefix(tuple(commands))
                        native_tip, native_epoch, current = owner.versions()
                        self.assertEqual(native_epoch, offer_epoch)
                        _, raw, read_tip = with_store.ledger.read(native_tip)
                        with patch.object(temporal, "reopen", wraps=temporal.reopen) as observer_read:
                            check = temporal.reopen(path, authority, 4, query(owner.day))
                        self.assertIsNotNone(check)
                        self.assertEqual(with_store.answer(current[0], "ancestor(a,b)", native_tip,
                                                           principal="public").status, "VERIFIED")
                        before = owner.balance()
                        owner.seen = None
                        with (patch.object(ground, "project", wraps=ground.project) as spy,
                              patch.object(temporal, "reopen", wraps=temporal.reopen) as receipt_read):
                            state = owner.receive(key, reply)
                            count = spy.call_count
                            reads = receipt_read.call_count
                            if state == "PROJECTED":
                                self.assertIs(spy.call_args.args[0], with_store.ledger)
                        actual = dict(ticket=label, known=year_month_day(owner.day),
                                      raw=tuple((z.raw,z.source,z.acquired,z.status,z.ref) for z in raw),
                                      tip=read_tip, physical_cut=(owner.cut, check is not None),
                                      historical=(check.temporal_result.status, check.temporal_result.value,
                                                  check.temporal_result.deps, check.temporal_result.trust),
                                      inputs=check.temporal_inputs, in_band=owner.seen, in_band_reads=reads,
                                      observer_args=tuple((call.args[2], year_month_day(call.args[3].t_known))
                                                          for call in observer_read.call_args_list),
                                      receipt_read_args=tuple((call.args[2], year_month_day(call.args[3].t_known))
                                                              for call in receipt_read.call_args_list),
                                      native=(reply.status, reply.published.answer.status, reply.epoch,
                                              dict(reply.used)["rule_visits"]),
                                      offer=offer_pub, now=current,
                                      arrival=state, projected=count, before=before, after=owner.balance())
                        comparisons.append((expected, actual))

                first = offer("old")
                if aba:
                    for old, new in (("S", "T"), ("T", "S")):
                        self.assertEqual(with_store.rollback(ids[old], ids[new]).status, "COMMITTED")
                        commands.append(("publish", new))
                arrivals("old", first, year_month_day(day))
                if day != WED or aba:
                    owner.day = WED
                    fresh = offer("fresh")
                    self.assertIsNot(fresh[0], first[0])
                    self.assertIsNot(fresh[1], first[1])
                    arrivals("fresh", fresh, (2026, 12, 16))
                return comparisons
            finally:
                with_store.close()


class LiveBoundarySpike(TestCase):
    def test_real_cut_pair(self):
        with TemporaryDirectory() as d:
            left, right = (Path(d) / name for name in ("split.db", "single.db"))
            _, a = build(left)
            _, b = build(right, split=False)
            self.assertEqual(a.raw_tip, b.raw_tip)
            self.assertNotEqual(a.commit_tip, b.commit_tip)
            for p in (left, right):
                s = SnapshotStore(p)
                try:
                    snap, rows, tip = s.ledger.read(a.raw_tip, version=2)
                    self.assertEqual(rows, ROWS[:2])
                    self.assertTrue(solve(snap, tip, "ancestor(a,b)").recheck(snap, tip, "ancestor(a,b)"))
                finally:
                    s.close()
            prior = temporal.reopen(left, a, 2, query(MON))
            self.assertEqual((prior.native_and_temporal_yes, prior.temporal_result.deps),
                             (True, ("raw1-admit2",)))
            self.assertIsNone(temporal.reopen(right, b, 2, query(MON)))

    def test_live_receive_with_reopened_commit_view(self):
        cases = (
            ("current", "PROJECTED", ("temporal_yes", ("retract-3", "raw1-admit4"))),
            ("old_knowledge", "RETIRED", ("temporal_yes", ("raw1-admit2",))),
            ("old_pin", "RETIRED", ("unavailable", ())),
            ("nonboundary", "RETIRED", ("unavailable", ())),
            ("gap", "RETIRED", None),
            ("hidden", "RETIRED", None),
            ("retire_wait", "RETIRED", ("temporal_yes", ("retract-3", "raw1-admit4"))),
        )
        for name, disposition, observed in cases:
            with self.subTest(name=name), TemporaryDirectory() as d:
                path = Path(d) / "raw.db"
                old, actual = build(path, split=name != "nonboundary")
                store = SnapshotStore(path)
                try:
                    tip = actual.raw_tip
                    self.assertEqual(store.stage("native", tip).status, "STAGED")
                    pub = store.publish("native", tip)
                    self.assertEqual(pub.status, "COMMITTED")
                    snap, rows, read_tip = store.ledger.read(tip)
                    self.assertEqual((rows, read_tip), (ROWS, tip))
                    strict = solve(snap, tip, "ancestor(a,b)")
                    self.assertEqual(strict.status, "VERIFIED")
                    self.assertTrue(strict.recheck(snap, tip, "ancestor(a,b)"))
                    owner = LiveTemporalHandoff(store, tip, old if name == "old_pin" else actual,
                                                2 if name == "nonboundary" else 4,
                                                MON if name == "old_knowledge" else WED)
                    for ordinal, row in enumerate(ROWS[:3 if name == "gap" else 4], 1):
                        self.assertEqual(owner.deliver(ordinal, row), "applied")
                    self.assertEqual(owner.read_hme()[1], Reading("VERIFIED", name != "gap", (1,)))
                    key = owner.offer("same-logical-request", 4, route="hme")
                    reply = owner.call(key)
                    self.assertEqual((reply.status, dict(reply.used)["rule_visits"]), ("PUBLISHED", 2))
                    if name == "hidden":
                        store.policy("ACL", 1, "other")
                    self.assertEqual(store.answer(pub.snapshot, "ancestor(a,b)", tip, principal="public").status,
                                     "UNKNOWN" if name == "hidden" else "VERIFIED")
                    owner.retire_wait = name == "retire_wait"
                    self.assertEqual(owner.balance(), (0, 4, 8))
                    with patch.object(ground, "project", wraps=ground.project) as spy:
                        self.assertEqual(owner.receive(key, reply), disposition)
                        self.assertEqual(owner.seen, observed)
                        self.assertEqual(owner.balance(), (2, 0, 10))
                        self.assertEqual(owner.receive(key, reply), "REJECTED")
                        self.assertEqual(owner.balance(), (2, 0, 10))
                        self.assertEqual(spy.call_count, int(name == "current"))
                        if name == "current":
                            self.assertIs(spy.call_args.args[0], store.ledger)
                        if name in ("gap", "hidden"):
                            if name == "gap":
                                self.assertEqual(owner.deliver(4, ROWS[3]), "applied")
                            else:
                                store.policy("ACL", 1, "public")
                            self.assertEqual(owner.read_hme()[1], Reading("VERIFIED", True, (1,)))
                            self.assertEqual(store.answer(pub.snapshot, "ancestor(a,b)", tip,
                                                          principal="public").status, "VERIFIED")
                            self.assertEqual(owner.receive(key, reply), "REJECTED")
                            self.assertEqual(owner.balance(), (2, 0, 10))
                            spy.assert_not_called()

                            # The logical request is unchanged, not the native key or reply.
                            new_key = owner.offer("same-logical-request", 4, route="hme")
                            new_reply = owner.call(new_key)
                            self.assertIsNot(new_key, key)
                            self.assertIsNot(new_reply, reply)
                            self.assertEqual((new_reply.status, dict(new_reply.used)["rule_visits"]),
                                             ("PUBLISHED", 2))
                            self.assertEqual(owner.balance(), (2, 4, 6))
                            self.assertEqual(owner.receive(new_key, reply), "REJECTED")
                            self.assertEqual(owner.receive(key, new_reply), "REJECTED")
                            self.assertEqual(owner.balance(), (2, 4, 6))
                            spy.assert_not_called()
                            self.assertEqual(owner.receive(new_key, new_reply), "PROJECTED")
                            self.assertEqual(owner.seen, ("temporal_yes", ("retract-3", "raw1-admit4")))
                            self.assertEqual(owner.balance(), (4, 0, 8))
                            self.assertEqual(owner.receive(key, reply), "REJECTED")
                            self.assertEqual(owner.receive(new_key, new_reply), "REJECTED")
                            self.assertEqual(owner.balance(), (4, 0, 8))
                            self.assertEqual(spy.call_count, 1)
                            self.assertIs(spy.call_args.args[0], store.ledger)
                finally:
                    store.close()
