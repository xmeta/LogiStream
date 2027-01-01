"""Pure memory controls of the same atomic group contract; no real DB."""
from hashlib import sha256
import json
import unittest

from logistream.core.snapshot_txn import Outcome
from reproduction.snapshot_follow_view_dev import FollowAnswer, ReadView
from reproduction import controlled_ancestor_query_gate_dev as a
from reproduction import follow_answer_packet_dev as b
from reproduction import controlled_ancestor_bundle_dev as e

TIP = "1" * 64
SNAP = "2" * 64
HOST = e.HostBinding("store", "scope", "p", a.ExpectedView(TIP, 4, SNAP, 7, "p"))
ALL = tuple((x, y) for x in "abcdefgh" for y in "abcdefgh")
SUPPORTS = {("a", "b"): (1,), ("b", "c"): (2,), ("a", "c"): (1, 2)}


def claim(x, y, language):
    text = "ancestor(%s,%s)" % (x, y)
    raw = {"ir": text, "english": "Is %s an ancestor of %s?" % (x, y),
           "japanese": "%sは%sの祖先ですか？" % (x, y)}[language]
    return raw, language, json.dumps({"query": text})


def plan(k):
    pairs = (("a", "c"), ("b", "a")) if k == 2 else ALL[:k]
    return tuple(claim(x, y, ("ir", "english", "japanese")[i % 3])
                 for i, (x, y) in enumerate(pairs))


