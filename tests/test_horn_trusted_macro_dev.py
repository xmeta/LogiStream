from dataclasses import replace
import unittest
from unittest.mock import patch
from reproduction import horn_trusted_macro_dev as d
from reproduction.horn_original_check import check_original
from reproduction.horn_budget_solver import Query
R=((2,(0,)),(3,(2,)),(4,(0,)),(5,(0,)))
q=d.Spec("v1",R,frozenset({0}),3)
b=replace(q,premises=frozenset({1}))
proof=(0,1)
rows=(
 ("declared",q,q,5,("VERIFIED",5),1),
 ("ambient-only",b,b,5,("INVALID",3),1),
 ("other-goal",q,replace(q,goal=2),5,("INVALID",0),0),
 ("same-id-new-body",replace(q,rules=(R[0],(3,(0,)),*R[2:])),q,5,("INVALID",0),0),
 ("unused-order",replace(q,rules=(*R[:2],R[3],R[2])),q,5,("INVALID",0),0),
 ("cap-four",q,q,4,("UNKNOWN",4),1),
)

class TrustedMacroContractTests(unittest.TestCase):
    def _control(self, index):
        _, want, offered, cap, expected, calls = rows[index]
        with patch.object(d, "check_original", wraps=check_original) as check:
            self.assertEqual(d.verify(want, offered, proof, cap), expected)
            self.assertEqual(check.call_count, calls)
            if calls:
                check.assert_called_once_with(Query(want.premises, want.rules, want.goal), True, proof, cap)

    def test_declared(self):
        self._control(0)

    def test_ambient_only(self):
        self.assertEqual(check_original(Query(frozenset({0, 1}), R, 3), True, proof, 5), ("VERIFIED", 5))
        self._control(1)

    def test_other_goal(self):
        self._control(2)
        with patch.object(d, "check_original", wraps=check_original) as check:
            self.assertEqual(d.verify(q, replace(q, goal=3.0), proof, 5), ("INVALID", 0))
            self.assertEqual(d.verify(q, q, (False, 1), 5), ("INVALID", 0))
            check.assert_not_called()

    def test_same_id_new_body(self):
        self._control(3)

    def test_unused_order(self):
        self._control(4)

    def test_cap_four(self):
        self._control(5)
