"""Real SQLite (fresh fixture DBs only) and independently stated expectations."""
from dataclasses import replace
from datetime import date
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from logistream.core import gkr
from logistream.core.ledger import GENESIS, Ledger, Record
from reproduction import parent_temporal_commit_dev as dev

MON, TUE, WED = (date(2026, 12, d) for d in (14, 15, 16))
Q = gkr.Query("a", "parent_b", MON, WED, gkr.Context("UTC"))
ATOM = "parent(a,b)"
ROWS = (
    Record(ATOM, "report", 7), Record(ATOM, "operator", 9, "ADMIT", 1),
    Record(ATOM, "operator", 9, "RETRACT", 1), Record(ATOM, "operator", 9, "ADMIT", 1),
)
SIDE = (dev.Annotation(WED, MON, "first-source", "Reported"),
        dev.Annotation(WED, None, "cancel-source", "Reported"),
        dev.Annotation(WED, MON, "new-source", "Observed"))


def build(path, split, *, owner="left", annotations=SIDE):
    writer = dev.NewFixture(path, owner)
    try:
        if split:
            middle = writer.append(writer.initial, ROWS[:2], annotations[:1])
            return writer.append(middle, ROWS[2:], annotations[1:]), middle
        return writer.append(writer.initial, ROWS, annotations), None
    finally:
        writer.close()


def inspect(path, statement):
    with sqlite3.connect(path.as_uri()+"?mode=ro", uri=True) as connection:
        values = connection.execute(statement).fetchall()
    connection.close()
    return values