def digest(claims):
    # Independent literal serialization oracle: only fixed valid fixture inputs.
    contents = []
    for i, (raw, lang, proposal) in enumerate(claims):
        contents.append([i, sha256(raw.encode()).hexdigest(), lang,
                         "controlled-ancestor-question@1", json.loads(proposal)["query"]])
    return sha256(json.dumps(["controlled-ancestor-atomic-bundle@1", contents],
                             ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def project(packet):
    if type(packet) is b.Abstention:
        return ("UNKNOWN",)
    return (packet.status, packet.group_sha256, packet.tip, packet.epoch,
            packet.snapshot, packet.policy_seq, tuple(
                (x.binding.ordinal, x.binding.raw_sha256, x.binding.language,
                 x.binding.parser_version, x.binding.query, x.binding.query_text,
                 x.result, x.template, x.support_ids) for x in packet.rows))


def truth(claims, positions):
    result = []
    for i in positions:
        raw, lang, proposal = claims[i]
        text = json.loads(proposal)["query"]
        x, y = text[9:-1].split(",")
        support = SUPPORTS.get((x, y), ())
        result.append((i, sha256(raw.encode()).hexdigest(), lang,
                       "controlled-ancestor-question@1", ("ancestor", x, y), text,
                       "VERIFIED" if support else "NOT_IN_SNAPSHOT",
                       ("Supported in the rechecked read view." if support else
                        "Not in the rechecked snapshot; not a claim of falsity."), support))
    return ("AS_OF", digest(claims), TIP, 4, SNAP, 7, tuple(result))


class Fixture:
    """Independent synthetic read contract. A read counts one opened view.
    Batch pins one view at entry; singles can see a phase-internal event.
    requested records all queries in each phase, even a failed whole result.
    """
    def __init__(self, claims, *, fault=None, phase=2, positions=(0,)):
        self.k = len(claims)
        self.fault, self.phase, self.positions = fault, phase, positions
        self.calls, self.tips, self.selections = [], [], []
        self.observed = 0
        self.event = False

    def make(self, text, phase, index, tip, principal, internal=False):
        x, y = text[9:-1].split(",")
        support = SUPPORTS.get((x, y), ())
        if self.fault == "all_positive":
            support = (1,)
        status = "VERIFIED" if support else "NOT_IN_SNAPSHOT"
        detail = ",".join(map(str, support)) if support else "absent at watermark 2"
        epoch, snap, seq = 4, SNAP, 7
        # Phase-boundary events affect the entire phase; a fault on the last
        # row is deliberately nonselected (selected index 0 in fault cases).
        if phase == self.phase and index == self.k - 1:
            if self.fault == "withdrawal":
                status, detail = "NOT_IN_SNAPSHOT", "absent at watermark 3"
            elif self.fault == "support":
                status, detail = "VERIFIED", "1"
            elif self.fault == "acl" or self.fault == "unknown":
                return FollowAnswer(Outcome("UNKNOWN", "deferred"))
            elif self.fault == "policy":
                seq = 8
            elif self.fault == "epoch":
                epoch = 5
            elif self.fault == "snapshot":
                snap = "3" * 64
            elif self.fault == "principal":
                principal = "other"
            elif self.fault == "other_query":
                x, y = ("h", "h") if (x, y) != ("h", "h") else ("a", "c")
            elif self.fault == "cut":
                status, detail = "NOT_IN_SNAPSHOT", "absent at watermark 0"
            elif self.fault == "missing":
                return object()
            elif self.fault == "partial_exception":
                raise RuntimeError("fixture read fault")
        if internal:
            seq = 8
        return FollowAnswer(Outcome(status, detail, snap),
                            ReadView(tip, epoch, snap, seq, ("ancestor", x, y), principal))

    def _check(self, store, scope, principal):
        if (store, scope, principal) != ("store", "scope", "p"):
            raise AssertionError("host request")

    def read_many(self, store, scope, texts, *, tip, principal):
        self._check(store, scope, principal)
        phase = len(self.calls)
        self.calls.append((phase, tip, tuple(texts)))
        # Same event schedule after first row in final phase; the already
        # owned batch's view remains unchanged for its subsequent rows.
        old_event = self.event
        result = []
        for i, text in enumerate(texts):
            self.observed += 1
            result.append(self.make(text, phase, i, tip, principal, old_event))
            if self.fault == "phase_internal" and phase == self.phase and i == 0:
                self.event = True
        if self.fault == "short" and phase == self.phase:
            return tuple(result[:-1])
        if self.fault == "reorder" and phase == self.phase:
            return tuple(reversed(result))
        return tuple(result)

    def read_one(self, store, scope, text, *, tip, principal):
        self._check(store, scope, principal)
        phase, index = divmod(len(self.calls), self.k)
        self.calls.append((phase, tip, (text,)))
        self.observed += 1
        v = self.make(text, phase, index, tip, principal, self.event)
        if self.fault == "phase_internal" and phase == self.phase and index == 0:
            self.event = True
        return v

    def authority(self, store, scope, *, principal):
        self._check(store, scope, principal)
        self.tips.append(1)
        return "9" * 64 if self.fault == "tip" and len(self.tips) == self.phase else TIP

    def select(self, ids):
        assert type(ids) is tuple and len(ids) == self.k
        assert all(type(i) is str for i in ids)
        assert len(set(ids)) == self.k
        self.selections.append(ids)
        if self.fault == "selection_duplicate":
            return (ids[0], ids[0])
        if self.fault == "selection_order":
            return (ids[-1], ids[0])
        if self.fault == "selection_foreign":
            return ("foreign",)
        return tuple(ids[i] for i in self.positions)

    def counters(self):
        return len(self.calls), sum(len(c[2]) for c in self.calls), self.observed, len(self.tips), len(self.selections)


def phased_single_control(claims, host, f):
    """Independent composition baseline, not per-claim C runs.

    Every phase issues K actual single callbacks sequentially, then validates
    the atomic group's complete output. All previously selected and unselected
    evidence remains compulsory. B2 is retained for begin/accept/selection.
    """
    try:
        expected = a._validated_expected(host.expected_view)
        if (expected is None or expected.principal != host.principal
                or type(claims) is not tuple or not 1 <= len(claims) <= 64):
            return ("UNKNOWN",)
        labels = []
        for item in claims:
            if type(item) is not tuple or len(item) != 3:
                return ("UNKNOWN",)
            raw, lang, proposal = item
            q = a.interpret_question(raw, lang)
            if q is None or not a._matching_candidate(proposal, q):
                return ("UNKNOWN",)
            labels.append(q)
        texts = tuple(x.query_text for x in labels)
        if len(set(texts)) != len(texts):
            return ("UNKNOWN",)
        stamp = (expected.tip, expected.epoch, expected.snapshot,
                 expected.policy_seq, expected.principal)
        group_sha = digest(claims)

        def read_phase(tip):
            collected = []
            for t in texts:
                try:
                    collected.append(f.read_one(host.store, host.scope, t,
                                                tip=tip, principal=host.principal))
                except Exception:
                    collected.append(None)
            if f.fault == "short" and f.calls[-1][0] == f.phase:
                collected.pop()
            if f.fault == "reorder" and f.calls[-1][0] == f.phase:
                collected.reverse()
            return tuple(collected)

        def checked(answers):
            if len(answers) != len(labels):
                raise ValueError("envelope")
            checked = []
            for ans, label in zip(answers, labels):
                if a._checked_answer_status(ans, label, expected) not in (
                        "VERIFIED", "NOT_IN_SNAPSHOT"):
                    raise ValueError("A2 pin")
                rr = b._row(ans, label.query, expected.tip, expected.principal)
                if rr[0] != stamp:
                    raise ValueError("stamp")
                checked.append(rr)
            cuts = [int(r[3].split()[-1]) for r in checked if r[2] == "NOT_IN_SNAPSHOT"]
            if cuts and (min(cuts) != max(cuts) or any(
                    max(row[4], default=0) > cuts[0] for row in checked)):
                raise ValueError("cut")
            return tuple(checked)

        initial = checked(read_phase(expected.tip))

        def authority():
            return f.authority(host.store, host.scope, principal=host.principal)

        def fresh(requested, *, tip, principal):
            assert requested == texts and principal == host.principal
            seen = read_phase(tip)
            if tip != expected.tip or checked(seen) != initial:
                raise ValueError("fresh mismatch")
            return seen

        session = b.FollowAnswerPacket(authority, fresh)
        offer = session.begin(group_sha, texts, subject=host.principal, scope=host.scope)
        if offer is None:
            return ("UNKNOWN",)
        chosen = f.select(offer.candidate_ids)
        result = session.accept(offer.token, chosen, group_sha, texts,
                                subject=host.principal, scope=host.scope)
        if type(result) is not b.AsOfPacket:
            return ("UNKNOWN",)
        if (result.question_sha, result.tip, result.epoch, result.snapshot,
                result.policy_seq) != (group_sha, *stamp[:4]):
            return ("UNKNOWN",)
        which = tuple(offer.candidate_ids.index(c) for c in chosen)
        selected = []
        if len(which) != len(result.rows):
            return ("UNKNOWN",)
        for i, row in zip(which, result.rows):
            label = labels[i]
            if (row.query, row.result, row.support_ids) != (
                    initial[i][1], initial[i][2], initial[i][4]):
                return ("UNKNOWN",)
            selected.append((i, label.raw_sha256, label.language, label.parser_version,
                             label.query, label.query_text, row.result, row.template, row.support_ids))
        return (result.status, result.question_sha, result.tip, result.epoch,
                result.snapshot, result.policy_seq, tuple(selected))
    except Exception:
        return ("UNKNOWN",)


def batch(claims, f, host=HOST):
    return project(e.answer_bundle(claims, host=host, read_many=f.read_many,
                                   trusted_tip=f.authority, select_ids=f.select))


class BundleTests(unittest.TestCase):
    def test_minimal_stable_two_and_full_sixty_four(self):
        for k in (2, 64):
            claims = plan(k)
            positions = tuple(range(k))
            f1, f2 = Fixture(claims, positions=positions), Fixture(claims, positions=positions)
            one = phased_single_control(claims, HOST, f1)
            group = batch(claims, f2)
            self.assertEqual(one, truth(claims, positions))
            self.assertEqual(group, one)
            self.assertEqual(f1.counters(), (3*k, 3*k, 3*k, 2, 1))
            self.assertEqual(f2.counters(), (3, 3*k, 3*k, 2, 1))

    def test_stable_one_eight_and_selected_subsets(self):
        for k in (1, 2, 8, 64):
            claims = plan(k)
            positions = tuple(range(0, k, 2))
            f1, f2 = Fixture(claims, positions=positions), Fixture(claims, positions=positions)
            self.assertEqual(phased_single_control(claims, HOST, f1), truth(claims, positions))
            self.assertEqual(batch(claims, f2), truth(claims, positions))
            self.assertEqual(f1.counters(), (3*k, 3*k, 3*k, 2, 1))
            self.assertEqual(f2.counters(), (3, 3*k, 3*k, 2, 1))

    def test_invalid_any_claim_no_io(self):
        good = plan(2)
        bad = ((), good[0], good + (good[0],), good + (claim("a","c","english"),),
               good[:1] + (("a is bad", "english", good[1][2]),),
               good[:1] + ((good[1][0], good[1][1], good[0][2]),),
               good[:1] + ((good[1][0], good[1][1], '{"query":"ancestor(b,a)","query":"ancestor(b,a)"}'),),
               good[:1] + ((good[1][0], good[1][1], good[1][2], HOST),),
               good * 33, list(good))
        for inp in bad:
            f = Fixture(good)
            self.assertEqual(batch(inp, f), ("UNKNOWN",))
            self.assertEqual(f.counters(), (0, 0, 0, 0, 0))
        f = Fixture(good)
        invalid = e.HostBinding("store", "scope", "other", HOST.expected_view)
        self.assertEqual(batch(good, f, invalid), ("UNKNOWN",))
        self.assertEqual(f.counters(), (0, 0, 0, 0, 0))

    def test_no_selected_rows_when_unselected_changed_or_failed(self):
        claims = plan(2)
        for phase in (1, 2):
            for fault in ("withdrawal", "support", "acl", "unknown", "policy",
                          "epoch", "snapshot", "principal", "other_query", "cut",
                          "missing", "partial_exception", "short", "reorder", "tip"):
                f1 = Fixture(claims, fault=fault, phase=phase)
                f2 = Fixture(claims, fault=fault, phase=phase)
                self.assertEqual(phased_single_control(claims, HOST, f1), ("UNKNOWN",), (fault, phase))
                self.assertEqual(batch(claims, f2), ("UNKNOWN",), (fault, phase))
                attempts = phase + 1
                self.assertEqual(f1.counters()[:2], (attempts*2, attempts*2))
                self.assertEqual(f2.counters()[:2], (attempts, attempts*2))
                self.assertEqual(f2.counters()[3:], (phase, phase-1))
                self.assertEqual(f1.counters()[3:], (phase, phase-1))

    def test_bad_first_rows_and_all_positive_cut_unknown(self):
        claims = plan(2)
        for fault in ("cut", "unknown", "policy", "epoch",
                      "snapshot", "principal", "other_query", "missing",
                      "partial_exception", "short", "reorder"):
            f1, f2 = Fixture(claims, fault=fault, phase=0), Fixture(claims, fault=fault, phase=0)
            self.assertEqual(batch(claims, f2), ("UNKNOWN",), fault)
            self.assertEqual(phased_single_control(claims, HOST, f1), ("UNKNOWN",), fault)
            self.assertEqual(f1.counters(), (2, 2, 2, 0, 0))
            self.assertEqual(f2.counters(), (1, 2, 2, 0, 0))
        f1, f2 = Fixture(claims, fault="all_positive", positions=(0,1)), Fixture(claims, fault="all_positive", positions=(0,1))
        p1, p2 = phased_single_control(claims, HOST, f1), batch(claims, f2)
        self.assertEqual(p1, p2)
        self.assertEqual(p2[0], "AS_OF")
        self.assertEqual(tuple(row[6:] for row in p2[-1]),
                         (("VERIFIED", "Supported in the rechecked read view.", (1,)),)*2)
        self.assertEqual(f1.counters(), (6,6,6,2,1))
        self.assertEqual(f2.counters(), (3,6,6,2,1))

    def test_foreign_fields_and_utf8_do_not_read(self):
        class Poison:
            calls = 0
            def __eq__(self, other):
                type(self).calls += 1
                raise RuntimeError("foreign compare")
            def __hash__(self):
                type(self).calls += 1
                raise RuntimeError("foreign hash")
            def __str__(self):
                type(self).calls += 1
                raise RuntimeError("foreign string")
            def __repr__(self):
                type(self).calls += 1
                raise RuntimeError("foreign repr")
        class S(str):
            pass
        class T(tuple):
            pass
        c = plan(2)
        for bad in (Poison(), S("ancestor(a,c)"), "\\ud800", "x"*65):
            for j in range(3):
                item = list(c[0])
                item[j] = bad
                f = Fixture(c)
                self.assertEqual(batch((tuple(item), c[1]), f), ("UNKNOWN",))
                self.assertEqual(f.counters(), (0,0,0,0,0))
        for group in (T(c), (T(c[0]), c[1])):
            f = Fixture(c)
            self.assertEqual(batch(group, f), ("UNKNOWN",))
            self.assertEqual(f.counters(), (0,0,0,0,0))
        f = Fixture(c)
        pin = a.ExpectedView(TIP, True, SNAP, 7, "p")
        self.assertEqual(batch(c, f, e.HostBinding("store","scope","p",pin)), ("UNKNOWN",))
        self.assertEqual(f.counters(), (0,0,0,0,0))
        self.assertEqual(Poison.calls, 0)

    def test_all_three_observations_and_invalid_selection(self):
        claims = plan(2)
        for fault in ("selection_duplicate", "selection_order", "selection_foreign"):
            f1, f2 = Fixture(claims, fault=fault), Fixture(claims, fault=fault)
            self.assertEqual(batch(claims, f2), ("UNKNOWN",))
            self.assertEqual(phased_single_control(claims, HOST, f1), ("UNKNOWN",))
            self.assertEqual(f2.counters(), (2, 4, 4, 1, 1))
            self.assertEqual(f1.counters(), (4, 4, 4, 1, 1))

    def test_raw_and_group_order_change_group_digest(self):
        c = plan(2)
        changed = (claim("a","c","english"), c[1])
        sw = tuple(reversed(c))
        v = [batch(x, Fixture(x, positions=(0,1))) for x in (c, changed, sw)]
        for p, x in zip(v, (c,changed,sw)):
            self.assertEqual(p, truth(x, (0,1)))
        self.assertEqual(len({x[1] for x in v}), 3)

    def test_phase_internal_event_distinguishes_observation_contracts(self):
        claims = plan(2)
        f1 = Fixture(claims, fault="phase_internal", phase=2)
        f2 = Fixture(claims, fault="phase_internal", phase=2)
        self.assertEqual(phased_single_control(claims, HOST, f1), ("UNKNOWN",))
        self.assertEqual(batch(claims, f2), truth(claims, (0,)))
        self.assertTrue(f1.event and f2.event)
        self.assertEqual(f1.counters(), (6, 6, 6, 2, 1))
        self.assertEqual(f2.counters(), (3, 6, 6, 2, 1))
        # This is same external event after first observation, DIFFERENT pinned
        # view opportunities, so not a general non-inferiority or freshness claim.


if __name__ == "__main__":
    unittest.main()
