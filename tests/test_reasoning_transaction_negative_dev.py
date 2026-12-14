"""Development contract: stronger negative publication is explicit, local and no-write."""
from dataclasses import replace
import builtins
import sys
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS, Ledger, Record
from logistream.core import _horn_original_evidence as CHECK, reasoning_transaction as RT
from logistream.core.reasoning_transaction import Budget, ConcurrentUse, Coordinator

CHECKER = "logistream.core._horn_original_evidence"


class CheckedNonderivedTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger(':memory:')
        self.addCleanup(self.ledger.close)
        self.co = Coordinator(self.ledger, GENESIS)
        self.admit('a,b', 'b,c')

    def admit(self, *edges):
        _, events, _ = self.ledger.read(self.co.tip)
        evidence = [Record(f'parent({edge})', 'sensor', 1) for edge in edges]
        controls = [replace(record, status='ADMIT', ref=i)
                    for i, record in enumerate(evidence, len(events) + 1)]
        self.co.admit(evidence + controls)

    def publish(self, tx, **kwargs):
        db = self.ledger.db
        def state():
            return (self.co.tip, self.co.epoch, db.total_changes, db.in_transaction,
                    tuple(db.execute('SELECT * FROM events ORDER BY n')))
        before = state()
        answer = tx.publish(**kwargs)
        self.assertEqual(state(), before)
        if answer.status != 'PUBLISHED':
            self.assertIsNone(answer.published)
        return answer

    def open_negative(self, **limits):
        tx = self.co._begin_checked_nonderived('ancestor(c,a)', 'negative', Budget(**limits))
        self.assertEqual(tx.run(), 'NONDERIVED')
        return tx

    def test_legacy_and_positive_paths_do_not_call_negative_checker(self):
        ordinary = self.co.begin('ancestor(c,a)', 'legacy')
        with patch.object(CHECK, '_validate_nonderivation') as called:
            positive = self.co._begin_checked_nonderived('ancestor(a,c)', 'positive')
            self.assertEqual(ordinary.run(), 'NONDERIVED')
            before = ordinary.meter.used.copy()
            old = self.publish(ordinary)
            self.assertEqual((old.status, old.reason, dict(old.used)),
                             ('NONDERIVED', 'saturated', before))
            self.assertEqual(positive.run(), 'VERIFIED')
            self.assertEqual(self.publish(positive).status, 'PUBLISHED')
            called.assert_not_called()

    def test_independent_checker_and_competing_admission_under_same_lock(self):
        original = CHECK._validate_nonderivation

        def checked(facts, rules, goal, cut, tick):
            self.assertTrue(self.co._lock.locked())
            self.assertEqual((goal, facts, len(rules)), (80, frozenset({1, 10}), 576))
            self.assertEqual((rules[0], rules[-1]), ((64, (0,)), (127, (63, 127))))
            with self.assertRaises(ConcurrentUse):
                self.admit('c,a')
            return original(facts, rules, goal, cut, tick)

        with patch.object(CHECK, '_validate_nonderivation', side_effect=checked) as called:
            out = self.publish(self.open_negative())
        self.assertEqual((out.status, out.reason, out.tip, out.epoch),
                         ('NONDERIVED', 'checked negative cut', self.co.tip, self.co.epoch))
        called.assert_called_once()

    def test_budget_includes_conversion_and_complete_checker(self):
        exact = self.open_negative()
        used_before = exact.meter.used.copy()
        high = self.publish(exact)
        self.assertEqual(high.status, 'NONDERIVED')
        used = dict(high.used)
        prep = 2 + 4 * 8 + 4 * 2 + 4 * 576 + 64
        self.assertEqual(used['rule_visits'], used_before['rule_visits'] + prep + 721)
        self.assertEqual(used['proof_checks'], used_before['proof_checks'] + 1)
        self.assertEqual(used['workspace_bytes'], used_before['workspace_bytes'] + 8 * prep)
        boundary = self.open_negative(rule_visits=used['rule_visits'])
        self.assertEqual(self.publish(boundary).status, 'NONDERIVED')
        low = self.open_negative(rule_visits=used['rule_visits'] - 1)
        self.assertEqual(self.publish(low).status, 'UNKNOWN')
        self.assertEqual(low.meter.used['rule_visits'], used['rule_visits'] - 1)

    def test_refused_preparation_and_invalid_cut_do_not_publish(self):
        with patch.object(CHECK, '_validate_nonderivation') as called:
            tight = self.open_negative(workspace_bytes=2)
            before = tight.meter.used.copy()
            self.assertEqual(self.publish(tight).reason, 'budget workspace_bytes')
            called.assert_not_called()
        self.assertGreater(tight.meter.used['rule_visits'], before['rule_visits'])
        self.assertEqual(tight.meter.used['proof_checks'], before['proof_checks'])
        old = CHECK._validate_nonderivation

        def missing_member(facts, rules, goal, cut, tick):
            self.assertIn(16, cut)  # parent(c,a) is required to block the direct original rule
            return old(facts, rules, goal, cut - {16}, tick)

        with patch.object(CHECK, '_validate_nonderivation', side_effect=missing_member):
            view = self.open_negative()
            before = view.meter.used['rule_visits']
            out = self.publish(view)
        self.assertEqual((out.status, out.reason), ('UNKNOWN', 'recheck failed'))
        self.assertGreater(dict(out.used)['rule_visits'], before)

    def test_stale_restore_restart_and_cancellation_are_not_negative_success(self):
        with patch.object(CHECK, '_validate_nonderivation') as called:
            restored = self.open_negative()
            self.co.restored(self.co.tip)
            latest = self.open_negative()
            restart = self.open_negative()
            cancelled = self.open_negative()
            cancelled.cancel()
            self.admit('c,a')
            self.assertEqual(self.publish(restored).status, 'STALE')
            self.assertEqual(self.publish(latest).status, 'STALE')
            self.assertEqual(self.publish(restart, policy='restart').status, 'PUBLISHED')
            self.assertEqual(self.publish(cancelled).status, 'CANCELLED')
            called.assert_not_called()

    def test_first_core_only_load_precedes_snapshot_meter_and_lock(self):
        imports = []
        real_import = builtins.__import__

        def guard(name, *args, **kwargs):
            if name == 'reproduction' or name.startswith('reproduction.'):
                self.fail('core-only path reached a reproduction dependency')
            if name == CHECKER:
                imports.append(self.co._lock.locked())
                self.assertFalse(self.co._lock.locked())
                current.assert_not_called()
                meter_ctor.assert_not_called()
            return real_import(name, *args, **kwargs)

        package = sys.modules['logistream.core']
        with patch.dict(sys.modules), patch.object(package, '_horn_original_evidence', CHECK):
            for name in tuple(sys.modules):
                if name == CHECKER or name == 'reproduction' or name.startswith('reproduction.'):
                    del sys.modules[name]
            with patch.object(builtins, '__import__', side_effect=guard):
                with (patch.object(self.co, 'current', wraps=self.co.current) as current,
                      patch.object(RT, 'Meter', wraps=RT.Meter) as meter_ctor):
                    tx = self.open_negative()
                    self.assertEqual(imports, [False])
                    current.assert_called_once()
                    meter_ctor.assert_called_once()
                self.assertIsNot(sys.modules[CHECKER], CHECK)
                self.assertEqual(self.publish(tx).reason, 'checked negative cut')
                self.assertEqual(imports, [False])

    def test_unavailable_optional_checker_does_not_start_transaction(self):
        before = self.co.tip, self.co.epoch, self.ledger.db.total_changes
        with patch.dict(sys.modules, {CHECKER: None}):
            with (patch.object(self.co, '_enter') as lock,
                  patch.object(self.co, 'current') as snapshot,
                  patch.object(RT, 'Meter') as meter):
                with self.assertRaisesRegex(RT._NegativeCheckerUnavailable, 'unavailable'):
                    self.co._begin_checked_nonderived('ancestor(c,a)', 'missing')
                lock.assert_not_called()
                snapshot.assert_not_called()
                meter.assert_not_called()
            legacy = self.co.begin('ancestor(c,a)', 'legacy')
            self.assertEqual(legacy.run(), 'NONDERIVED')
            self.assertEqual(self.publish(legacy).reason, 'saturated')
        self.assertEqual((self.co.tip, self.co.epoch, self.ledger.db.total_changes), before)
