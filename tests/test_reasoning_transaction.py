"""Negative and positive tests for the #56 reasoning transaction (docs/phase6-transaction.md)."""
from pathlib import Path
import sqlite3
import tempfile
import unittest

from logistream.core.ledger import GENESIS, Answer, Ledger, Record
from logistream.core import reasoning_transaction as RT
from logistream.core.reasoning_transaction import Budget, BudgetExhausted, ConcurrentUse, Coordinator


def chain(*pairs):
    """parent(x,y) reports followed by their admissions."""
    reports = [Record(f'parent({x},{y})', 'sensor', k + 1) for k, (x, y) in enumerate(pairs)]
    admits = [Record(r.raw, 'operator', 100 + k, 'ADMIT', k + 1) for k, r in enumerate(reports)]
    return reports, admits


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / 'h.sqlite'
        self.ledger = Ledger(self.file)
        self.addCleanup(self.ledger.close)
        reports, admits = chain(('a', 'b'), ('b', 'c'))
        tip = self.ledger.append(GENESIS, reports + admits)
        self.co = Coordinator(self.ledger, tip)

    def rows(self):
        con = sqlite3.connect(self.file)
        try:
            return con.execute('SELECT * FROM events ORDER BY n').fetchall()
        finally:
            con.close()

    def authoritative(self):
        return self.rows(), self.co.tip, self.co.epoch


class TestPositive(Base):
    def test_publish_verified_without_writing(self):
        before = self.authoritative()
        tx = self.co.begin('ancestor(a,c)', 'req-1')
        self.assertEqual(tx.run(), 'VERIFIED')
        out = tx.publish()
        self.assertEqual(out.status, 'PUBLISHED')
        self.assertEqual((out.published.tip, out.published.epoch), (self.co.tip, self.co.epoch))
        self.assertEqual(out.published.request_id, 'req-1')
        snap, tip, _ = self.co.current()
        self.assertTrue(out.published.answer.recheck(snap, tip, 'ancestor(a,c)'))
        self.assertEqual(self.authoritative(), before)     # publication is not admission

    def test_nonderived_needs_saturation(self):
        tx = self.co.begin('ancestor(c,a)', 'req-2')
        tx.run()
        out = tx.publish()
        self.assertEqual(out.status, 'NONDERIVED')
        self.assertEqual((out.tip, out.epoch), (self.co.tip, self.co.epoch))

    def test_request_and_version_are_read_only(self):
        tx = self.co.begin('ancestor(a,c)', 'fixed')
        for name in ('text', 'query', 'request_id', 'snapshot', 'tip', 'epoch', 'state'):
            with self.subTest(name=name), self.assertRaises(AttributeError):
                setattr(tx, name, getattr(tx, name))
        self.assertEqual(tx.run(), 'VERIFIED')
        self.assertEqual(tx.publish().published.request_id, 'fixed')

    def test_negative_restart_preserves_request(self):
        tx = self.co.begin('ancestor(c,a)', 'negative')
        self.assertEqual(tx.run(), 'NONDERIVED')
        self.co.admit([Record('parent(c,d)', 'sensor', 9)])
        before = self.authoritative()
        out = tx.publish(policy='restart')
        self.assertEqual((out.status, out.request_id), ('NONDERIVED', 'negative'))
        self.assertEqual((out.tip, out.epoch), (self.co.tip, self.co.epoch))
        self.assertEqual(tx.text, 'ancestor(c,a)')
        self.assertEqual(self.authoritative(), before)

    def test_admission_is_separate_and_advances_epoch(self):
        tip0, e0 = self.co.tip, self.co.epoch
        reports, _ = chain(('c', 'd'))
        tip1 = self.co.admit(reports)
        self.assertNotEqual(tip1, tip0)
        self.assertEqual(self.co.epoch, e0 + 1)