class TemporalCommitTests(unittest.TestCase):
    def test_real_history_boundaries_and_pristine_raw_bytes(self):
        with TemporaryDirectory() as d:
            a, b, expected, expected_one = (Path(d)/name for name in (
                "a.db", "b.db", "ordinary.db", "ordinary-one.db"))
            batch, _ = build(a, False)
            split, middle = build(b, True)
            reference = Ledger(expected)
            try:
                tip2 = reference.append(GENESIS, ROWS[:2])
                tip4 = reference.append(tip2, ROWS[2:])
                self.assertEqual(tip4, batch.raw_tip)
                self.assertEqual(tip4, split.raw_tip)
                self.assertEqual(tip2, middle.raw_tip)
            finally:
                reference.close()
            ref_one = Ledger(expected_one)
            try:
                self.assertEqual(ref_one.append(GENESIS,ROWS), tip4)
                # The pre-existing read can return logical row 2 even when it
                # was never a commit in this file's own writer history.
                self.assertEqual(ref_one.read(tip4, version=2)[2], tip2)
            finally:
                ref_one.close()
            raw = "SELECT n,payload,digest FROM events ORDER BY n"
            self.assertEqual(inspect(expected,raw), inspect(expected_one,raw))
            self.assertEqual(inspect(expected,raw), inspect(a,raw))
            self.assertEqual(inspect(expected,raw), inspect(b,raw))
            self.assertNotEqual(batch.commit_tip, split.commit_tip)
            self.assertEqual(inspect(a,"SELECT n FROM dev_commit"),[(4,)])
            self.assertEqual(inspect(b,"SELECT n FROM dev_commit"),[(2,),(4,)])
            self.assertIsNone(dev.reopen(a,batch,2,Q))
            self.assertIsNone(dev.reopen(b,split,3,Q))
            self.assertIsNone(dev.reopen(b,middle,2,Q))  # An old whole-file pin is stale.
            self.assertIsNone(dev.reopen(a,split,4,Q))
            self.assertIsNone(dev.reopen(b,batch,4,Q))
            old=dev.reopen(b,split,2,Q)
            now=dev.reopen(b,split,4,Q)
            self.assertEqual(now,dev.reopen(a,batch,4,Q))
            for native, positive, item, _ in (old,now):
                self.assertEqual((native, positive, item.status, item.value),
                                 ("VERIFIED",True,"VALUE",True))
            self.assertEqual((old[2].deps,old[2].trust,old[3]),
                             (("raw1-admit2",),"Reported",
                              (("raw1-admit2","first-source","Reported"),)))
            self.assertEqual((now[2].deps,now[2].trust,now[3]),
                             (("retract-3","raw1-admit4"),"Reported",
                              (("retract-3","cancel-source","Reported"),
                               ("raw1-admit4","new-source","Observed"))))
            self.assertIsNone(dev.reopen(expected,split,4,Q))  # Real Ledger alone insufficient.

    def test_faults_roll_back_all_three_tables_before_commit(self):
        for point in ("raw","annotations","marker"):
            with self.subTest(point=point), TemporaryDirectory() as d:
                path=Path(d)/"rollback.db"
                writer=dev.NewFixture(path,"left")
                self.addCleanup(writer.close)
                middle=writer.append(writer.initial, ROWS[:2],SIDE[:1])
                found=dev.reopen(path,middle,2,Q)
                with self.assertRaises(InterruptedError):
                    writer.append(middle,ROWS[2:],SIDE[1:],interrupt=point)
                self.assertEqual(inspect(path,"SELECT n FROM events"),[(1,),(2,)])
                self.assertEqual(inspect(path,"SELECT n FROM dev_annotation"),[(2,)])
                self.assertEqual(inspect(path,"SELECT n FROM dev_commit"),[(2,)])
                self.assertEqual(dev.reopen(path,middle,2,Q),found)
                self.assertIsNone(dev.reopen(path,middle,4,Q))
                committed=writer.append(middle,ROWS[2:],SIDE[1:])
                self.assertIsNone(dev.reopen(path,middle,2,Q))
                self.assertEqual(dev.reopen(path,committed,4,Q)[2].value,True)

    def test_bad_real_transition_refuses_both_writers(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"special.db"; q=Path(d)/"plain.db"
            special=dev.NewFixture(p,"left"); plain=Ledger(q)
            try:
                bad=(ROWS[0],replace(ROWS[1],ref=2))
                for append in (lambda: special.append(special.initial,bad,SIDE[:1]),
                               lambda: plain.append(GENESIS,bad)):
                    with self.assertRaisesRegex(ValueError,"missing original"):
                        append()
                for path in (p,q):
                    self.assertEqual(inspect(path,"SELECT * FROM events"),[])
                self.assertEqual(inspect(p,"SELECT * FROM dev_annotation"),[])
                self.assertEqual(inspect(p,"SELECT * FROM dev_commit"),[])
            finally:
                special.close(); plain.close()

    def test_wrong_owner_missing_files_and_corruption_are_not_answers(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"other.db"
            anchor,_=build(p,True)
            q=Path(d)/"owner.db"
            genuine,_=build(q,True,owner="right")
            self.assertEqual(anchor.raw_tip,genuine.raw_tip)
            self.assertIsNone(dev.reopen(q,anchor,4,Q))
            absent=Path(d)/"absent.db"
            self.assertIsNone(dev.reopen(absent,anchor,4,Q))
            self.assertFalse(absent.exists())
            for i,sql in enumerate((
                "DELETE FROM dev_annotation WHERE n=4",
                "UPDATE dev_annotation SET evidence='replacement' WHERE n=4",
                "DELETE FROM dev_commit WHERE n=4",
                "UPDATE dev_commit SET raw_tip='replacement' WHERE n=4",
                "UPDATE events SET payload='{}' WHERE n=4",
                "INSERT INTO events SELECT 5,payload,digest FROM events WHERE n=4",
            )):
                with self.subTest(sql=sql):
                    fresh=Path(d)/("case"+str(i))
                    pin,_=build(fresh,True)
                    db=sqlite3.connect(fresh)
                    try:
                        with db: db.execute(sql)
                    finally:
                        db.close()
                    self.assertIsNone(dev.reopen(fresh,pin,2,Q))
                    self.assertIsNone(dev.reopen(fresh,pin,4,Q))

    def test_trusted_annotation_is_not_inferred_from_raw(self):
        with TemporaryDirectory() as d:
            a,b=(Path(d)/name for name in ("a.db","b.db"))
            anchor,_=build(a,True)
            altered = (*SIDE[:-1], replace(SIDE[-1], valid=TUE))
            different,_=build(b,True,annotations=altered)
            self.assertEqual(anchor.raw_tip,different.raw_tip)
            self.assertNotEqual(anchor.commit_tip,different.commit_tip)
            self.assertIsNone(dev.reopen(b,anchor,4,Q))
            status,positive,gkr_result,_=dev.reopen(b,different,4,Q)
            self.assertEqual((status,positive,gkr_result.status),("VERIFIED",False,"UNKNOWN"))

    def test_knowledge_day_is_not_a_physical_commit_cut(self):
        annotations = (replace(SIDE[0],known=MON), *SIDE[1:])
        old_query = replace(Q,t_known=MON)
        with TemporaryDirectory() as d:
            for split in (False,True):
                with self.subTest(split=split):
                    path=Path(d)/("two.db" if split else "one.db")
                    pin,_=build(path,split,annotations=annotations)
                    historical=dev.reopen(path,pin,4,old_query)
                    current=dev.reopen(path,pin,4,Q)
                    for answer in (historical,current):
                        self.assertEqual(answer.native_status,"VERIFIED")
                        self.assertIs(answer.native_and_temporal_yes,True)
                        self.assertIs(answer.temporal_result.value,True)
                    self.assertEqual(historical.temporal_inputs,
                                     (("raw1-admit2","first-source","Reported"),))
                    self.assertEqual(current.temporal_inputs,
                                     (("retract-3","cancel-source","Reported"),
                                      ("raw1-admit4","new-source","Observed")))
                    past_cut=dev.reopen(path,pin,2,old_query)
                    if split:
                        self.assertEqual(past_cut.temporal_inputs,historical.temporal_inputs)
                    else:
                        self.assertIsNone(past_cut)  # Older knowledge was available at cut4 only.

    def test_blank_fixture_labels_are_rejected_without_editing_history(self):
        with TemporaryDirectory() as d:
            path=Path(d)/"fresh.db"
            with self.assertRaisesRegex(ValueError,"owner"):
                dev.NewFixture(path," ")
            self.assertFalse(path.exists())
            writer=dev.NewFixture(path,"left")
            try:
                middle=writer.append(writer.initial,ROWS[:2],SIDE[:1])
                with self.assertRaisesRegex(ValueError,"annotation profile"):
                    writer.append(middle,ROWS[2:],(SIDE[1],replace(SIDE[2],evidence=" ")))
                self.assertEqual(inspect(path,"SELECT n FROM dev_commit ORDER BY n"),[(2,)])
                self.assertIsNone(dev.reopen(path,replace(middle,owner=" "),2,Q))
                self.assertIs(dev.reopen(path,middle,2,Q).native_and_temporal_yes,True)
            finally:
                writer.close()
