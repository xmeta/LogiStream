import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reproduction import self_retrieval as sr

PANEL = json.loads((sr.ROOT / sr.PANEL).read_text(encoding="utf-8"))
HAS_CORPUS = subprocess.run(["git", "cat-file", "-e", PANEL["corpus_commit"] + "^{tree}"],
                            cwd=sr.ROOT, capture_output=True).returncode == 0


BARE = re.compile(r"[-+~→/.,%\d]+(?:列|問|件|pt|ms|ポイント[低下]?)?")


def answers():
    for q in PANEL["questions"] + PANEL["development"]:
        yield q["id"], q, q
    for s in PANEL["stale"]:
        for side in ("stale", "current"):
            yield s["id"] + side, s, s[side]


class SmallTree:
    """A tiny repository: one finding, one claim, and documents that link to each other."""
    paths = ["README.md", "docs/a.md", "docs/b.md", *sr.GENERATED]
    text = {
        "README.md": "# Top\n\n[報告](docs/a.md)では検査が速い。\n",
        "docs/a.md": "# 報告A\n\n検査の差は -0.64 pt、時間比 0.582 だった。\n\n## 限界\n\n検査の対象は一つ。\n",
        "docs/b.md": "# 報告B\n\n検査の時間比 0.582 は別の実験の値。\n",
        "docs/research-map.md": "# Map\n\n### 検査の試作\n\n検査の時間比 0.582\n\n### 別\n\n[判定](x.md#LS-A) 検査\n",
        "docs/document-index.md": "# Index\n\n" + "検" * 300 + "査 [報告A](a.md)\n",
        "research/findings.json": json.dumps({"findings": [{
            "id": "F-A", "title": "検査の試作", "problem": "検査は速いか", "report": {"path": "docs/a.md"},
            "status": {"adoption": "NOT_ADOPTED"}, "limits": ["一つ"],
            "measurements": [{"kind": "WALL_TIME", "result": "検査の時間比 0.582", "condition": "固定"}],
            "counterexamples": [{"text": "遅い場合もある", "followup": {"outcome": "PARTIAL", "text": "一部だけ対処"}}]}]}),
        "research/registry.json": json.dumps({
            "experiments": [{"id": "E-A", "path": "docs/a.md"}],
            "claims": [{"id": "LS-A", "status": "OBSERVED", "statement": "検査を観察した", "evidence": ["E-A"]}],
            "hypotheses": [{"id": "H-A", "status": "UNRESOLVED", "scope": "検査", "evidence": []}]}),
        "research/promotions.json": json.dumps({"reviews": []}),
        "research/development_evidence.json": json.dumps({"rows": []}),
    }

    def read(self, path):
        return self.text[path]


ITEM = {"id": "T1", "question": "検査の時間比と差", "keywords": "ratio", "stratum": "REGISTRY", "kind": "RESULT",
        "document": "docs/a.md", "sources": ["docs/a.md"], "need": [["0.582"], ["検査"]]}


def small_run():
    """Everything but the clock, for comparison between processes."""
    rows, units = sr.run(sr.Library(SmallTree()), [ITEM])
    return json.dumps([[{k: v for k, v in r.items() if k != "ns"} for r in rows], units], ensure_ascii=False)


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


def committer(root):
    """Start a repository and return a function that commits everything and gives the commit."""
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false",
                               *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()

    def commit(message):
        git("add", "-A")
        git("commit", "-q", "--allow-empty", "-m", message)
        return git("rev-parse", "HEAD")
    git("init", "-q")
    return commit