class TestStale(Base):
    def test_revision_after_begin_is_stale(self):
        tx = self.co.begin('ancestor(a,c)', 'req-s')
        tx.run()
        self.co.admit([Record('parent(c,d)', 'sensor', 9)])
        before = self.authoritative()
        out = tx.publish()
        self.assertEqual(out.status, 'STALE')
        self.assertIsNone(out.published)
        self.assertEqual(self.authoritative(), before)

    def test_old_checked_answer_not_current(self):
        tx = self.co.begin('ancestor(a,c)', 'req-o')
        tx.run()
        ans = tx._workspace['answer']
        old_snap, old_tip = tx.snapshot, tx.tip
        self.assertTrue(ans.recheck(old_snap, old_tip, 'ancestor(a,c)'))   # valid for its version
        self.co.admit([Record('parent(c,d)', 'sensor', 9)])
        snap, tip, _ = self.co.current()
        self.assertFalse(ans.recheck(snap, tip, 'ancestor(a,c)'))            # never for the current one
        self.assertEqual(tx.publish().status, 'STALE')

    def test_retraction_makes_old_proof_unpublishable(self):
        tx = self.co.begin('ancestor(a,c)', 'req-r')
        tx.run()
        self.co.admit([Record('parent(b,c)', 'operator', 200, 'RETRACT', 2)])
        out = tx.publish(policy='restart')
        self.assertEqual(out.status, 'NONDERIVED')        # rerun on the current snapshot
        self.assertEqual((out.tip, out.epoch), (self.co.tip, self.co.epoch))

    def test_restart_charges_the_same_budget(self):
        tx = self.co.begin('ancestor(a,c)', 'req-b', Budget(rule_visits=200))
        tx.run()
        first = tx.meter.used['rule_visits']
        self.co.admit([Record('parent(c,d)', 'sensor', 9)])
        out = tx.publish(policy='restart')
        self.assertEqual(out.status, 'PUBLISHED')
        self.assertGreater(dict(out.used)['rule_visits'], first)

    def test_restart_exhausts_budget(self):
        probe = self.co.begin('ancestor(a,c)', 'probe')
        probe.run()
        tx = self.co.begin('ancestor(a,c)', 'req-x', Budget(rule_visits=probe.meter.used['rule_visits']))
        tx.run()                                   # first run fits exactly; nothing left for a restart
        self.co.admit([Record('parent(c,d)', 'sensor', 9)])
        before = self.authoritative()
        out = tx.publish(policy='restart')
        self.assertEqual(out.status, 'UNKNOWN')
        self.assertEqual((out.tip, out.epoch), (self.co.tip, self.co.epoch))
        self.assertEqual(self.authoritative(), before)

    def test_aba_restored_pin_is_stale(self):
        tx = self.co.begin('ancestor(a,c)', 'req-aba')
        tx.run()
        old_tip, saved = self.co.tip, self.rows()
        self.co.admit([Record('parent(c,d)', 'sensor', 9)])            # A -> B
        con = sqlite3.connect(self.file)                                # external restore B -> A
        with con:
            con.execute('DELETE FROM events WHERE n > ?', (len(saved),))
        con.close()
        with self.assertRaises(ValueError):
            self.co.current()                                           # the pin B no longer matches
        self.co.restored(old_tip)
        self.assertEqual((tx.tip, self.rows()), (self.co.tip, saved))   # tip and rows equal again
        out = tx.publish()
        self.assertEqual(out.status, 'STALE')                           # the epoch is not
        self.assertEqual(out.epoch, self.co.epoch)

    def test_interleaved_transactions(self):
        """Deterministic interleaving: T1 begins, T2 admits, T1 publishes stale, T3 publishes."""
        t1 = self.co.begin('ancestor(a,c)', 't1')
        t1.run()
        self.co.admit([Record('parent(c,d)', 'sensor', 9)])
        t3 = self.co.begin('ancestor(a,c)', 't3')
        t3.run()
        self.assertEqual(t1.publish().status, 'STALE')
        self.assertEqual(t3.publish().status, 'PUBLISHED')


