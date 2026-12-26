"""Pinned two-exception semantic control; no rewrite or authority change."""
from dataclasses import replace
from datetime import date
from logistream.core import gkr as g, gkr_replay as replay
import unittest

def day(n): return date(2026,1,n)

def fixture():
    return (
        g.Rule("r","*",day(1),"UTC","utc_rule","Observed","age","completed_years",1,day(1)),
        g.Fact("b","p",day(1),"UTC","birth_source","Observed","birth_date",date(2000,1,1),date(2000,1,1)),
        g.RuleException("x0","p",day(2),"UTC","observation_0","Observed","age",26,day(4),day(7)),
        g.RuleException("x1","p",day(3),"UTC","observation_1","Observed","age",26,day(5),day(8)),
        g.Retraction("w","p",day(6),"UTC","withdrawal","Observed","x1"),
    )
def store(rows):
    s=g.Store()
    for row in rows:
        s.append(row)
    return s
def query(v,k):
    return g.Query("p","age",day(v),day(k),g.Context("UTC"))
def key(result):
    assert result.kind=="Derived" and result.assumptions==()
    return [result.status,result.value,result.reason,list(result.deps),list(result.rule),result.trust]

GRID=[[4,2,16],[5,2,16],[7,2,16],[8,2,16],[4,5,16],[5,5,16],[7,5,16],[8,5,16],[4,6,16],[5,6,16],[7,6,16],[8,6,16],[5,5,2],[5,5,3],[5,6,3],[5,6,4]]
EXPECTED=[[["VALUE",26,"",["r","x0"],["r",1],"Inferred"],2],[["VALUE",26,"",["r","x0"],["r",1],"Inferred"],2],[["VALUE",26,"",["r","b"],["r",1],"Inferred"],3],[["VALUE",26,"",["r","b"],["r",1],"Inferred"],3],[["VALUE",26,"",["r","x0"],["r",1],"Inferred"],3],[["UNKNOWN",None,"overlapping exceptions: x0, x1",["r"],["r",1],"Unknown"],3],[["VALUE",26,"",["r","x1"],["r",1],"Inferred"],3],[["VALUE",26,"",["r","b"],["r",1],"Inferred"],4],[["VALUE",26,"",["r","x0"],["r",1],"Inferred"],3],[["VALUE",26,"",["r","w","x0"],["r",1],"Inferred"],4],[["VALUE",26,"",["r","w","b"],["r",1],"Inferred"],5],[["VALUE",26,"",["r","b"],["r",1],"Inferred"],4],[["UNKNOWN",None,"budget exhausted",["r"],["r",1],"Unknown"],None],[["UNKNOWN",None,"overlapping exceptions: x0, x1",["r"],["r",1],"Unknown"],3],[["UNKNOWN",None,"budget exhausted",["r"],["r",1],"Unknown"],None],[["VALUE",26,"",["r","w","x0"],["r",1],"Inferred"],4]]

class TwoExceptionCoverage(unittest.TestCase):
    def test_actual_12_plus_4_pinned_results_and_minimum_caps(self):
        s=store(fixture())
        pin=replay.pin(s)
        for (v,k,cap),(wanted,min_cap) in zip(GRID,EXPECTED,strict=True):
            with self.subTest(v=v,k=k,cap=cap):
                q=query(v,k)
                ticket=replay.bind(s,pin,q,cap)
                self.assertIsNotNone(ticket)
                self.assertEqual(ticket.version,"gkr-replay/1")
                self.assertEqual(key(replay.replay(s,pin,q,cap,ticket)),wanted)
                self.assertEqual(ticket.inputs,tuple((i,s._ids[i].evidence,s._ids[i].status) for i in wanted[3]))
                if min_cap is not None:
                    observations=[key(replay.bind(s,pin,q,b).result) for b in range(min_cap+1)]
                    self.assertEqual(observations[-1],wanted)
                    self.assertNotIn(wanted,observations[:-1])

    def test_collapse_and_same_valued_retarget_change_fidelity(self):
        rows=fixture()
        s=store(rows)
        p=replay.pin(s)
        def result(owner,at):
            return replay.bind(owner,replay.pin(owner),at,16)
        collapsed=store((rows[0],rows[1],replace(rows[2],valid_to=day(8))))
        q=query(5,5)
        conflict=result(s,q)
        candidate=result(collapsed,q)
        self.assertEqual((conflict.result.status,conflict.result.reason),("UNKNOWN","overlapping exceptions: x0, x1"))
        self.assertEqual((candidate.result.status,candidate.result.value),("VALUE",26))
        self.assertIsNone(replay.replay(s,p,q,16,replace(candidate,snapshot=p)))
        wrong=store((*rows[:-1],replace(rows[-1],target="x0")))
        q=query(5,6)
        a,b=result(s,q),result(wrong,q)
        self.assertEqual((a.result.value,b.result.value),(26,26))
        self.assertEqual((a.result.deps,b.result.deps),(("r","w","x0"),("r","w","x1")))
        self.assertNotEqual(a.inputs,b.inputs)
        self.assertIsNone(replay.replay(s,p,q,16,replace(b,snapshot=p)))
        self.assertIsNone(replay.bind(wrong,p,q,16))
        self.assertEqual(tuple(s.log),rows)

    def test_semantic_unknown_is_not_budget_unknown(self):
        s=store(fixture())
        p=replay.pin(s)
        q=query(5,5)
        a,b=(replay.bind(s,p,q,c) for c in (2,3))
        self.assertEqual(a.result.status,b.result.status)
        self.assertEqual((a.result.reason,b.result.reason),("budget exhausted","overlapping exceptions: x0, x1"))
        self.assertIsNone(replay.replay(s,p,q,3,replace(a,budget=3)))