def saved_result(full, key, size=None):
    """A complete result in which every route read the same unrelated passage."""
    size = size or min(sr.PRIMARY_BUDGET, len(full[key]["text"]))
    read = sr.seen(full[key], size)
    made = [{"id": item["id"], "route": route, "budget": budget, "ns": 0,
             **sr.verdict([sr.label(read, item)], [size], item), "passages": [[key, size, read["about"]]]}
            for item in PANEL["questions"] + PANEL["stale"] for route in sr.ROUTES for budget in sr.BUDGETS]
    return {"head": "", **sr.identity(PANEL), "wording_decision": sr.decide(made), "wording_summary": sr.summary(made),
            "rows": made, "units": {key: full[key]}}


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

    def test_answers_are_absent_from_the_question(self):
        for key, question, answer in answers():
            text = question["question"] + " " + question["keywords"]
            self.assertFalse(sr.matches({"text": text, "about": answer["sources"]}, answer), key)
            self.assertEqual(answer["sources"][0], answer["document"], key)

    def test_numbers_alone_are_not_an_answer(self):
        for key, _, answer in answers():
            bare = " | ".join(t for group in answer["need"] for t in group if BARE.fullmatch(t))
            self.assertFalse(sr.matches({"text": bare, "about": answer["sources"]}, answer), key)

    def test_signs_are_part_of_every_number(self):
        for key, _, answer in answers():
            for token in [t for group in answer["need"] for t in group if t[0].isdigit() or t[0] == "-"]:
                with self.subTest(key, token=token):
                    self.assertTrue(sr.has(sr.plain("差は " + token), token))
                    other = token[1:] if token[0] == "-" else "-" + token
                    self.assertFalse(sr.has(sr.plain("差は " + other), token))

    def test_facts_from_the_external_review_are_not_used(self):
        for q in PANEL["questions"]:
            for token in [t for group in q["need"] for t in group]:
                self.assertFalse(any(sr.has(sr.plain(token), x) for x in
                                     ("354816", "44.85", "644.32", "800", "93%", "93.82", "1536", "76.6")), q["id"])

    @unittest.skipUnless(HAS_CORPUS, "the frozen commit is not in this shallow checkout")
    def test_the_quoted_passage_is_an_answer_only_with_its_source(self):
        tree, seen = sr.Tree(sr.ROOT, PANEL["corpus_commit"]), {}
        flat = lambda text: " ".join(text.split())
        for key, _, answer in answers():
            path = answer["document"]
            if path not in seen:
                seen[path] = sr.markdown_units(path, tree.read(path))
            quoted = [u for u in seen[path] if flat(answer["quote"]) in flat(u["text"])]
            with self.subTest(key):
                self.assertTrue(any(sr.matches(u, answer) for u in quoted))
                self.assertFalse(any(sr.matches(dict(u, about=["docs/other.md"]), answer) for u in quoted))
                self.assertTrue(set(answer["sources"]) <= set(tree.paths))