class TestFailures(Base):
    def test_budget_counters(self):
        for k in RT.COUNTERS:
            with self.subTest(k):
                tx = self.co.begin('ancestor(a,c)', f'b-{k}', Budget(**{k: 0}))
                before = self.authoritative()
                with self.assertRaises(BudgetExhausted) as cm:
                    tx.run(loops=int(k == 'loop_steps'))
                self.assertIn(k, str(cm.exception).split('|'))
                self.assertEqual(tx.publish().status, 'UNKNOWN')
                self.assertEqual(self.authoritative(), before)

    def test_all_binding_limits_named(self):
        tx = self.co.begin('ancestor(a,c)', 'b-both', Budget(rule_visits=2, proof_checks=0))
        with self.assertRaises(BudgetExhausted) as cm:
            tx.run()
        self.assertTrue({'rule_visits', 'proof_checks'} <= set(str(cm.exception).split('|')))

    def test_depth_truncation_named(self):
        tx = self.co.begin('ancestor(a,c)', 'b-depth', Budget(proof_checks=2, depth=1))
        with self.assertRaises(BudgetExhausted) as cm:
            tx.run()
        self.assertIn('depth', str(cm.exception).split('|'))

    def test_exhausted_rerun_drops_previous_answer(self):
        tx = self.co.begin('ancestor(a,c)', 'b-rerun', Budget(loop_steps=1))
        self.assertEqual(tx.run(loops=1), 'VERIFIED')
        with self.assertRaises(BudgetExhausted):
            tx.run(loops=1)
        self.assertEqual(tx.workspace(), {})
        self.assertEqual(tx.publish().status, 'UNKNOWN')          # never the earlier answer

    def test_depth_is_a_maximum(self):
        m = RT.Meter(Budget(depth=3))
        m.charge('depth', 2)
        m.charge('depth', 3)
        self.assertEqual(m.used['depth'], 3)
        with self.assertRaises(BudgetExhausted):
            m.charge('depth', 4)

    def test_invalid_inputs_capture_nothing(self):
        before = self.authoritative()
        for text, rid in (('ancestor(a,z)', 'ok'), ('parent(a,b)', 'ok'), ('ancestor(a,c)', ''),
                          ('ancestor(a,c)', 'bad id!'), ('ancestor(a,c)', 7)):
            with self.subTest(text=text, rid=rid), self.assertRaises(ValueError):
                self.co.begin(text, rid)
        with self.assertRaises(ValueError):
            Budget(rule_visits=-1)
        with self.assertRaises(ValueError):
            Coordinator(self.ledger, '0' * 64)
        self.assertEqual(self.authoritative(), before)

    def test_cancel(self):
        tx = self.co.begin('ancestor(a,c)', 'c1')
        tx.run()
        tx.cancel()
        self.assertEqual(tx.publish().status, 'CANCELLED')
        with self.assertRaises(RuntimeError):
            tx.run()

    def test_cancel_is_terminal(self):
        tx = self.co.begin('ancestor(c,a)', 'stop')
        before = self.authoritative()
        tx.cancel()
        tx.cancel()
        self.assertEqual(tx.publish(policy='restart').status, 'CANCELLED')
        self.assertEqual(tx.state, 'CANCELLED')
        self.assertEqual(tx.workspace(), {})
        self.assertEqual(self.authoritative(), before)

    def test_publish_twice_refused(self):
        tx = self.co.begin('ancestor(a,c)', 'p2')
        tx.run()
        tx.publish()
        with self.assertRaises(RuntimeError):
            tx.publish()

    def test_failure_mid_publish_leaves_state(self):
        for point in ('checked-version', 'rechecked'):
            with self.subTest(point):
                tx = self.co.begin('ancestor(a,c)', f'h-{point}')
                tx.run()
                before = self.authoritative()

                def boom(p, point=point):
                    if p == point:
                        raise OSError('injected')
                with self.assertRaises(OSError):
                    tx.publish(_hook=boom)
                self.assertEqual(self.authoritative(), before)
                self.assertFalse(self.co._lock.locked())
                self.assertEqual(tx.state, 'OPEN')                    # not marked done
                self.assertEqual(tx.publish().status, 'PUBLISHED')    # a later call can still publish

    def test_partial_admission_rolls_back(self):
        before = self.authoritative()
        bad = [Record('parent(c,d)', 'sensor', 9), Record('parent(z,z)', 'sensor', 10)]
        with self.assertRaises(ValueError):
            self.co.admit(bad)
        self.assertEqual(self.authoritative(), before)

    def test_concurrent_publish_refused(self):
        tx = self.co.begin('ancestor(a,c)', 'cc')
        tx.run()
        other = self.co.begin('ancestor(a,b)', 'cc2')
        other.run()

        def nested(p):
            if p == 'checked-version':
                with self.assertRaises(ConcurrentUse):
                    other.publish()
                with self.assertRaises(ConcurrentUse):
                    self.co.admit([Record('parent(c,d)', 'sensor', 9)])
        self.assertEqual(tx.publish(_hook=nested).status, 'PUBLISHED')
        self.assertEqual(other.publish().status, 'PUBLISHED')

    def test_forged_proof_rejected(self):
        tx = self.co.begin('ancestor(a,c)', 'forge')
        tx.run()
        ans = tx._workspace['answer']
        forged = Answer('VERIFIED', ans.tip, ans.identity, ans.query, ans.proof[:-1] or ((('x',), -1, ()),),
                        0, 0, 1)
        tx._workspace['answer'] = forged
        before = self.authoritative()
        out = tx.publish()
        self.assertEqual(out.status, 'UNKNOWN')
        self.assertEqual(out.reason, 'recheck failed')
        self.assertEqual(self.authoritative(), before)

    def test_no_mutable_alias(self):
        tx = self.co.begin('ancestor(a,c)', 'alias', Budget(loop_steps=4))
        tx.run(rank=lambda rule: 0, loops=2)
        view = tx.workspace()
        view['answer'] = None
        view['scores'].append('evil')
        self.assertIsNotNone(tx._workspace['answer'])
        self.assertEqual(tx._workspace['scores'], ['ranked'])
        with self.assertRaises(AttributeError):
            tx.snapshot.facts.add(('parent', 'c', 'a'))     # frozenset
        with self.assertRaises(Exception):
            tx.snapshot.version = 99                         # frozen snapshot
        out = tx.publish()
        with self.assertRaises(Exception):
            out.published.tip = 'x'


if __name__ == '__main__':
    unittest.main()
