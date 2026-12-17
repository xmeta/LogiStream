from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import sqlite3

from logistream.core.ledger import GENESIS, Ledger, Record, solve
from reproduction import hme_two_store_dev as dev


F, R = "forward", "reverse"
A, Z = "parent(a,b)", "parent(b,a)"
ROWS = (Record(A, "forward", 1), Record(A, "gate", 2, "ADMIT", 1),
        Record(Z, "reverse", 3), Record(Z, "gate", 4, "ADMIT", 3),
        Record(A, "gate", 5, "RETRACT", 1), Record(A, "gate", 6, "ADMIT", 1))


class TwoStoreTest(TestCase):
    def check(self, router, tip, role, used, *, allowed=True, budget=2):
        snap, _, raw_tip = router.ledger.read(tip)
        query, supports = {"forward": ("ancestor(a,b)", (1,)),
                           "reverse": ("ancestor(b,a)", (3,))}[role]
        exact = solve(snap, raw_tip, query)
        if exact.status == "VERIFIED":
            self.assertTrue(exact.recheck(snap, raw_tip, query))
        else:
            supports = ()
        expected = ((exact.status, used, supports) if allowed and budget
                    else ("UNKNOWN", False, ()))
        self.assertEqual(router.read(tip, router.key(tip, role), allowed=allowed, budget=budget),
                         expected)

    def replay(self, router, tip, role, first, last):
        key = router.key(tip, role)
        for n in range(first, last+1):
            self.assertEqual(router.deliver(tip, key, router.shard(role), n, ROWS[n-1]), "applied")

    def test_real_stores_role_remap_and_missing_updates(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = Ledger(root / "source.sqlite")
            router = dev.TwoStore(ledger, root / "derived")
            try:
                with patch.object(dev, "write_target", wraps=dev.write_target) as write:
                    tip = ledger.append(GENESIS, ROWS[:4])
                    keys = [router.key(tip, r) for r in (F,R)]
                    self.assertEqual(keys[0].arguments, keys[1].arguments)
                    self.assertNotEqual(keys[0].role, keys[1].role)
                    left, right = [root/"derived"/name for name in ("left.sqlite","right.sqlite")]
                    self.assertFalse(left.samefile(right))
                    self.check(router, tip, F, False)
                    self.check(router, tip, R, False)
                    self.replay(router, tip, F, 1, 4)
                    self.check(router, tip, F, True)
                    self.check(router, tip, R, False)
                    self.replay(router, tip, R, 1, 4)
                    self.check(router, tip, R, True)
                    self.assertEqual([c.args[0].role for c in write.call_args_list], [F,R])

                router.switch()
                self.assertEqual((router.shard(F),router.shard(R)),(1,0))
                self.assertEqual(router.read(tip, keys[0], allowed=True, budget=2),
                                 ("UNKNOWN",False,()))
                self.assertEqual(router.deliver(tip, keys[0], 1, 1, ROWS[0]), "rejected")
                new = router.key(tip, F)
                self.assertEqual(router.deliver(tip, new, 0, 1, ROWS[0]), "rejected")
                self.assertEqual(router.deliver(tip, new, 1, 2, ROWS[1]), "gap")
                self.check(router, tip, F, False)
                self.check(router, tip, R, False)
                self.replay(router, tip, F, 1, 4)
                self.check(router, tip, F, True)
                self.check(router, tip, R, False)
                self.replay(router, tip, R, 1, 4)
                self.check(router, tip, R, True)
                for path, expected in ((left, [(1,F,4,tip,"[1]"),(2,R,4,tip,"[3]")]),
                                       (right,[(1,R,4,tip,"[3]"),(2,F,4,tip,"[1]")])):
                    db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
                    try:
                        self.assertEqual(db.execute("SELECT * FROM projection ORDER BY generation").fetchall(),
                                         expected)
                    finally:
                        db.close()

                tip5=ledger.append(tip, ROWS[4:5])
                self.check(router, tip5, F, False)  # only exact replay proves the withdrawal
                same=ledger.append(tip5,ROWS[5:])
                self.check(router, same, F, False)  # same True and same support, stale position
                self.assertEqual(router.deliver(same, router.key(same,F),1,6,ROWS[5]),"gap")
                self.replay(router,same,F,5,5)
                self.check(router,same,F,False)
                self.replay(router,same,F,6,6)
                self.check(router,same,F,True)
                self.check(router,same,F,False,allowed=False)
                self.check(router,same,F,False,budget=0)
                self.check(router,same,F,False,budget=1)
                self.check(router,same,R,False)
                self.replay(router,same,R,5,6)
                self.check(router,same,R,True)
            finally:
                router.close()
                ledger.close()

    def test_single_direction_is_not_just_a_different_label(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); l=Ledger(root/"source.sqlite")
            router=dev.TwoStore(l,root/"derived")
            try:
                tip=l.append(GENESIS,ROWS[:2]); self.replay(router,tip,F,1,2)
                self.check(router,tip,F,True)
                self.check(router,tip,R,False)
                tip=l.append(tip,ROWS[2:4])
                self.check(router,tip,R,False)  # reverse DB still empty; exact now positive
                self.replay(router,tip,R,1,4); self.check(router,tip,R,True)
            finally:
                router.close();l.close()

    def test_permission_budget_and_candidate_consumption(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp); ledger=Ledger(p/"source.sqlite")
            router=dev.TwoStore(ledger,p/"derived")
            try:
                tip=ledger.append(GENESIS,ROWS[:4]); self.replay(router,tip,F,1,4)
                key=router.key(tip,F)
                actual=[[],[],[]]
                for conn,bucket in zip((ledger.db,*router.db),actual):
                    conn.set_trace_callback(bucket.append)
                for allowed,budget in ((False,2),(1,2),(True,0),(True,True)):
                    with self.subTest(allowed=allowed,budget=budget):
                        for bucket in actual: bucket.clear()
                        self.assertEqual(router.read(tip,key,allowed=allowed,budget=budget),
                                         ("UNKNOWN",False,()))
                        self.assertEqual(actual,[[],[],[]])
                for bucket in actual: bucket.clear()
                self.assertEqual(router.read(tip,key,allowed=True,budget=1),("VERIFIED",False,(1,)))
                self.assertTrue(any(x.lstrip().upper().startswith("SELECT") for x in actual[0]))
                self.assertEqual(actual[1:], [[],[]])
                for bucket in actual: bucket.clear()
                real=router._candidate
                retrieved=[]
                def spy(*args):
                    value=real(*args)
                    retrieved.append(value)
                    return value
                with patch.object(router,"_candidate",side_effect=spy):
                    result=router.read(tip,key,allowed=True,budget=2)
                self.assertEqual(result,("VERIFIED",True,(1,)))
                self.assertEqual(len(retrieved),1)
                self.assertIs(result[2],retrieved[0])
                self.assertTrue(any(x.lstrip().upper().startswith("SELECT") for x in actual[0]))
                self.assertTrue(any(x.lstrip().upper().startswith("SELECT") for x in actual[1]))
                self.assertEqual(actual[2],[])
                # A plausible plan is not evidence of a consumed candidate.
                with patch.object(router,"_candidate",return_value=None), patch.object(
                    dev,"read_plan",return_value=("E","exact")
                ):
                    self.assertEqual(router.read(tip,key,allowed=True,budget=2),
                                     ("VERIFIED",False,(1,)))
            finally:
                router.close();ledger.close()

    def test_same_position_foreign_tip_and_inexact_support_types(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp); left=Ledger(p/"a.sqlite"); right=Ledger(p/"b.sqlite")
            a=dev.TwoStore(left,p/"a-derived"); b=dev.TwoStore(right,p/"b-derived")
            try:
                base=ROWS[:2]
                foreign=(replace(base[0],source="other-origin"),base[1])
                at=left.append(GENESIS,base); bt=right.append(GENESIS,foreign)
                self.assertNotEqual(at,bt)
                self.replay(a,at,F,1,2)
                ak=a.key(at,F); bk=b.key(bt,F)
                for n,r in enumerate(foreign,1):
                    self.assertEqual(b.deliver(bt,bk,0,n,r),"applied")
                foreign_row=b.db[0].execute("SELECT * FROM projection").fetchone()
                self.assertEqual(foreign_row,(1,F,2,bt,"[1]"))
                self.assertEqual(a.read(at,ak,allowed=True,budget=2),("VERIFIED",True,(1,)))
                with a.db[0]:
                    a.db[0].execute("INSERT OR REPLACE INTO projection VALUES (?,?,?,?,?)",foreign_row)
                self.assertEqual(a.read(at,ak,allowed=True,budget=2),("VERIFIED",False,(1,)))
                extended=left.append(at,ROWS[2:3]); newer=a.key(extended,F)
                self.assertEqual(a.deliver(extended,newer,0,3,ROWS[2]),"rejected")
                self.assertEqual(a.db[0].execute("SELECT * FROM projection").fetchone(),foreign_row)
                for kind in ("[true]","[1.0]","[1,1]"):
                    with self.subTest(kind=kind):
                        with a.db[0]:
                            a.db[0].execute("UPDATE projection SET raw_prefix=?,supports=?",(extended,kind))
                            a.db[0].execute("UPDATE projection SET position=3")
                        self.assertEqual(a.read(extended,newer,allowed=True,budget=2),
                                         ("VERIFIED",False,(1,)))
                        self.assertEqual(a.deliver(extended,newer,0,3,ROWS[2]),"rejected")
            finally:
                a.close();b.close();left.close();right.close()

    def test_nested_corrupt_candidate_falls_back_and_does_not_advance(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp); ledger=Ledger(p/"source.sqlite"); router=dev.TwoStore(ledger,p/"derived")
            try:
                tip=ledger.append(GENESIS,ROWS[:2]); self.replay(router,tip,F,1,2)
                key=router.key(tip,F)
                db=router.db[0]
                saved=db.execute("SELECT * FROM projection").fetchone()
                for encoded in ("["*1100+"1"+"]"*1100, "[[1]]", "[001]", "[3]", "[1,1]"):
                    with self.subTest(encoded=encoded[:15]):
                        with db:db.execute("UPDATE projection SET supports=?",(encoded,))
                        self.assertEqual(router.read(tip,key,allowed=True,budget=2),
                                         ("VERIFIED",False,(1,)))
                        self.assertEqual(router.deliver(tip,key,0,2,ROWS[1]),"rejected")
                        self.assertEqual(db.execute("SELECT position,raw_prefix FROM projection").fetchone(),
                                         (2,tip))
                with db:db.execute("INSERT OR REPLACE INTO projection VALUES (?,?,?,?,?)",saved)
                self.assertEqual(router.read(tip,key,allowed=True,budget=2),("VERIFIED",True,(1,)))
                self.assertEqual(router.deliver(tip,key,0,2,ROWS[1]),"duplicate")
                self.assertEqual(router._supports("[]",2),())
                self.assertEqual(router._supports("[1, 2, 12]",12),(1,2,12))
                # Isolate only the adapter's JSON module reference; the
                # Ledger's standard-library decoder still executes unchanged.
                dummy = SimpleNamespace(dumps=dev.json.dumps,
                                        loads=lambda _: self.fail("generic candidate decoder called"))
                with patch.object(dev, "json", dummy):
                    self.assertEqual(router.read(tip,key,allowed=True,budget=2),
                                     ("VERIFIED",True,(1,)))
                    with db:db.execute("UPDATE projection SET supports=?",("[[1]]",))
                    self.assertEqual(router.read(tip,key,allowed=True,budget=2),
                                     ("VERIFIED",False,(1,)))
                    self.assertEqual(router.deliver(tip,key,0,2,ROWS[1]),"rejected")
            finally:
                router.close();ledger.close()

    def test_out_of_profile_two_hop_is_not_a_supported_route(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp); ledger=Ledger(p/"source.sqlite"); router=dev.TwoStore(ledger,p/"derived")
            try:
                ac, cb = "parent(a,c)", "parent(c,b)"
                rows = (Record(ac,"first",1), Record(ac,"gate",2,"ADMIT",1),
                        Record(cb,"second",3), Record(cb,"gate",4,"ADMIT",3))
                tip=ledger.append(GENESIS,rows)
                snap, _, checked_tip=ledger.read(tip)
                exact=solve(snap,checked_tip,"ancestor(a,b)")
                self.assertEqual(exact.status,"VERIFIED")
                self.assertTrue(exact.recheck(snap,checked_tip,"ancestor(a,b)"))
                key=router.key(tip,F)
                self.assertEqual(router.deliver(tip,key,0,1,rows[0]),"rejected")
                self.assertEqual(router.read(tip,key,allowed=True,budget=2),
                                 ("UNKNOWN",False,()))
                self.assertIsNone(router.db[0].execute("SELECT * FROM projection").fetchone())
            finally:
                router.close();ledger.close()
