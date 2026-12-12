import unittest, itertools
from logistream.core.semantic_core import *

class Tests(unittest.TestCase):
    def test_alias(self):
        self.assertEqual(canonical('la .alice. prami la .bob.'), canonical('la .bob. se prami la .alice.'))
        self.assertNotEqual(canonical('prami(alice,bob)'),canonical('prami(bob,alice)'))
    def test_prefix(self):
        prefix='ADD parent(a,b)\nADD parent(b,'
        def trace(text):
            c=Compiler(); return [(c.feed(x),c.snapshot.identity,c.buf,c.dropping) for x in text]
        base=trace(prefix)
        for suffix in ['c)\n','a)\n','INVALID\n','x'*500+'\n','']:
            self.assertEqual(trace(prefix+suffix)[:len(prefix)],base)
    def test_overflow_and_invalid(self):
        c=Compiler(limit=20)
        for frame in ['x'*50+'ADD parent(a,b)\n','ADD parent(a)\n','DEL parent(a,b)\n','ADD unknown(a,b)\n']:
            old=c.snapshot
            for ch in frame: result=c.feed(ch)
            self.assertEqual(result[0],'REJECT'); self.assertEqual(c.snapshot,old)
        for ch in 'ADD parent(a,b)\n': result=c.feed(ch)
        self.assertEqual(result[0],'COMMIT')
    def test_exhaustive_graphs(self):
        domain=('a','b','c'); edges=list(itertools.product(domain,repeat=2)); rules=ancestor_rules(domain)
        for mask in range(1<<len(edges)):
            facts=frozenset(('parent',a,b) for i,(a,b) in enumerate(edges) if mask>>i&1)
            snap=Snapshot(mask,facts,rules); nodes,seen=derive(snap)
            # Independent graph reachability (positive path, not reflexive zero-length).
            for a in domain:
                todo=[y for p,x,y in facts if x==a]; reachable=set()
                while todo:
                    b=todo.pop()
                    if b not in reachable:
                        reachable.add(b); todo.extend(y for p,x,y in facts if x==b)
                for b in domain:
                    q=('ancestor',a,b)
                    self.assertEqual(q in seen,b in reachable)
                    if q in seen: self.assertTrue(verify(snap,snap.identity,q,nodes[:seen[q]+1]))
                    else: self.assertFalse(verify(snap,snap.identity,q,((q,-1,()),)))
    def test_revision_and_forgery(self):
        c=Compiler(ancestor_rules(('a','b','c')))
        for ch in 'ADD parent(a,b)\nADD parent(b,c)\n': c.feed(ch)
        old=c.snapshot; q=('ancestor','a','c'); nodes,seen=derive(old); proof=nodes[:seen[q]+1]
        self.assertTrue(verify(old,old.identity,q,proof))
        self.assertFalse(verify(old,old.identity,q,((q,-1,()),)))
        last=proof[-1]
        for bad in [(q,999,()),(q,last[1],(len(proof)-1,)),(q,last[1],()),(q,True,()),(q,last[1],(-1,)),(('ancestor','c','a'),last[1],last[2])]:
            self.assertFalse(verify(old,old.identity,q,proof[:-1]+(bad,)))
        self.assertFalse(verify(old,old.identity,q,proof,max_nodes=1))
        for ch in 'DEL parent(b,c)\n': c.feed(ch)
        self.assertFalse(verify(c.snapshot,old.identity,q,proof))
        self.assertFalse(verify(c.snapshot,c.snapshot.identity,q,proof))
        self.assertNotIn(q,derive(c.snapshot)[1])
        self.assertTrue(verify(old,old.identity,q,proof))
    def test_immutable_rules_and_budget(self):
        a=('likes','a','b'); b=('likes','b','c')
        with self.assertRaises(ValueError): Snapshot(1,frozenset({a}),([b,(a,)],))
        with self.assertRaises(ValueError): Snapshot(1,frozenset({a}),((b,[a]),))
        s=Snapshot(1,frozenset({a}),((b,(a,)),))
        self.assertEqual(s.identity,s.identity)
        self.assertFalse(verify(s,s.identity,a,((a,-1,()),),max_nodes=True))
        self.assertFalse(verify(s,s.identity,a,((a,-1,()),),max_nodes=0))
    def test_same_version_content(self):
        a=Snapshot(1,frozenset({('parent','a','b')}),()); b=Snapshot(1,frozenset({('parent','b','a')}),())
        self.assertNotEqual(a.identity,b.identity)

if __name__=='__main__': unittest.main()
