from dataclasses import replace
from datetime import date
from logistream.core import gkr as g,gkr_replay as r
from reproduction.amc_finite_alias_map_dev import verify
from reproduction.amc_alias_chain_dev import verify_chain
import unittest

class HopBoundary(unittest.TestCase):
    def make(self):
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
        n=tuple(("y"+str(i),"x"+str(i)) for i in range(4))
        final=tuple(replace(x,rid="y"+str(i),target="y1") if type(x) is g.Retraction
                    else replace(x,rid="y"+str(i)) for i,x in enumerate(alias))
        return source,pin,m,n,alias,final,q

    def test_valid_independent_order_and_withdrawn_dissent(self):
        s,p,m,n,a,f,q=self.make()
        before=tuple(s.log)
        result=verify_chain(s,p,m,n,tuple(reversed(a)),tuple(reversed(f)),q)
        self.assertEqual(result[0],"BOTH_HOPS_VERIFIED")
        self.assertIn("contra-copy",result[1][1].reason)
        self.assertEqual(tuple(s.log),before)

    def test_endpoints_alone_hide_incorrect_intermediate_withdrawal(self):
        s,p,m,n,a,f,q=self.make()
        endpoint=tuple((y,dict(m)[x]) for y,x in n)
        self.assertEqual(verify(s,p,endpoint,f,q)[0],"READY")
        wrong=(*a[:-1],replace(a[-1],target="x2"))
        self.assertEqual(verify_chain(s,p,m,n,wrong,f,q)[0],"FIRST_HOP_REJECTED")

    def test_second_hop_wrong_target_or_collapsed_dissent_and_unknown_mapping(self):
        s,p,m,n,a,f,q=self.make()
        self.assertEqual(verify_chain(s,p,m,n,a,(*f[:-1],replace(f[-1],target="y2")),q)[0],
                         "SECOND_HOP_REJECTED")
        self.assertEqual(verify_chain(s,p,m,n,a,(f[0],f[1],f[3]),q)[0],"SECOND_HOP_REJECTED")
        self.assertEqual(verify_chain(s,p,m,None,a,f,q),("UNKNOWN_CONTRACT",()))
