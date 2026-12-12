import unittest
from itertools import product
from logistream.core.hourglass_core import *
from logistream.experiments.hourglass_experiment import generate,oracle,run_batch,retained,WORKLOADS

class TestHourglass(unittest.TestCase):
    def test_associativity(self):
        for a,b,c in product(range(4),repeat=3):
            x,y,z=(Summary(1,v,v) for v in (a,b,c))
            self.assertEqual(x.then(y).then(z),x.then(y.then(z)))
    def test_prefix(self):
        a,_=generate(1,'bursty',64); b,_=generate(2,'uniform',32)
        for mode in ('direct','fixed','semantic'):
            x,y=Hourglass(mode),Hourglass(mode)
            for t in a:
                self.assertEqual(x.feed(t),y.feed(t))
                self.assertEqual((x.upper,x.pending,x.clock,x.oldest,vars(x.parser)),(y.upper,y.pending,y.clock,y.oldest,vars(y.parser)))
            snapshot=dict(x.upper); pending=dict(x.pending)
            for t in b: y.feed(t)
            self.assertEqual(x.upper,snapshot); self.assertEqual(x.pending,pending)
    def test_no_commit_before_end(self):
        p=Parser(); h=Hourglass('direct')
        for t in [START,3,5,PAD]:
            self.assertIsNone(p.feed(t)); self.assertIsNone(h.feed(t)); self.assertEqual(h.upper,{})
        self.assertEqual(p.feed(END),('set',3,5)); h.feed(END); self.assertEqual(h.upper[3],Summary(1,5,5))
    def test_bad_frame(self):
        for seq in ([BARRIER,START,64],[START,0,255],[START,0,1,BARRIER],[START,0,1]+[PAD]*33):
            h=Hourglass('direct')
            with self.assertRaises(ValueError):
                for t in seq: h.feed(t)
            self.assertEqual(h.upper,{})
    def test_capacity_age(self):
        for cap in (1,2,16):
            for age in (1,5,128):
                tokens,_=generate(2,'uniform',64); expected=oracle(tokens)
                for mode in ('direct','fixed','semantic'):
                    for merge in (True,False):
                        h=Hourglass(mode,cap=cap,age=age,merge=merge)
                        got=[r for t in tokens if (r:=h.feed(t)) is not None]
                        self.assertEqual(got,expected); self.assertLessEqual(h.max_pending,cap); self.assertLessEqual(h.max_lag,age)
    def test_history_collision(self):
        a=[1,2,3]; b=[2,1,3]
        def summary(v): return Summary(len(v),sum(v),v[-1])
        self.assertEqual(summary(a),summary(b)); self.assertNotEqual(a[0],b[0])
    def test_memory_no_stale(self):
        for w in WORKLOADS:
            t,e=generate(7,w,64); truth=dict(e)
            for b in (8,16,32,64,128):
                for m in ('raw_suffix','event_suffix','lru','static_table'):
                    self.assertTrue(all(truth[k]==v for k,v in retained(t,e,b,m).items()))
                if b>=64: self.assertEqual(retained(t,e,b,'static_table'),truth)
    def test_duplicate_aggregation(self):
        h=Hourglass('semantic',cap=1,age=128)
        for v in (1,2,3):
            for t in (START,0,v,END): h.feed(t)
        self.assertEqual(h.feed(BARRIER),{0:Summary(3,6,3)}); self.assertEqual(h.records,1)
if __name__=='__main__': unittest.main()
