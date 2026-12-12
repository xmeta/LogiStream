import json
from pathlib import Path
import unittest

from reproduction.envo_revisions import ROUTES, attacks, closure, collisions, panel, replay
from reproduction.envo_source import PREFIX, SOURCES, project


class EnvoTests(unittest.TestCase):
    def test_iri_identity_and_relation_filter(self):
        a, b, c, d, e = (PREFIX + x for x in ("01", "1", "2", "3", "4"))
        graph = dict(nodes=[dict(id=x, type="CLASS") for x in (a, b, c)] + [
            dict(id=d, type="CLASS", meta={"deprecated": True}), dict(id=e, type="PROPERTY")],
            edges=[dict(sub=x, obj=c, pred="is_a") for x in (a, a, d, e, "external")]
            + [dict(sub=b, obj=c, pred="part_of")])
        nodes, edges = project(graph, {})
        self.assertEqual(nodes, [11, 12, 101])
        self.assertEqual(edges, {(101, 12)})
        self.assertEqual(collisions(nodes, edges, closure(edges))["spurious"], 1)

    def test_transfer_and_unchanged_projection(self):
        old = ([1, 2, 3], {(1, 2), (2, 3)})
        new = ([1, 2, 3], {(1, 3)})
        # Synthetic codes with the same leading marker as the real input.
        graphs = [([10 + x for x in nodes], {(10 + x, 10 + y) for x, y in edges})
                  for nodes, edges in (old, old, new)]
        stages, rows = panel(graphs)
        self.assertEqual(rows[-1]["lost"], 2)
        self.assertEqual(rows[-1]["questions"], 12)
        for route in ROUTES:
            result = replay(route, stages, attacks(stages))
            self.assertEqual(result["rejected"], 3)
            self.assertEqual(result["tips"][0], result["tips"][1])
            self.assertNotEqual(result["tips"][1], result["tips"][2])

    def test_saved_panel(self):
        path = Path(__file__).resolve().parents[1] / "results/envo-revisions-v1.json"
        data = json.loads(path.read_bytes())
        self.assertEqual(list(map(tuple, data["sources"])), list(SOURCES))
        self.assertEqual(sum(row["questions"] for row in data["rows"]), 207476)
        self.assertEqual([row["spurious"] for row in data["rows"]], [499, 499, 499, 512])
        for route in ROUTES:
            self.assertEqual(len(data["runs"][route]), 5)
            for trial in data["runs"][route]:
                self.assertEqual(trial["rejected"], 200)
                self.assertEqual(trial["tips"], data["runs"]["early"][0]["tips"])
                self.assertEqual(trial["ns"], sum(map(sum, trial["stages"])))
