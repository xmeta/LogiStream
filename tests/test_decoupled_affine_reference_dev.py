"""Synthetic exact scalar-gate reference checks for #57."""
from fractions import Fraction as F
import random
import unittest

import numpy as np

from logistream.core.transition_core import replay
from reproduction.decoupled_affine_reference_dev import apply, compose, event


def direct(state, k, v, a, e, w):
    return tuple(tuple(a*row[j] - e*sum(r*t for r,t in zip(row,k))*k[j] + w*yi*k[j]
                       for j in range(len(k))) for row,yi in zip(state,v))


def norm2(state):
    return sum(t*t for row in state for t in row)


def panel():
    rng = random.Random(57)
    grid = (F(-1), F(-1,2), F(0), F(1,2), F(1), F(2))
    gates = (F(0), F(1,2), F(1))
    for i in range(36):
        d, n = 1+i%4, 1+(i//4)%3
        s = tuple(tuple(rng.choice(grid) for _ in range(d)) for _ in range(n))
        rows = []
        for j in range(3):
            k = tuple(rng.choice(grid) for _ in range(d))
            v = tuple(rng.choice(grid) for _ in range(n))
            a = rng.choice(gates)
            k2 = sum(x*x for x in k)
            e = F(0) if not k2 else a if k2<=2 else a/k2
            if i < 12:
                e = F(0) if k2>2 else a  # tied dyadic replay comparator
            w = e if i < 12 else rng.choice((F(0),F(1,2),F(1),F(2)))
            rows.append((k,v,a,e,w))
        yield s, rows, i < 12


class DecoupledAffineReferenceTests(unittest.TestCase):
    def test_independent_oracle_order_and_norm_bound(self):
        for s, rows, _ in panel():
            actual, wanted = s, s
            summaries = [event(*r) for r in rows]
            for (k,v,a,e,w), summary in zip(rows,summaries):
                prev = actual
                actual = apply(summary,prev)
                wanted = direct(wanted,k,v,a,e,w)
                self.assertEqual(actual,wanted)
                pure = apply(event(k,v,a,e,0),prev)
                self.assertLessEqual(norm2(pure),a*a*norm2(prev))
                # ||S'|| <= sqrt(A)+sqrt(B), exact squared comparison:
                # if norm2(S')>A+B, square only the positive difference.
                A = a*a*norm2(prev)
                B = w*w*sum(x*x for x in v)*sum(x*x for x in k)
                self.assertLessEqual(max(F(0),norm2(actual)-A-B)**2,4*A*B)
            x,y,z = summaries
            left = compose(compose(x,y),z)
            self.assertEqual(left,compose(x,compose(y,z)))
            self.assertEqual(apply(left,s),wanted)

    def test_tied_dyadic_replay(self):
        for s, rows, tied in panel():
            if not tied:
                continue
            actual = s
            for row in rows:
                actual = apply(event(*row),actual)
            arr = lambda xs: np.array(xs,dtype=np.float64)
            k,v,a,b = map(arr,zip(*[r[:4] for r in rows]))
            np.testing.assert_array_equal(replay(k,v,a,b,arr(s)),arr(actual))

    def test_independent_reset_order_and_gate_boundary(self):
        reset = event((1,),(5,),0,0,1)
        reflect = event((1,),(0,),1,2,0)
        self.assertEqual(apply(reset,((2,),)),((F(5),),))
        self.assertEqual(apply(reset,((8,),)),((F(5),),))
        self.assertEqual(apply(reflect,((3,),)),((F(-3),),))
        self.assertNotEqual(apply(compose(reset,reflect),((0,),)),
                            apply(compose(reflect,reset),((0,),)))
        self.assertEqual(apply(event((0,),(9,),F(1,2),100,8),((4,),)),((F(2),),))
        self.assertEqual(apply(event((2,),(0,),1,F(1,2),0),((3,),)),((F(-3),),))

    def test_write_only_nonbounded_state(self):
        state = ((F(0),),)
        summary = event((1,),(1,),1,0,1)
        for _ in range(32):
            state = apply(summary,state)
        self.assertEqual(state,((F(32),),))

    def test_invalid_scalar_vector_state_and_composition(self):
        bad = [
            ((2,),(1,),1,1,0), ((1,),(1,),-1,0,0),
            ((1,),(1,),1,-1,0), ((1,),(1,),1,0,-1),
            ((float("nan"),),(1,),1,0,0), ((1,),(1,),1,0,float("inf")),
            ((1,),(1,),True,0,0), ((),(1,),1,0,0),
            ((1,2,3,4,5),(1,),1,0,0), ((1,),(),1,0,0),
        ]
        for args in bad:
            with self.subTest(args=args), self.assertRaises(ValueError):
                event(*args)
        x = event((1,2),(1,),1,0,0)
        y = event((1,),(1,),1,0,0)
        for s in (((1,),), ((1,2),(3,)), ((1,2),(3,4))):
            with self.subTest(s=s), self.assertRaises(ValueError):
                apply(x,s)
        with self.assertRaises(ValueError):
            compose(x,y)
