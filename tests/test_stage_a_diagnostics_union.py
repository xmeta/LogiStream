"""Synthetic arithmetic-only diagnostic union coverage."""
import ast
from pathlib import Path
import unittest


def aggregators():
    # Do not import the evaluator, loaders, or model code.
    path = Path(__file__).resolve().parents[1] / "reproduction" / "stage_a_diagnostics.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name in ("routes", "union_all")]
    scope = {}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), scope)
    return scope["routes"], scope["union_all"]


def fixture():
    rows = []
    for i in range(500):
        for cell,route,variant,depth,ok in (
            ("A","direct","",0,False),
            ("B","direct","",0,i == 0),
            ("B","model","selected",1,i == 0),
            ("C","model","other",1,True),
        ):
            rows.append(dict(cell=cell, route=route, variant=variant, depth=depth,
                             index=i, expected="VERIFIED", status="VERIFIED" if ok else "UNKNOWN",
                             firings=2, scored=0))
    return rows


class StageADiagnosticUnionTests(unittest.TestCase):
    def test_zero_correct_cell_remains_in_union(self):
        routes, union_all = aggregators()
        rows = fixture()
        table, selected = routes(rows, {"variant": "selected", "depth": 1})
        self.assertEqual(selected, {"A": 0.0, "B": 1/500})
        self.assertEqual(union_all(rows), {"A": 0.0, "B": 1/500, "C": 1.0})
        self.assertEqual(set(table), {"A", "B"})
        self.assertEqual(table["A"]["direct"]["rows"], 500)
        self.assertEqual(table["A"]["direct"]["accuracy"], 0.0)
        self.assertEqual(table["A"]["direct"]["unknown"], 500)
        self.assertEqual(table["B"]["model"]["accuracy"], 1/500)
