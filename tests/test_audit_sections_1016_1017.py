import unittest
from decimal import Decimal
from pathlib import Path
from reproduction import audit_sections_1016_1017 as a

class Audit(unittest.TestCase):
    def test_archive(self):
        cells, maxima=a.audit(Path("."))
        self.assertEqual(len(cells),200)
        self.assertEqual(len({(n,c) for n,c,_ in cells}),200)
        self.assertNotIn(1283,{n for n,_,_ in cells})
        self.assertEqual([str(x) for x in maxima],["0.020482487188140067","0.09970420499674952"])

    def test_display_boundaries(self):
        self.assertEqual(a.render(Decimal("448.125"),"2"),"448.12")
        self.assertEqual(a.render(Decimal("0.00001"),"approx"),"約0")
        with self.assertRaises(ValueError):
            a.render(Decimal("0.0005"),"approx")

    def test_build_repeated_value_tamper_not_detectable_by_pooled_median(self):
        import json
        from statistics import median
        rows=json.loads(a.pinned(Path("."),"results/transition_benchmark_results.json"),
                        parse_float=Decimal)["rows"]
        g=[r for r in rows if r["method"]=="checkpoint"]
        baseline=median(r["build_ms"] for r in g)
        self.assertEqual(a.build_median(rows,"checkpoint"),baseline)
        target=next(r for r in g if r["seed"]==3201 and r["build_ms"]!=baseline)
        target["build_ms"]+=Decimal("0.000000001")
        self.assertEqual(median(r["build_ms"] for r in g),baseline)
        with self.assertRaisesRegex(ValueError,"build_ms copies disagree: checkpoint seed 3201"):
            a.build_median(rows,"checkpoint")

    def test_bad_keys_and_denominators(self):
        with self.assertRaises(ValueError):
            a.unique([{"k":1},{"k":1}],("k",),2)
        with self.assertRaises(ValueError):
            a.select([{"k":1}],2,k=1)

    def test_mutated_cells_and_labels(self):
        import json
        read=lambda n:json.loads(a.pinned(Path("."),"results/"+n+".json"),parse_float=Decimal)
        out,_=a.rebuild(*(read(n) for n in ("transition_results","transition_benchmark_results",
                        "subspace_results","subspace_benchmark_results")))
        lines=a.pinned(Path("."),"docs/LogiStream_Paper_v02_ja.md").splitlines()
        for n,x,y,where in ((1267,"448.12","448.13",r"L1267/C3"),
                            (1281,"241/800","241/801",r"L1281/C2"),
                            (1207,"先頭1/8","末尾1/8",r"L1207"),
                            (1287,"1.689044","0.111938",r"L1287/C2")):
            bad=lines[:]
            bad[n-1]=bad[n-1].replace(x,y)
            with self.assertRaisesRegex(ValueError,where):
                a.compare(bad,out)
        wrong=dict(out)
        wrong["1285"]=[out["1285"][1],out["1285"][0]]
        with self.assertRaisesRegex(ValueError,r"L1287/C2"):
            a.compare(lines,wrong)
