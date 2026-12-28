import json
import subprocess
import unittest

from reproduction import self_retrieval as sr

PANEL = json.loads((sr.ROOT / sr.PANEL).read_text(encoding="utf-8"))
HAS_CORPUS = subprocess.run(["git", "cat-file", "-e", PANEL["corpus_commit"] + "^{tree}"],
                            cwd=sr.ROOT, capture_output=True).returncode == 0


def rows(covered, outside=(0, 0), stale=(), first=None):
    """covered and outside: (records, fulltext) hits out of the two questions of every document."""
    out = []
    for stratum, count, hits in (("REPORT_INDEXED", 9, covered), ("REGISTRY", 9, covered),
                                 ("DOCUMENT_ONLY", 12, outside)):
        for d in range(count):
            for q in range(2):
                for route, n in zip(("records", "fulltext"), hits):
                    found = q < n
                    out.append({"id": f"{stratum}{d}-{q}", "route": route, "budget": sr.PRIMARY_BUDGET,
                                "stratum": stratum, "document": f"{stratum}{d}", "found": found,
                                "first": found if first is None else q < first[route == "fulltext"]})
    for i, pair in enumerate(stale):
        for route, outcome in zip(("records", "fulltext"), pair):
            out.append({"id": f"S{i}", "route": route, "budget": sr.PRIMARY_BUDGET, "outcome": outcome})
    return out


FEWER = [("CURRENT", "STALE")] * 6 + [("NEITHER", "NEITHER")] * 2


