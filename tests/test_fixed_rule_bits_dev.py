"""Hand-fixed synthetic integer payloads; no measured workload."""
import unittest

from reproduction.fixed_rule_bits_dev import encode, decode


class FixedRuleBitsTests(unittest.TestCase):
    def test_exact_payload_and_reconstruction(self):
        for values,tag,c,bits in (
            ((0,1,2),0,None,"0111"),
            ((0,1,2),1,1,"1010111"),
            ((0,1,2,9),0,None,"01110001100"),
            ((0,1,2,9),1,1,"10101111"),
            ((0,1,2,3),0,None,"01111"),
            ((0,1,2,3),1,1,"10101110001101"),
        ):
            with self.subTest(values=values,tag=tag):
                self.assertEqual(encode(values,tag,c),bits)
                self.assertEqual(decode(bits,len(values),tag),(values,c))

    def test_signed_extremes_and_complete_payload(self):
        values = (-16,16,-16,16)
        for tag,c in ((0,None),(1,-2),(1,2)):
            bits = encode(values,tag,c)
            self.assertLessEqual(len(bits),64)
            self.assertEqual(decode(bits,4,tag),(values,c))
        fixed = "10101110001101"
        for length in range(len(fixed)):
            with self.subTest(length=length),self.assertRaises(ValueError):
                decode(fixed[:length],4,1)
        for modified in (fixed+"0",fixed+"1",fixed+"x","0"+fixed[1:],"0"*65):
            with self.subTest(modified=modified),self.assertRaises(ValueError):
                decode(modified,4,1)

    def test_invalid_shape_types_and_range(self):
        for values,tag,c in (
            ((0,1),0,None), ((0,1,2,3,4),0,None), ((0,1,True),0,None),
            ((0,1,2.0),0,None), ((0,1,17),0,None), ((0,1,-17),0,None),
            ((0,1,2),True,None), ((0,1,2),0,0), ((0,1,2),1,None),
            ((0,1,2),1,3), ((0,1,2),1,False), ((0,1,2),2,None),
        ):
            with self.subTest(values=values,tag=tag,c=c),self.assertRaises(ValueError):
                encode(values,tag,c)
        for bits,n,tag in (("0111",True,0),("0111",3,False),
                           ("0111",2,0),(b"0111",3,0),("000000001",3,0)):
            with self.subTest(bits=bits,n=n,tag=tag),self.assertRaises(ValueError):
                decode(bits,n,tag)
