from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core import amc
from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import Outcome, SnapshotStore, admit, raw
from reproduction.amc_closure_publication_dev import execute, expect, finish, prepare


def seed(store, support=1):
    reports = (raw(("a","b"), t=7), raw(("a","b"),t=8))
    return store.append(GENESIS, reports + (admit(("a","b"),support,t=9),))


def budget(n):
    return amc.Budget(n, 1, 1)


class ClosurePublication(TestCase):
    def test_fresh_rebind_not_old_resumed_or_historical(self):
        with TemporaryDirectory() as d, closing(SnapshotStore(Path(d)/"main.sqlite")) as s:
            tip = seed(s)
            old_expected = expect(s,tip,budget(3),1)
            old = prepare(s,old_expected)
            self.assertEqual(s.stage(old.name,tip,1).status,"STAGED")
            before = s.current()
            # Actual existing API resumes prior stage even under a now-zero native cap.
            self.assertEqual(s.stage(old.name,tip,0).detail,"resumed")
            low_expected = expect(s,tip,budget(1),1)
            lower = prepare(s,low_expected)
            self.assertNotEqual(old.name,lower.name)
            self.assertEqual(lower.body,old.body)
            with patch.object(SnapshotStore,"stage",side_effect=AssertionError("reused old stage")):
                self.assertEqual(execute(s,low_expected,lower),("BLOCKED",None))
            self.assertEqual(s.current(),before)
            self.assertEqual(s.db.execute("SELECT count(*) FROM staged").fetchone(),(1,))
            new_expected = expect(s,tip,budget(2),1)
            allowed = prepare(s,new_expected)
            with patch.object(SnapshotStore,"publish",side_effect=AssertionError("old publish")):
                for current in (low_expected,new_expected):
                    self.assertEqual(finish(s,current,old),("UNBOUND",None))
                    self.assertEqual(execute(s,current,old),("UNBOUND",None))
            self.assertEqual(s.current(),before)
            self.assertNotEqual(allowed.name,old.name)
            self.assertEqual(allowed.body,old.body)
            status, committed = execute(s,new_expected,allowed)
            self.assertEqual(status,"COMMITTED")
            self.assertEqual((committed.candidate.digest(),committed.spent),
                             (allowed.job.candidate.digest(),amc.Usage(2,0,1)))
            pointer = s.current()
            self.assertEqual(pointer[1],before[1]+1)
            self.assertEqual(s.answer(pointer[0],"ancestor(a,b)",tip).detail,"1")
            self.assertEqual(s.publish(allowed.name,tip).detail,"already published")
            with patch.object(SnapshotStore,"publish",side_effect=AssertionError("historical reuse")):
                self.assertEqual(finish(s,new_expected,allowed),("HISTORICAL",None))
                self.assertEqual(finish(s,old_expected,old),("UNBOUND",None))
            self.assertEqual(s.current(),pointer)

    def test_same_job_name_different_support_rejected_before_publish(self):
        with TemporaryDirectory() as d, closing(SnapshotStore(Path(d)/"a.sqlite")) as a, \
             closing(SnapshotStore(Path(d)/"b.sqlite")) as b:
            at,bt = seed(a,1),seed(b,2)
            ea,eb = expect(a,at,budget(2),1),expect(b,bt,budget(2),1)
            expected,actual = prepare(a,ea),prepare(b,eb)
            self.assertEqual(expected.job.base.watermark,actual.job.base.watermark)
            self.assertNotEqual(expected.body,actual.body)
            self.assertEqual((expected.job.candidate.items[0].sources,
                              actual.job.candidate.items[0].sources),(("rid:1",),("rid:2",)))
            self.assertEqual(b.stage(expected.name,bt,1).status,"STAGED")
            before = b.current()
            with patch.object(SnapshotStore,"publish",side_effect=AssertionError("wrong-body publish")):
                self.assertEqual(finish(b,eb,expected),("UNBOUND",None))
            self.assertEqual(b.current(),before)
            self.assertEqual(b.db.execute("SELECT count(*) FROM snapshots").fetchone(),(0,))
            # New fully matching contract still publishes the same atom but support 2.
            self.assertEqual(execute(b,eb,actual)[0],"COMMITTED")
            self.assertEqual(b.answer(b.current()[0],"ancestor(a,b)",bt).detail,"2")
            self.assertEqual(execute(a,ea,expected)[0],"COMMITTED")
            self.assertEqual(a.answer(a.current()[0],"ancestor(a,b)",at).detail,"1")

    def test_native_cap_independent_of_amc_spend(self):
        with TemporaryDirectory() as d, closing(SnapshotStore(Path(d)/"main.sqlite")) as s:
            tip = seed(s)
            ez,eo = expect(s,tip,budget(2),0),expect(s,tip,budget(2),1)
            zero,one = prepare(s,ez),prepare(s,eo)
            self.assertEqual(execute(s,ez,one),("UNBOUND",None))
            self.assertEqual(zero.job,one.job)
            self.assertNotEqual(zero.name,one.name)
            before = s.current()
            self.assertEqual(execute(s,ez,zero),("UNKNOWN",None))
            self.assertEqual(s.db.execute("SELECT count(*) FROM staged").fetchone(),(0,))
            self.assertEqual(s.current(),before)
            self.assertEqual(execute(s,eo,one)[0],"COMMITTED")

    def test_matched_identity_without_matching_body_or_committed_row_is_not_evidence(self):
        with TemporaryDirectory() as d, closing(SnapshotStore(Path(d)/"a.sqlite")) as a, \
             closing(SnapshotStore(Path(d)/"b.sqlite")) as b:
            at,bt = seed(a,1),seed(b,2)
            ea,eb = expect(a,at,budget(3),1),expect(b,bt,budget(3),1)
            own,foreign = prepare(a,ea),prepare(b,eb)
            ok_stage = a.stage(own.name,at,1)
            alien_stage = b.stage(foreign.name,bt,1)
            self.assertEqual(alien_stage.status,"STAGED")
            alien_manifest = b.db.execute("SELECT manifest FROM staged WHERE job=?",
                                          (foreign.name,)).fetchone()[0]
            import json
            alien_bytes = b._body(json.loads(alien_manifest)["body"])
            self.assertNotEqual(alien_bytes, own.body)
            before = a.current()
            # Model a bad body observation without writing either source or file.
            with patch.object(SnapshotStore,"_body",return_value=alien_bytes), \
                 patch.object(SnapshotStore,"publish",side_effect=AssertionError("body not checked")):
                self.assertEqual(finish(a,ea,own),("UNBOUND",None))
            # An apparent acknowledgement is not itself a committed readback.
            with patch.object(SnapshotStore,"publish",return_value=Outcome("COMMITTED","",ok_stage.snapshot)), \
                 patch.object(amc.Job,"commit",side_effect=AssertionError("no committed row")):
                self.assertEqual(finish(a,ea,own),("UNBOUND",None))
            self.assertEqual(a.current(),before)
            self.assertEqual(a.db.execute("SELECT count(*) FROM snapshots").fetchone(),(0,))
            self.assertEqual(finish(a,ea,own)[0],"COMMITTED")

    def test_current_three_allows_true_resumed_three_only_when_explicit(self):
        with TemporaryDirectory() as d, closing(SnapshotStore(Path(d)/"a.sqlite")) as s:
            tip = seed(s)
            three = expect(s,tip,budget(3),1)
            old = prepare(s,three)
            self.assertEqual(s.stage(old.name,tip,1).status,"STAGED")
            one = expect(s,tip,budget(1),1)
            self.assertEqual(execute(s,one,prepare(s,one)),("BLOCKED",None))
            self.assertEqual(finish(s,None,old),("UNBOUND",None))
            self.assertEqual(finish(s,one,old),("UNBOUND",None))
            # No selection-generation token: a controller that selects exactly
            # three again is indistinguishable from the untouched contract.
            self.assertEqual(expect(s,tip,budget(3),1),three)
            self.assertEqual(finish(s,three,old)[0],"COMMITTED")