class PanelTests(unittest.TestCase):
    def test_frozen_shape(self):
        count = {}
        for q in PANEL["questions"]:
            key = q["stratum"], q["document"]
            count.setdefault(key, []).append(q["kind"])
        self.assertEqual(sorted(s for s, _ in count),
                         ["DOCUMENT_ONLY"] * 12 + ["REGISTRY"] * 9 + ["REPORT_INDEXED"] * 9)
        self.assertTrue(all(k == ["RESULT", "COUNTEREXAMPLE"] for k in count.values()))
        self.assertEqual((len(PANEL["stale"]), len(PANEL["development"])), (8, 12))
        ids = [q["id"] for part in ("questions", "stale", "development") for q in PANEL[part]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_answers_are_supported_by_their_quote_and_absent_from_the_question(self):
        for q in PANEL["questions"] + PANEL["development"] + [
                dict(s, id=s["id"] + side, **s[side]) for s in PANEL["stale"] for side in ("stale", "current")]:
            with self.subTest(q["id"]):
                self.assertTrue(sr.supports(q["quote"], q["need"]))
                self.assertFalse(sr.supports(q["question"] + " " + q["keywords"], q["need"]))

    def test_facts_from_the_external_review_are_not_used(self):
        for q in PANEL["questions"]:
            for token in [t for group in q["need"] for t in group]:
                self.assertFalse(any(sr.has(sr.plain(token), x) for x in
                                     ("354816", "44.85", "644.32", "800", "93%", "93.82", "1536", "76.6")), q["id"])

    @unittest.skipUnless(HAS_CORPUS, "the frozen commit is not in this shallow checkout")
    def test_quotes_and_answers_exist_in_the_frozen_documents(self):
        tree, seen = sr.Tree(sr.ROOT, PANEL["corpus_commit"]), {}
        items = PANEL["questions"] + PANEL["development"] + [s[k] for s in PANEL["stale"] for k in ("stale", "current")]
        for q in items:
            path = q["document"]
            text = seen.setdefault(path, tree.read(path))
            with self.subTest(path, need=q["need"]):
                self.assertIn(" ".join(q["quote"].split()), " ".join(text.split()))
                self.assertTrue(any(sr.supports(u["text"], q["need"]) for u in sr.markdown_units(path, text)))


class ReadingTests(unittest.TestCase):
    def test_numbers_are_not_cut(self):
        self.assertTrue(sr.supports("延べ1,539回", [["1539"]]))
        self.assertTrue(sr.supports("差は **−0.64 pt**", [["-0.64"]]))
        for text in ("0.8081", "10.808", "0.808.1"):
            self.assertFalse(sr.supports(text, [["0.808"]]), text)
        self.assertFalse(sr.supports("a b", [["a"], ["c"]]))

    def test_units_keep_headings_tables_and_links(self):
        table = "|a|b|\n|---|---|\n" + "\n".join(f"|row{i}|{'x' * 90}|" for i in range(20))
        units = sr.markdown_units("docs/a.md", f"# T\n\n## S\n\nsee [b](b.md#x) and [w](https://e.org/c.md)\n\n"
                                  f"```\n# not a heading\n\nstill code\n```\n\n{table}\n")
        self.assertEqual(units[0]["links"], ["docs/b.md"])
        self.assertTrue(units[0]["text"].startswith("[docs/a.md > T > S]\n"))
        self.assertIn("# not a heading\n\nstill code", units[1]["text"])
        self.assertGreater(len(units), 3)
        for u in units[2:]:
            self.assertIn("]\n|a|b|\n|---|---|\n|row", u["text"])
        self.assertEqual(sum(u["text"].count("|row") for u in units), 20)

    def test_budget_is_never_exceeded_and_cuts_the_last_passage(self):
        got = sr.take([{"text": "a" * 5}, {"text": "b" * 5}, {"text": "c"}], 7)
        self.assertEqual([u["text"] for u in got], ["aaaaa", "bb"])

    def test_alternate_reads_every_unit_once(self):
        a, b, c = {"text": "a"}, {"text": "b"}, {"text": "c"}
        self.assertEqual([u["text"] for u in sr.alternate([b], [a, b, c])], ["b", "a", "c"])

    def test_ranking(self):
        ranker = sr.Ranker([{"text": "証明の検査"}, {"text": "costs and time"}, {"text": "証明の検査と保持"}])
        self.assertEqual([u["text"] for u in ranker.rank("検査の保持")][0], "証明の検査と保持")
        self.assertEqual(ranker.rank("zebra"), [])

    def test_judging(self):
        passages = [{"text": "x"}, {"text": "old 1.1"}, {"text": "new 0.9"}]
        self.assertEqual(sr.judge(passages, [["0.9"]]), {"found": True, "first": False, "characters": 15})
        self.assertEqual(sr.judge(passages, [["7"]]), {"found": False, "first": False, "characters": 15})
        item = {"stale": {"need": [["1.1"]]}, "current": {"need": [["0.9"]]}}
        self.assertEqual(sr.judge_stale(passages, item), "STALE")
        self.assertEqual(sr.judge_stale([{"text": "1.1 then 0.9"}], item), "CURRENT")
        self.assertEqual(sr.judge_stale(passages[:1], item), "NEITHER")

    @unittest.skipUnless(HAS_CORPUS, "the frozen commit is not in this shallow checkout")
    def test_routes_on_the_frozen_corpus(self):
        library = sr.Library(sr.Tree(sr.ROOT, PANEL["corpus_commit"]))
        paths = {u["path"] for u in library.documents.units}
        self.assertFalse(paths & set(sr.GENERATED))
        self.assertIn("docs/row-first-dev.md", paths)
        for path, concept in library.bundle.items():
            self.assertTrue(concept["text"].startswith("---\n"), path)
            if path != "index.md":
                self.assertIn("\ntype: ", concept["text"])
        self.assertEqual(len(library.okf_index.units), len(library.bundle) - 1)
        q = PANEL["development"][0]
        for route in sr.ROUTES:
            for budget in sr.BUDGETS:
                passages = library.read(route, q["question"], budget)
                self.assertLessEqual(sum(len(u["text"]) for u in passages), budget)
                self.assertEqual(passages, library.read(route, q["question"], budget))


class DecisionTests(unittest.TestCase):
    def test_all_parts_supported(self):
        d = sr.decide(rows((2, 1), stale=FEWER))
        self.assertEqual([d["status"], d["recall"]["status"], d["first_passage"]["status"], d["stale"]["status"]],
                         ["SUPPORTED"] * 4)
        self.assertEqual((d["recall"]["difference"], d["recall"]["documents"]), (0.5, 18))

    def test_no_difference_refutes(self):
        d = sr.decide(rows((1, 1), stale=FEWER))
        self.assertEqual((d["status"], d["recall"]["status"]), ("REFUTED", "REFUTED"))

    def test_recall_alone_is_not_enough(self):
        self.assertEqual(sr.decide(rows((2, 1), first=(1, 1), stale=FEWER))["status"], "UNRESOLVED")
        few = [("CURRENT", "STALE")] * 5 + [("NEITHER", "NEITHER")] * 3
        d = sr.decide(rows((2, 1), stale=few))
        self.assertEqual((d["status"], d["stale"]["status"]), ("UNRESOLVED", "UNRESOLVED"))
        self.assertEqual(sr.decide(rows((2, 1), stale=[("STALE", "CURRENT")] * 8))["stale"]["status"], "REFUTED")

    def test_loss_outside_the_records_is_reported(self):
        d = sr.decide(rows((2, 1), outside=(0, 1), stale=FEWER))
        self.assertEqual((d["document_only_recall"]["difference"], d["document_only_recall"]["worse"]), (-0.5, True))

    def test_thresholds(self):
        self.assertEqual(sr.improvement(0.10, 0.01, 0.2), "SUPPORTED")
        self.assertEqual(sr.improvement(0.10, 0.0, 0.2), "UNRESOLVED")
        self.assertEqual(sr.improvement(0.05, 0.01, 0.09), "REFUTED")
        self.assertEqual(sr.improvement(0.0, -0.2, 0.2), "REFUTED")


if __name__ == "__main__":
    unittest.main()