class ReadingTests(unittest.TestCase):
    def ask(self, text, need, about=("docs/a.md",)):
        return sr.matches({"text": text, "about": about}, {"sources": ["docs/a.md"], "need": need})

    def test_numbers_are_not_cut(self):
        self.assertTrue(self.ask("延べ1,539回", [["1539"]]))
        for text in ("0.8081", "10.808", "0.808.1"):
            self.assertFalse(self.ask(text, [["0.808"]]), text)
        self.assertFalse(self.ask("a b", [["a"], ["c"]]))

    def test_signs(self):
        for text in ("差は **−0.64 pt**", "差は -0.64 pt", "difference -0.64 pt", "|-0.64|"):
            self.assertTrue(self.ask(text, [["-0.64"]]), text)
            self.assertFalse(self.ask(text, [["0.64"]]), text)
        self.assertFalse(self.ask("差は 0.64 pt", [["-0.64"]]))
        self.assertTrue(self.ask("+0.64", [["0.64"]]))
        self.assertTrue(self.ask("比は 0.1-0.64", [["0.64"]]))

    def test_a_dash_before_a_number(self):
        for text in ("value-0.64", "(x)-0.64", "delta=-0.64", "差は–0.64", "差は－0.64", "**-0.64**", "-**0.64**", "1 -0.64"):
            self.assertTrue(self.ask(text, [["-0.64"]]), text)
            self.assertFalse(self.ask(text, [["0.64"]]), text)
        for text in ("0.1–0.64", "5%-0.64", "- 0.64"):
            self.assertTrue(self.ask(text, [["0.64"]]), text)

    def test_neighbouring_numbers_are_not_joined(self):
        for text in ("4 97件", "4**97**件", "4\n97件"):
            self.assertFalse(self.ask(text, [["497"]]), text)
        self.assertTrue(self.ask("手順2 497件", [["497"]]))

    def test_the_source_and_the_wording_must_match(self):
        current = PANEL["stale"][3]["current"]
        source = current["sources"][0]
        self.assertTrue(sr.matches({"text": "拡張文法で検査済みは497件", "about": [source]}, current))
        self.assertFalse(sr.matches({"text": "拡張文法で検査済みは497件", "about": ["docs/b.md"]}, current))
        self.assertFalse(sr.matches({"text": "別の表では497件、割合は82.83%", "about": [source]}, current))
        self.assertFalse(sr.matches({"text": "拡張文法で検査済みは4970件", "about": [source]}, current))

    def test_units_keep_headings_tables_and_links(self):
        table = "|a|b|\n|---|---|\n" + "\n".join(f"|row{i}|{'x' * 90}|" for i in range(20))
        units = sr.markdown_units("docs/a.md", f"# T\n\n## S\n\nsee [b](b.md#x) and [w](https://e.org/c.md)\n\n"
                                  f"```\n# not a heading\n\nstill code\n```\n\n{table}\n")
        self.assertEqual(units[0]["about"], {"docs/a.md": 10, "docs/b.md": units[0]["links"]["docs/b.md"]})
        self.assertEqual(units[0]["text"][:units[0]["links"]["docs/b.md"]], "[docs/a.md > T > S]\nsee [b](b.md#x)")
        self.assertTrue(units[0]["text"].startswith("[docs/a.md > T > S]\n"))
        self.assertIn("# not a heading\n\nstill code", units[1]["text"])
        self.assertGreater(len(units), 3)
        for u in units[2:]:
            self.assertIn("]\n|a|b|\n|---|---|\n|row", u["text"])
        self.assertEqual(sum(u["text"].count("|row") for u in units), 20)

    def test_a_long_line_is_not_split_inside_a_number(self):
        parts = sr.pieces("検" * (sr.UNIT - 2) + "4970件")
        self.assertEqual(parts[1], "4970件")

    def test_budget_cuts_the_text_and_the_references_after_it(self):
        def unit(text, **links):
            return {"key": text, "text": text, "links": links, "about": links}
        got = sr.take([unit("あ" * 5, x=5), unit("い" * 5, y=2, z=3), unit("c")], 7)
        self.assertEqual([(u["text"], u["size"], u["links"], u["about"]) for u in got],
                         [("あ" * 5, 5, ["x"], ["x"]), ("い" * 2, 2, ["y"], ["y"])])

    def test_a_number_cut_by_the_budget_is_not_read(self):
        for text, answer in (("検査は4970件", "497"), ("検査は497.5件", "497"), ("検査は1,539件", "1"), ("検査は-0.64", "-0.6"),
                             ("検査は４９７０件", "497"), ("検査はROW_BUILDS", "row")):
            unit = {"key": "k", "text": text, "links": {}, "about": {"docs/a.md": 0}}
            need = {"sources": ["docs/a.md"], "need": [[answer], ["検査"]]}
            for size in range(len(text) + 1):
                self.assertFalse(size < len(text) and sr.matches(sr.seen(unit, size), need), (text, size))
        unit["text"] = "検査は497件"
        need["need"][0] = ["497"]
        self.assertEqual([sr.matches(sr.seen(unit, n), need) for n in (5, 6, 7)], [False, False, True])

    def test_an_unread_reference_is_not_a_source(self):
        tree = SmallTree()
        tree.text = dict(tree.text, **{"docs/b.md": "# 報告B\n\n検査の時間比 0.582 だった。詳細は[報告A](a.md)と LS-A を参照。\n"})
        unit = next(u for u in sr.Library(tree).documents.units if u["path"] == "docs/b.md")
        link, name = unit["text"].index("a.md)") + 5, unit["text"].index("LS-A") + 4
        self.assertEqual(unit["about"], {"docs/a.md": link, "docs/b.md": 10})
        self.assertIn("0.582", sr.seen(unit, link - 1)["text"])
        self.assertFalse(sr.matches(sr.seen(unit, link - 1), ITEM))
        self.assertTrue(sr.matches(sr.seen(unit, link), ITEM))
        del unit["about"]["docs/a.md"]
        sr.attribute(unit, {"ls-a": ["docs/a.md"]}, {})
        self.assertEqual(unit["about"]["docs/a.md"], name)
        self.assertFalse(sr.matches(sr.seen(unit, name - 1), ITEM))
        self.assertTrue(sr.matches(sr.seen(unit, name + 1), ITEM))

    def test_a_concept_opens_only_after_its_index_entry_was_read(self):
        library = sr.Library(SmallTree())
        entry = next(u for u in library.okf_index.units if "f-a.md" in u["text"])
        self.assertEqual(list(entry["links"]), ["findings/f-a.md"])
        end, concept = entry["links"]["findings/f-a.md"], library.bundle["findings/f-a.md"]
        self.assertEqual(sr.seen(entry, end - 5)["about"], [])
        self.assertEqual([p["key"] for p in sr.take([entry, concept], len(entry["text"]) + 9)], [entry["key"], concept["key"]])
        self.assertEqual([p["key"] for p in sr.take([entry, concept], end - 1)], [entry["key"]])
        self.assertEqual(sr.take([dict(entry, links={}), concept], 999)[1:], [])
        first = concept["about"]["docs/a.md"]
        self.assertEqual([sr.seen(concept, n)["about"] for n in (first - 1, first + 1)], [[], ["docs/a.md"]])

    def test_an_unread_link_does_not_steer_the_reading(self):
        library = sr.Library(SmallTree())
        asked = []
        rank = library.documents.rank
        library.documents.rank = lambda query, keep=None: (
            asked.append([p for p in SmallTree.paths if keep({"path": p})]) if keep else None) or rank(query, keep)
        entry = next(u for u in library.map.units if "docs/a.md" in u["links"])
        library.map.rank = lambda query: [entry]
        end = entry["links"]["docs/a.md"]
        library.read("map", "検査", 4 * (end - 1))
        library.read("map", "検査", 4 * end)
        self.assertEqual(asked, [[], ["docs/a.md"]])

    def test_every_route_attributes_passages_to_their_report(self):
        library = sr.Library(SmallTree())
        for units in (library.records.units, library.okf_index.units):
            for u in units:
                self.assertEqual(list(u["about"]), [] if "H-A" in u["text"] else ["docs/a.md"], u["text"])
        for key in ("> 検査の試作]", "LS-A"):
            unit = next(u for u in library.map.units if key in u["text"])
            self.assertIn("docs/a.md", unit["about"])
        self.assertEqual(list(library.readme.units[0]["about"]), ["README.md", "docs/a.md"])
        self.assertTrue(all(list(u["about"]) == ["docs/b.md"] for u in library.documents.units if u["path"] == "docs/b.md"))

    def test_alternate_reads_every_unit_once(self):
        a, b, c = {"text": "a"}, {"text": "b"}, {"text": "c"}
        self.assertEqual([u["text"] for u in sr.alternate([b], [a, b, c])], ["b", "a", "c"])

    def test_ranking(self):
        ranker = sr.Ranker([{"text": "証明の検査"}, {"text": "costs and time"}, {"text": "証明の検査と保持"}])
        self.assertEqual([u["text"] for u in ranker.rank("検査の保持")][0], "証明の検査と保持")
        self.assertEqual(ranker.rank("zebra"), [])

    def test_the_first_labelled_passage_decides(self):
        about = ["docs/a.md"]
        def answer(token):
            return {"sources": about, "need": [[token]], "stratum": "REGISTRY", "document": "docs/a.md", "kind": "RESULT"}
        def judge(item, *texts, about=about):
            return sr.verdict([sr.label({"text": t, "about": about}, item) for t in texts], [len(t) for t in texts], item)
        texts = "x", "old 1.1", "new 0.9"
        got = judge(answer("0.9"), *texts)
        self.assertEqual((got["found"], got["first"], got["characters"]), (True, False, 15))
        got = judge(answer("7"), *texts)
        self.assertEqual((got["found"], got["first"], got["characters"]), (False, False, 15))
        item = {"stale": answer("1.1"), "current": answer("0.9")}
        self.assertEqual(judge(item, *texts), {"outcome": "STALE"})
        self.assertEqual(judge(item, "1.1 then 0.9"), {"outcome": "CURRENT"})
        self.assertEqual(judge(item, "new 0.9", about=["docs/b.md"]), {"outcome": "NONE"})

    def test_saved_passages_reproduce_the_matches(self):
        library = sr.Library(SmallTree())
        rows, units = sr.run(library, [ITEM])
        self.assertEqual(len(rows), len(sr.ROUTES) * len(sr.BUDGETS))
        for row in rows:
            read = library.read(row["route"], "検査の時間比と差 ratio", row["budget"])
            self.assertEqual(row["passages"], [[p["key"], p["size"], p["about"]] for p in read])
            self.assertEqual([sr.seen(units[k], n)["text"] for k, n, _ in row["passages"]], [p["text"] for p in read])
        self.assertEqual(sr.replay(rows, units, [ITEM]), [])
        hit = next(r for r in rows if r["route"] == "fulltext" and r["found"])
        self.assertTrue(any(about == ["docs/a.md"] for _, _, about in hit["passages"]))
        hit["passages"][0][2] = ["docs/other.md"]
        self.assertEqual(sr.replay(rows, units, [ITEM]), [hit])
        for unit in units.values():
            unit["about"] = {"docs/b.md": 0}
        self.assertIn(hit, sr.replay(rows, units, [ITEM]))

    def test_wording_cannot_see_a_negation_but_the_sheet_can(self):
        item = PANEL["stale"][3]
        text = "拡張文法で検査済みは497件ではない"
        units = {"k": {"text": text, "about": {item["current"]["sources"][0]: 0}}}
        passage = sr.seen(units["k"], len(text))
        self.assertEqual(sr.label(passage, item), "CURRENT")
        rows = [{"id": item["id"], "route": route, "budget": sr.PRIMARY_BUDGET, "outcome": "CURRENT",
                 "passages": [["k", len(text), passage["about"]]]} for route in sr.COMPARED]
        sheet = sr.sheet(rows, units, [item])
        self.assertEqual([set(line) for line in sheet.values()], [{"question", "text", "label", "reason"}])
        key, line = next(iter(sheet.items()))
        for bad in (line, dict(line, label="NONE"), dict(line, label="ANSWER", reason="x"),
                    dict(line, label="NONE", reason="否定", text="y"),
                    dict(line, label="NONE", reason="否定", question="別の問い")):
            with self.assertRaises(ValueError):
                sr.by_meaning(rows, units, [item], {key: bad})
        with self.assertRaises(ValueError):
            sr.by_meaning(rows, units, [item], {})
        got = sr.by_meaning(rows, units, [item], {key: dict(line, label="NONE", reason="否定")})
        self.assertEqual([r["outcome"] for r in got], ["NONE", "NONE"])

    def test_the_sheet_covers_only_the_main_comparison(self):
        rows, units = sr.run(sr.Library(SmallTree()), [ITEM])
        sheet = sr.sheet(rows, units, [ITEM])
        read = {sr.seen(units[k], n)["text"] for r in rows if r["route"] in sr.COMPARED and r["budget"] == 800
                for k, n, _ in r["passages"]}
        self.assertEqual({line["text"] for line in sheet.values()}, read)
        self.assertEqual(len(sheet), len(read))
        labelled = {k: dict(v, label="ANSWER", reason="x") for k, v in sheet.items()}
        got = sr.by_meaning(rows, units, [ITEM], labelled)
        self.assertEqual([(r["route"], r["first"]) for r in got], [("fulltext", True), ("records", True)])

    def test_reading_order_does_not_depend_on_the_hash_seed(self):
        jobs = [subprocess.Popen([sys.executable, "-c", "from tests.test_self_retrieval import small_run; print(small_run())"],
                                 cwd=sr.ROOT, stdout=subprocess.PIPE, env=dict(os.environ, PYTHONHASHSEED=str(seed),
                                                                              PYTHONIOENCODING="utf-8"))
                for seed in (1, 2, 3)]
        out = [j.communicate()[0].decode("utf-8").strip() for j in jobs]
        self.assertEqual([j.returncode for j in jobs], [0, 0, 0])
        self.assertEqual(out, [small_run()] * 3)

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
                self.assertLessEqual(sum(u["size"] for u in passages), budget)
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

    def test_wording_and_meaning_must_agree(self):
        yes, no = {"status": "SUPPORTED"}, {"status": "REFUTED"}
        self.assertEqual([sr.conclude(a, b) for a, b in ((yes, yes), (no, no), (yes, no), (no, yes))],
                         ["SUPPORTED", "REFUTED", "UNRESOLVED", "UNRESOLVED"])

    @unittest.skipUnless(HAS_CORPUS, "the frozen commit is not in this shallow checkout")
    def test_only_committed_files_are_labelled_and_concluded(self):
        made = saved_result(sr.Library(sr.Tree(sr.ROOT, PANEL["corpus_commit"])).full, "document:0")
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / sr.OUTPUT
            commit = committer(root)
            empty = commit("empty")
            search = mock.patch.object(sr, "run", lambda library, items: (made["rows"], made["units"]))
            with search:  # the frozen questions themselves are never searched in a test
                sr.main(["--confirm"], root)
            self.assertEqual(sr.read_json(folder / "result.json")["head"], empty)
            with self.assertRaisesRegex(ValueError, "0 versions"):
                sr.main(["--sheet", empty], root)
            first = commit("result")
            sr.main(["--sheet", first], root)
            sheet = sr.read_json(folder / "sheet.json")
            self.assertEqual(len(sheet), len(PANEL["questions"] + PANEL["stale"]))
            with self.assertRaisesRegex(ValueError, "0 versions"):
                sr.main(["--conclude", first], root)
            sr.save(folder / "labelled.json", {k: dict(v, label="NONE", reason="無関係") for k, v in sheet.items()})
            second = commit("labels")
            (folder / "result.json").write_text("{}")  # the working tree is never read
            sr.main(["--conclude", second], root)
            got = sr.read_json(folder / "decision.json")
            self.assertEqual((got["status"], got["independent_labels"]), ("REFUTED", False))
            self.assertEqual((got["result_commit"], got["labelled_commit"]), (first, second))
            with self.assertRaisesRegex(ValueError, "0 versions"):
                sr.main(["--verify", second], root)
            with self.assertRaises(FileExistsError):
                sr.main(["--conclude", second], root)
            with search:
                subprocess.run(["git", "checkout", "-q", "--", f"{sr.OUTPUT}/result.json"], cwd=root, check=True)
                third = commit("decision")
                sr.main(["--verify", third], root)
            other = made["rows"][1:] + made["rows"][:1]
            with mock.patch.object(sr, "run", lambda library, items: (other, made["units"])):
                with self.assertRaisesRegex(ValueError, "does not give"):
                    sr.main(["--verify", third], root)
            (folder / "result.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "2 versions"):
                sr.main(["--conclude", commit("changed result")], root)
            with self.assertRaises(SystemExit):
                sr.main(["--confirm"], root)

    def test_an_edited_result_can_be_consistent_but_not_authentic(self):
        panel = {"corpus_commit": "x", "questions": [ITEM], "stale": []}
        library = sr.Library(SmallTree())
        rows, units = sr.run(library, [ITEM])
        good = json.loads(json.dumps({"rows": rows, "units": units}))
        self.assertTrue(sr.authentic(good, library, [ITEM]))
        swapped = next(r for r in rows if r["route"] == "fulltext")["passages"][:1]
        with mock.patch.multiple(sr, decide=lambda rows: {}, summary=lambda rows: []):
            for passages in ([], swapped):
                rows = [dict(r, passages=passages) if r["route"] == "records" else r for r in good["rows"]]
                for r in rows:
                    r.update(sr.verdict([sr.label(sr.seen(library.full[k], n), ITEM) for k, n, _ in r["passages"]],
                                        [n for _, n, _ in r["passages"]], ITEM))
                edited = {**sr.identity(panel), "wording_decision": {}, "wording_summary": [], "rows": rows,
                          "units": {k: library.full[k] for r in rows for k, _, _ in r["passages"]}}
                sr.check(edited, panel, library.full)
                self.assertFalse(sr.authentic(edited, library, [ITEM]))

    def test_an_incomplete_or_altered_result_is_refused(self):
        full = {"k": {"text": "無関係な段落", "about": {}}, "other": {"text": "別の段落", "about": {}}}
        good = json.dumps(saved_result(full, "k"))
        sr.check(json.loads(good), PANEL, full)

        def same_question(result):  # the pair the comparison rests on, removed from both routes
            result["rows"] = [r for r in result["rows"] if (r["id"], r["budget"]) != ("A01", 800)
                              or r["route"] not in sr.COMPARED]

        def passages(*values):
            def change(result):
                result["rows"][0].update(passages=[list(v) for v in values], characters=sum(v[1] for v in values))
            return change

        changes = {  # each is refused for its own reason
            "missing": ("rows are", lambda x: x["rows"].pop()),
            "missing pair": ("rows are", same_question),
            "repeated": ("rows are", lambda x: x["rows"].append(x["rows"][0])),
            "replaced": ("rows are", lambda x: x["rows"].__setitem__(1, x["rows"][0])),
            "unknown route": ("rows are", lambda x: x["rows"][0].update(route="web")),
            "unknown budget": ("rows are", lambda x: x["rows"][0].update(budget=801)),
            "text": ("units differ", lambda x: x["units"]["k"].update(text="無関係な文章")),
            "unread unit": ("units differ", lambda x: x["units"].update(other=full["other"])),
            "size over the text": ("impossible", passages(["k", 7, []])),
            "empty passage": ("impossible", passages(["k", 0, []])),
            "passage twice": ("impossible", passages(["k", 6, []], ["k", 6, []])),
            "verdict": ("reproduce", lambda x: x["rows"][0].update(found=True)),
            "source": ("reproduce", lambda x: x["rows"][0]["passages"][0].__setitem__(2, ["docs/a.md"])),
            "decision": ("follow", lambda x: x["wording_decision"].update(status="SUPPORTED")),
            "summary": ("follow", lambda x: x["wording_summary"][0].update(all="60/60")),
            **{name: ("belongs to", lambda x, name=name: x.update({name: "0" * 40})) for name in sr.identity(PANEL)},
            "no identity": ("belongs to", lambda x: x.pop("runner_sha256")),
        }
        for name, (reason, change) in changes.items():
            result = json.loads(good)
            change(result)
            with self.subTest(name), self.assertRaisesRegex(ValueError, reason):
                sr.check(result, PANEL, full)
        long = {"k": {"text": "長" * 900, "about": {}}}
        result = saved_result(long, "k", size=800)
        sr.check(result, PANEL, long)
        for row in result["rows"]:
            row["passages"][0][1] = 801
        with self.assertRaisesRegex(ValueError, "impossible"):
            sr.check(result, PANEL, long)

    def test_the_committed_conclusion_follows_from_the_committed_labels(self):
        result, labelled, decision = (sr.read_json(sr.ROOT / sr.OUTPUT / f"{n}.json") for n in ("result", "labelled", "decision"))
        items = PANEL["questions"] + PANEL["stale"]
        self.assertEqual(sr.replay(result["rows"], result["units"], items), [])
        rows = sr.by_meaning(result["rows"], result["units"], items, labelled)
        wording, meaning = sr.decide(result["rows"]), sr.decide(rows)
        self.assertEqual((rows, meaning, wording),
                         (decision["rows"], decision["meaning_decision"], decision["wording_decision"]))
        self.assertEqual((sr.conclude(wording, meaning), decision["status"]), ("UNRESOLVED", "UNRESOLVED"))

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
