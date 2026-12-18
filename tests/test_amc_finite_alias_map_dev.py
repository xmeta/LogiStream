from dataclasses import replace
from datetime import date
from logistream.core import gkr as g,gkr_replay as r
from reproduction.amc_finite_alias_map_dev import verify
import unittest


class FiniteAliasMapTests(unittest.TestCase):
    def test_fixed_alias_map(self):
        d,e=date(2026,1,1),date(2026,1,2)
        F=g.Fact("kept","synthetic",d,"UTC","same-source","Observed","response_b","NO_RESPONSE",d,None,"DynamicObservation")
        G=replace(F,rid="contra",value="UNOBSERVED",status="Unknown")
        H=replace(G,rid="contra-copy")
        W=g.Retraction("withdraw","synthetic",e,"UTC","same-source","Observed","contra")
        raw=(F,G,H,W)
        source=g.Store()
        for row in raw:source.append(row)
        pin=r.pin(source)
        q=tuple(g.Query("synthetic","response_b",d,t,g.Context("UTC")) for t in (d,e))
        m=(("x0","kept"),("x1","contra"),("x2","contra-copy"),("x3","withdraw"))
        alias=(replace(F,rid="x0"),replace(G,rid="x1"),replace(H,rid="x2"),replace(W,rid="x3",target="x1"))
        positive=verify(source,pin,m,alias,q)
        assert positive[0]=="READY" and positive[1][1].status=="UNKNOWN" and "contra-copy" in positive[1][1].reason
        negative=verify(source,pin,m,(alias[0],alias[1],alias[-1]),q)
        assert negative==("ORIGINAL",positive[1])
        wrong=verify(source,pin,m,(*alias[:-1],replace(alias[-1],target="x2")),q)
        assert wrong==negative
        collapsed=g.Store()
        for row in (F,G,W):collapsed.append(row)
        assert g.evaluate(collapsed,q[1],20).status=="VALUE"
        assert verify(source,pin,None,alias,q)==("UNKNOWN",())
        assert verify(None,pin,m,alias,q)==("UNKNOWN",())
        assert verify(source,r.pin(collapsed),m,alias,q)==("UNKNOWN",())
        assert tuple(source.log)==raw
