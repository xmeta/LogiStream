"""Retrieval of this repository's own research findings under a fixed reading budget (#507).

Every route ranks text with the same BM25 and no reader model is involved.
Fixed tokens decide whether a passage matches the wording of an answer; they
cannot see a negation, so the passages of the main comparison are also labelled
by meaning on a sheet that hides the route. Development questions run freely;
the frozen questions need --confirm. See docs/self-retrieval-protocol.md.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import platform
import posixpath
import random
import re
import statistics
import subprocess
import sys
import time
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
PANEL = "reproduction/self_retrieval_panel.json"
OUTPUT = "results/self-retrieval-v1"
GENERATED = ("docs/research-map.md", "docs/document-index.md")
BUDGETS = (800, 2000, 4000)
PRIMARY_BUDGET = 800
GUIDE_SHARE = 0.25  # largest part of the budget spent on the guide before the documents
UNIT = 800
ROUTES = ("readme", "fulltext", "map", "records", "okf", "records_only")
COVERED = ("REPORT_INDEXED", "REGISTRY")
COMPARED = ("records", "fulltext")


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True).stdout.decode("utf-8")


class Tree:
    """Files of one commit, read from the object store and never from the working tree."""
    def __init__(self, root, commit):
        self.paths = git(root, "ls-tree", "-r", "--name-only", commit).splitlines()
        wanted = [p for p in self.paths if p == "README.md" or p.startswith(("docs/", "research/"))]
        data = subprocess.run(["git", "cat-file", "--batch"], cwd=root, check=True, capture_output=True,
                              input="".join(f"{commit}:{p}\n" for p in wanted).encode("utf-8")).stdout
        self.files, at = {}, 0
        for path in wanted:  # "<object> blob <size>", the content and a line feed
            start = data.index(b"\n", at) + 1
            at = start + int(data[at:start].split()[-1]) + 1
            self.files[path] = data[start:at - 1]

    def read(self, path):
        return self.files[path].decode("utf-8")


# --- units ---------------------------------------------------------------
# A unit is {"text", "links", "about"}: links are the documents it leads to and
# about the documents it speaks for, both with the position at which a reader
# has seen the whole reference.

TAIL = re.compile(r"(?:[^\W\u3040-\u30ff\u3400-\u9fff々]|[-+.,%*`\u2010-\u2013\u2212．，％－])+$")


def whole(text):
    """Text cut at an arbitrary place, without the number or word that may continue after the cut."""
    return TAIL.sub("", text)


def pieces(block):
    """Split one block to at most UNIT characters; a table keeps its header in every part."""
    lines = block.split("\n")
    head = lines[:2] if len(lines) > 2 and lines[0].startswith("|") and set(lines[1]) <= set("|-: ") else []
    size = max(UNIT - sum(len(x) + 1 for x in head), UNIT // 2)
    parts = []
    for line in lines[len(head):]:
        while len(line) > size:
            cut = max(line.rfind("。", 0, size), line.rfind(". ", 0, size)) + 1 or len(whole(line[:size])) or size
            parts.append(line[:cut])
            line = line[cut:]
        parts.append(line)
    out, now = [], []
    for part in parts:
        if now and sum(len(x) + 1 for x in now) + len(part) > size:
            out.append("\n".join(head + now))
            now = []
        now.append(part)
    return out + ["\n".join(head + now)]


def markdown_units(path, text):
    trail, blocks, now, fence = [], [], [], False

    def close():
        if now:
            blocks.append((" > ".join([path] + [t for _, t in trail]), "\n".join(now)))
            now.clear()

    for line in text.splitlines():
        if re.match(r"\s*(```|~~~)", line):
            fence = not fence
        heading = None if fence else re.match(r"(#+) +(.+?)\s*$", line)
        if heading:
            close()
            level = len(heading[1])
            trail[:] = [t for t in trail if t[0] < level] + [(level, heading[2])]
        elif not line.strip() and not fence:
            close()
        else:
            now.append(line)
    close()
    out = []
    for where, block in blocks:
        for part in pieces(block):
            text = f"[{where}]\n{part}"
            found = links(path, text)
            out.append({"text": text, "links": found, "about": {**found, path: 1 + len(path)}})
    return out


def links(path, text):
    """Linked documents and the position at which a reader has seen the whole link."""
    found = {}
    for m in re.finditer(r"\]\(([^)#\s]+\.md)[^)\s]*\)", text):
        if "://" not in m[1]:
            found.setdefault(posixpath.normpath(posixpath.join(posixpath.dirname(path), m[1])), m.end())
    return found


def named(text, documents):
    """The same for documents written as plain paths."""
    return {p: text.index(p) + len(p) for p in documents}


def record_units(tree):
    """One unit per queryable statement. Quotes from the reports are left out."""
    load = lambda name: json.loads(tree.read(f"research/{name}.json"))
    out = []

    def add(label, text, documents):
        text = f"[{label}]\n出典: {' '.join(documents)}\n{text}"
        out.append({"text": text, "links": named(text, documents), "about": named(text, documents)})

    for f in load("findings")["findings"]:
        name, report = f"{f['id']} {f['title']}", [f["report"]["path"]]
        add(name, f"問題: {f['problem']}\n状態: " + ", ".join(f"{k}={v}" for k, v in f["status"].items()), report)
        for m in f["measurements"]:
            add(name, f"測定 {m['kind']}: {m['result']}（条件: {m['condition']}）", report)
        for c in f["counterexamples"]:
            after = c.get("followup")
            add(name, f"反例: {c['text']}" + (f"\nその後 {after['outcome']}: {after['text']}" if after else ""), report)
        add(name, "限界: " + "。".join(f["limits"]), report)
    registry = load("registry")
    documents = {e["id"]: e["path"] for e in registry["experiments"]}
    for c in registry["claims"]:
        add(f"{c['id']} {c['status']}", c["statement"], [documents[e] for e in c["evidence"] if e in documents])
    for h in registry["hypotheses"]:
        add(f"{h['id']} {h['status']}", h["scope"], [documents[e] for e in h["evidence"] if e in documents])
    for r in load("promotions")["reviews"]:
        add(f"{r['finding']} 昇格審査 {r['decision']}", f"{r['statement']}\n理由: {r['reason']}",
            [p for p in r["pins"] if p.endswith(".md")])
    for r in load("development_evidence")["rows"]:
        add(f"PR #{r['pr']} #{r['issue']}", f"{r['control']}\n反例: {r['negative']}",
            [p for p in r["files"] if p.endswith(".md")])
    return out


def okf_bundle(tree):
    """OKF v0.3 export of the same records: an index and one concept per finding or claim."""
    load = lambda name: json.loads(tree.read(f"research/{name}.json"))
    text = lambda value: json.dumps(value, ensure_ascii=False)
    bundle, index = {}, ['---\nokf_version: "0.3"\ntitle: LogiStream research\n---']

    def concept(folder, key, kind, title, description, sources, body):
        path = f"{folder}/{key.lower()}.md"
        front = ["---", f"type: {kind}", f"title: {text(title)}", f"description: {text(description)}", "sources:"]
        front += [f"  - resource: {text(s)}" for s in sources] or ["  []"]
        page = "\n".join(front + ["---", ""] + body)
        bundle[path] = {"text": page, "links": named(page, sources), "about": named(page, sources), "behind": path}
        index.append(f"* [{title}]({path}) - {description}")

    index.append("\n# Findings\n")
    for f in load("findings")["findings"]:
        body = ["# Status", ""] + [f"- {k}: {v}" for k, v in f["status"].items()] + ["", "# Measurements", ""]
        body += [f"- {m['result']}（{m['condition']}）" for m in f["measurements"]] + ["", "# Counterexamples", ""]
        for c in f["counterexamples"]:
            body.append(f"- {c['text']}" + (f" → {c['followup']['text']}" if "followup" in c else ""))
        body += ["", "# Limits", ""] + [f"- {x}" for x in f["limits"]]
        concept("findings", f["id"], "Finding", f["title"], f["problem"], [f["report"]["path"]], body)
    registry = load("registry")
    documents = {e["id"]: e["path"] for e in registry["experiments"]}
    index.append("\n# Claims\n")
    for c in registry["claims"]:
        concept("claims", c["id"], "Claim", f"{c['id']} {c['status']}", c["statement"],
                [documents[e] for e in c["evidence"] if e in documents], [c["statement"]])
    bundle["index.md"] = {"text": "\n".join(index) + "\n", "links": {}, "about": {}}
    return bundle


# --- ranking -------------------------------------------------------------

def words(text):
    text = unicodedata.normalize("NFKC", text).lower()
    out = re.findall(r"[a-z]+|\d+(?:[.,]\d+)*", text)
    for run in re.findall(r"[\u3040-\u30ff\u3400-\u9fff々ー]+", text):
        out += [run[i:i + 2] for i in range(len(run) - 1)] or [run]
    return out


class Ranker:
    def __init__(self, units, k1=1.2, b=0.75):
        self.units = units
        self.counts = [Counter(words(u["text"])) for u in units]
        self.sizes = [sum(c.values()) for c in self.counts]
        self.mean = statistics.fmean(self.sizes) if units else 1
        self.seen = Counter(w for c in self.counts for w in c)
        self.k1, self.b = k1, b

    def rank(self, query, keep=None):
        terms, n, scored = sorted(set(words(query))), len(self.units), []
        for i, (count, size) in enumerate(zip(self.counts, self.sizes)):
            if keep is not None and not keep(self.units[i]):
                continue
            score = sum(math.log(1 + (n - self.seen[t] + 0.5) / (self.seen[t] + 0.5)) * count[t] * (self.k1 + 1)
                        / (count[t] + self.k1 * (1 - self.b + self.b * size / self.mean)) for t in terms if t in count)
            if score > 0:
                scored.append((-score, i))
        return [self.units[i] for _, i in sorted(scored)]


def aliases(tree):
    """Identifiers of findings, claims and evidence, with the reports they stand for."""
    registry, findings = (json.loads(tree.read(f"research/{n}.json")) for n in ("registry", "findings"))
    documents = {e["id"]: e["path"] for e in registry["experiments"]}
    names = {k: [p] for k, p in documents.items()}
    names |= {c["id"]: [documents[e] for e in c["evidence"] if e in documents] for c in registry["claims"]}
    names |= {f["id"]: [f["report"]["path"]] for f in findings["findings"]}
    return {k.lower(): v for k, v in names.items()}, {f["title"]: f["report"]["path"] for f in findings["findings"]}


def attribute(unit, names, titles):
    """Add the reports named by an identifier or a map heading. Used for judging only, never for reading."""
    found = [(p, m.end()) for m in re.finditer(r"(?<![a-z0-9])(?:ls|e|f)-[a-z0-9-]+", unit["text"], re.I)
             for p in names.get(m[0].lower(), [])]
    if unit.get("path") in GENERATED:
        label = unit["text"].split("\n")[0]
        found += [(p, len(label)) for title, p in titles.items() if label.endswith(f"> {title}]")]
    about = dict(unit["about"])
    for p, end in found:
        about[p] = min(end, about.get(p, end))
    unit["about"] = dict(sorted(about.items()))


class Library:
    def __init__(self, tree):
        started = time.perf_counter_ns()
        texts = {p: tree.read(p) for p in tree.paths
                 if p == "README.md" or p.startswith("docs/") and p.endswith(".md")}
        units = {p: [dict(u, path=p) for u in markdown_units(p, t)] for p, t in texts.items()}
        documents = [u for p, us in units.items() if p not in GENERATED for u in us]
        self.documents = Ranker(documents)
        self.readme = Ranker(units["README.md"])
        self.map = Ranker([u for p in GENERATED for u in units[p]])
        self.records = Ranker(record_units(tree))
        self.bundle = okf_bundle(tree)
        entries = [line for line in self.bundle["index.md"]["text"].splitlines() if line.startswith("* ")]
        self.okf_index = Ranker([{"text": line, "links": links("index.md", line), "about": {}} for line in entries])
        names, titles = aliases(tree)
        groups = {"document": documents, "map": self.map.units, "record": self.records.units,
                  "okf-entry": self.okf_index.units, "okf": list(self.bundle.values())}
        for group, members in groups.items():
            for i, unit in enumerate(members):
                attribute(unit, names, titles)
                unit["key"] = f"{group}:{i}"
        self.full = {u["key"]: {"text": u["text"], "about": u["about"]} for members in groups.values() for u in members}
        self.build_ns = time.perf_counter_ns() - started

    def guide(self, route, query):
        if route == "okf":  # open the index entry, then the whole concept behind it
            for entry in self.okf_index.rank(query):
                yield entry
                for path in entry["links"]:
                    yield self.bundle[path]
        else:
            yield from getattr(self, "records" if route == "records_only" else route).rank(query)

    def read(self, route, query, budget):
        """Passages in reading order. The last one is cut where the budget ends, and so are its references."""
        if route in ("readme", "fulltext"):
            source = self.readme if route == "readme" else self.documents
            return take(source.rank(query), budget)
        if route == "records_only":
            return take(self.guide(route, query), budget)
        first = take(self.guide(route, query), int(budget * GUIDE_SHARE))
        linked = {p for u in first for p in u["links"]}
        near = self.documents.rank(query, lambda u: u["path"] in linked)
        everywhere = self.documents.rank(query)
        return first + take(alternate(near, everywhere), budget - sum(u["size"] for u in first))


def alternate(a, b):
    done = set()
    for i in range(max(len(a), len(b))):
        for source in (a, b):
            if i < len(source) and id(source[i]) not in done:
                done.add(id(source[i]))
                yield source[i]


def seen(unit, size):
    """What a reader knows after the first characters of a unit: readable text and complete references."""
    text = unit["text"] if size >= len(unit["text"]) else whole(unit["text"][:size])
    return {"text": text, "about": [p for p, end in unit["about"].items() if end <= len(text)]}


def take(units, budget):
    """Read units in order until the budget ends. A page behind a link opens only after its link was read."""
    out, opened = [], set()
    for unit in units:
        if budget <= 0:
            break
        if "behind" in unit and unit["behind"] not in opened:
            continue
        size = min(budget, len(unit["text"]))
        part = seen(unit, size)
        found = [p for p, end in unit["links"].items() if end <= len(part["text"])]
        opened.update(found)
        out.append({"key": unit["key"], "size": size, "links": found, **part})
        budget -= size
    return out


# --- judging -------------------------------------------------------------

MINUS = "\u00ac"  # a sign, as opposed to a hyphen or a range


def plain(text):
    """Normalize, but keep digits apart that were apart and mark every sign.

    A dash before a number is a sign unless a number or a percent sign touches it from the left.
    """
    text = unicodedata.normalize("NFKC", text).lower().replace("〜", "~")
    text = re.sub(r"(?<=\d)[*`]+(?=\d)", " ", text)
    text = re.sub(r"[\u2010-\u2013]", "-", re.sub(r"[*`]", "", text))
    text = re.sub(r"\u2212(?=\d)|(?<![\d%])-(?=\d)", MINUS, text)
    text = re.sub(r"(?<=\d)\s+(?=\d)", "\0", text)
    return re.sub(r"(?<=\d),(?=\d{3})", "", re.sub(r"\s", "", text)).replace("\0", " ")


def has(text, token):
    """Substring match on plain text that neither cuts a number in half nor drops its sign."""
    token = plain(token)
    left = rf"(?<![\d.{MINUS}])" if token[0].isdigit() else ""
    right = r"(?!\.?\d)" if token[-1].isdigit() else ""
    return re.search(left + re.escape(token) + right, text) is not None


def matches(passage, answer):
    """The wording matches: an accepted source and one token of every group.

    This is not a judgement of meaning; "not 497" matches as well as "497".
    """
    text = plain(passage["text"])
    return (not set(passage["about"]).isdisjoint(answer["sources"])
            and all(any(has(text, token) for token in group) for group in answer["need"]))


def label(passage, item):
    """ANSWER or NONE; for an outdated conclusion CURRENT, STALE or NONE."""
    if "stale" not in item:
        return "ANSWER" if matches(passage, item) else "NONE"
    return next((name.upper() for name in ("current", "stale") if matches(passage, item[name])), "NONE")


def verdict(labels, sizes, item):
    """The first passage with a label decides, whether the labels come from wording or from the sheet."""
    at = next((i for i, x in enumerate(labels) if x != "NONE"), None)
    if "stale" in item:
        return {"outcome": "NONE" if at is None else labels[at]}
    return {"stratum": item["stratum"], "document": item["document"], "kind": item["kind"],
            "found": at is not None, "first": at == 0, "characters": sum(sizes if at is None else sizes[:at + 1])}


def run(library, items):
    """Rows, plus every unit read. A row keeps [key, characters read, sources seen] in reading order."""
    rows, units = [], {}
    for item in items:
        query = f"{item['question']} {item['keywords']}"
        for route in ROUTES:
            for budget in BUDGETS:
                started = time.perf_counter_ns()
                passages = library.read(route, query, budget)
                spent = time.perf_counter_ns() - started
                units.update((p["key"], library.full[p["key"]]) for p in passages)
                rows.append({"id": item["id"], "route": route, "budget": budget, "ns": spent,
                             **verdict([label(p, item) for p in passages], [p["size"] for p in passages], item),
                             "passages": [[p["key"], p["size"], p["about"]] for p in passages]})
    return rows, units


def replay(rows, units, items):
    """Judge the saved passages again, without searching. Returns the rows that differ."""
    items, wrong = {i["id"]: i for i in items}, []
    for row in rows:
        item = items[row["id"]]
        read = [seen(units[key], size) for key, size, _ in row["passages"]]
        again = verdict([label(p, item) for p in read], [size for _, size, _ in row["passages"]], item)
        if any(row[k] != v for k, v in again.items()) or [p["about"] for p in read] != [x[2] for x in row["passages"]]:
            wrong.append(row)
    return wrong


def digest(path):
    """SHA-256 of a text file, independent of the line endings of the checkout."""
    return hashlib.sha256(Path(path).read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def identity(panel):
    """What a result belongs to: the corpus, the frozen questions and this program."""
    return {"corpus_commit": panel["corpus_commit"], "panel_sha256": digest(ROOT / PANEL),
            "runner_sha256": digest(__file__)}


def check(result, panel, full):
    """Refuse a result that is incomplete or contradicts itself, the frozen questions or the corpus.

    full holds every unit rebuilt from the frozen corpus. Nothing is searched, so
    this cannot tell whether the routes really read these passages: an edited
    result with recomputed verdicts passes. recorded() and authentic() cover that.
    """
    items, rows, units = panel["questions"] + panel["stale"], result["rows"], result["units"]
    if {k: result.get(k) for k in identity(panel)} != identity(panel):
        raise ValueError("the result belongs to another corpus, panel or program")
    if Counter((r["id"], r["route"], r["budget"]) for r in rows) != Counter(
            (i["id"], route, budget) for i in items for route in ROUTES for budget in BUDGETS):
        raise ValueError("rows are missing, repeated or unknown")
    if units != {key: full.get(key) for r in rows for key, _, _ in r["passages"]}:
        raise ValueError("the saved units differ from the frozen corpus")
    for row in rows:
        keys, sizes = [x[0] for x in row["passages"]], [x[1] for x in row["passages"]]
        if (len(set(keys)) != len(keys) or sum(sizes) > row["budget"]
                or any(not 0 < n <= len(units[k]["text"]) for k, n in zip(keys, sizes))):
            raise ValueError(f"impossible reading in {row['id']} {row['route']} {row['budget']}")
    if replay(rows, units, items):
        raise ValueError("the saved passages do not reproduce the wording matches")
    if result["wording_summary"] != summary(rows) or result["wording_decision"] != decide(rows):
        raise ValueError("the saved decision or summary does not follow from the rows")


def recorded(root, commit, name):
    """A file of the study as committed, which must be the only version in the history of that commit."""
    path = f"{OUTPUT}/{name}"
    history = git(root, "log", "--format=%H", commit, "--", path).split()
    if len(history) != 1:
        raise ValueError(f"{path} has {len(history)} versions in the history of {commit}")
    return json.loads(git(root, "show", f"{commit}:{path}")), history[0]


def authentic(result, library, items):
    """Search again and compare everything but the clock. This never changes a verdict."""
    rows, units = run(library, items)
    timeless = lambda rows: [{k: v for k, v in r.items() if k != "ns"} for r in rows]
    return timeless(rows) == timeless(result["rows"]) and units == result["units"]


# --- meaning -------------------------------------------------------------

def compared(rows):
    return [r for r in rows if r["budget"] == PRIMARY_BUDGET and r["route"] in COMPARED]


def sheet_key(item, text):
    return item["id"] + "-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def sheet(rows, units, items):
    """Every distinct passage of the main comparison, to be labelled by meaning.

    The order comes from a hash; the route, the position and the wording match are left out.
    """
    items, lines = {i["id"]: i for i in items}, {}
    for row in compared(rows):
        item = items[row["id"]]
        for key, size, _ in row["passages"]:
            text = seen(units[key], size)["text"]
            lines[sheet_key(item, text)] = {"question": item["question"], "text": text, "label": None, "reason": None}
    return dict(sorted(lines.items()))


def by_meaning(rows, units, items, labelled):
    """The rows of the main comparison, decided by the labels on the sheet."""
    if sheet(rows, units, items) != {k: dict(v, label=None, reason=None) for k, v in labelled.items()}:
        raise ValueError("the sheet does not belong to this result")
    items, out = {i["id"]: i for i in items}, []
    for key, line in labelled.items():
        allowed = {"CURRENT", "STALE", "NONE"} if "stale" in items[key.split("-")[0]] else {"ANSWER", "NONE"}
        if line["label"] not in allowed or not line["reason"]:
            raise ValueError(f"{key} needs a reason and one label of {sorted(allowed)}")
    for row in compared(rows):
        item = items[row["id"]]
        labels = [labelled[sheet_key(item, seen(units[key], size)["text"])]["label"] for key, size, _ in row["passages"]]
        out.append({k: row[k] for k in ("id", "route", "budget")}
                   | verdict(labels, [size for _, size, _ in row["passages"]], item))
    return out


def conclude(wording, meaning):
    """The registered verdict. The two judgements must agree; otherwise nothing is concluded."""
    return meaning["status"] if meaning["status"] == wording["status"] else "UNRESOLVED"


# --- decision ------------------------------------------------------------

def difference(rows, field, strata, budget=PRIMARY_BUDGET, routes=COMPARED, draws=10_000):
    """Mean over documents of (first route - second route), resampling documents within each stratum."""
    value = {(r["route"], r["id"]): r for r in rows if r["budget"] == budget and "stratum" in r}
    groups = {s: {} for s in strata}
    for (route, key), r in value.items():
        if route == routes[0] and r["stratum"] in groups:
            groups[r["stratum"]].setdefault(r["document"], []).append(
                int(r[field]) - int(value[routes[1], key][field]))
    means = [[statistics.fmean(v) for v in docs.values()] for docs in groups.values()]
    rng = random.Random(507)
    samples = sorted(statistics.fmean([x for g in means for x in rng.choices(g, k=len(g))]) for _ in range(draws))
    return {"difference": statistics.fmean([x for g in means for x in g]),
            "interval95": [samples[int(draws * 0.025)], samples[int(draws * 0.975) - 1]],
            "documents": sum(len(g) for g in means)}


def improvement(d, low, high):
    """d is oriented so that positive is better for the records."""
    if d >= 0.10 and low > 0:
        return "SUPPORTED"
    return "REFUTED" if d <= 0 or high < 0.10 else "UNRESOLVED"


def sign_test(better, worse):
    n = better + worse
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(max(better, worse), n + 1)) / 2 ** n) if n else 1.0


def decide(rows):
    recall = difference(rows, "found", COVERED)
    recall["status"] = improvement(recall["difference"], *recall["interval95"])
    first = difference(rows, "first", COVERED)
    first["status"] = improvement(first["difference"], *first["interval95"])
    outcome = {(r["route"], r["id"]): r["outcome"] == "STALE" for r in rows
               if r["budget"] == PRIMARY_BUDGET and "outcome" in r}
    keys = [k for route, k in outcome if route == "records"]
    better = sum(outcome["fulltext", k] and not outcome["records", k] for k in keys)
    worse = sum(outcome["records", k] and not outcome["fulltext", k] for k in keys)
    p = sign_test(better, worse)
    stale = {"fewer": better, "more": worse, "questions": len(keys), "p": p,
             "status": "REFUTED" if better <= worse else "SUPPORTED" if p < 0.05 else "UNRESOLVED"}
    parts = (recall["status"], first["status"], stale["status"])
    outside = difference(rows, "found", ("DOCUMENT_ONLY",))
    outside["worse"] = outside["difference"] <= -0.10
    return {"status": "SUPPORTED" if set(parts) == {"SUPPORTED"} else
            "REFUTED" if recall["status"] == "REFUTED" else "UNRESOLVED",
            "recall": recall, "first_passage": first, "stale": stale, "document_only_recall": outside}


def summary(rows):
    out = []
    for budget in BUDGETS:
        for route in ROUTES:
            mine = [r for r in rows if r["route"] == route and r["budget"] == budget]
            facts = [r for r in mine if "found" in r]
            line = {"budget": budget, "route": route, "median_ms": statistics.median(r["ns"] for r in mine) / 1e6}
            for name in dict.fromkeys(r["stratum"] for r in facts):
                part = [r for r in facts if r["stratum"] == name]
                line[name] = f"{sum(r['found'] for r in part)}/{len(part)}"
            for name, part in (("counterexamples", [r for r in facts if r["kind"] == "COUNTEREXAMPLE"]), ("all", facts)):
                line[name] = f"{sum(r['found'] for r in part)}/{len(part)}"
            line["first_without_match"] = f"{sum(not r['first'] for r in facts)}/{len(facts)}"
            line["mean_characters"] = round(statistics.fmean(r["characters"] for r in facts))
            line["stale"] = dict(Counter(r["outcome"] for r in mine if "outcome" in r))
            out.append(line)
    return out


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, value, **style):
    with open(path, "x", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, ensure_ascii=False, **style)
        f.write("\n")


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--confirm", action="store_true", help="run the frozen questions once and save the result")
    mode.add_argument("--sheet", metavar="COMMIT", help="write the blank sheet of the committed result")
    mode.add_argument("--conclude", metavar="COMMIT", help="decide from the committed result and labelled sheet")
    mode.add_argument("--verify", metavar="COMMIT", help="after the conclusion: search again and compare")
    args = parser.parse_args(argv)
    panel, folder = read_json(ROOT / PANEL), Path(root) / OUTPUT
    items = panel["questions"] + panel["stale"]
    commit = args.sheet or args.conclude or args.verify
    if args.confirm:
        if git(root, "status", "--porcelain").strip():
            parser.error("--confirm needs a clean checkout")
        if git(root, "log", "--format=%H", "HEAD", "--", OUTPUT).strip() or folder.exists():
            parser.error("the output already exists; the frozen questions run once")
    if commit:
        result, result_commit = recorded(root, commit, "result.json")
    if args.verify:
        recorded(root, commit, "decision.json")
    library = Library(Tree(ROOT, panel["corpus_commit"]))
    if commit:
        check(result, panel, library.full)
    if args.sheet:
        save(folder / "sheet.json", sheet(result["rows"], result["units"], items), indent=1)
    elif args.conclude:
        labelled, sheet_commit = recorded(root, commit, "labelled.json")
        rows = by_meaning(result["rows"], result["units"], items, labelled)
        wording, meaning = decide(result["rows"]), decide(rows)
        save(folder / "decision.json", {
            "status": conclude(wording, meaning), "independent_labels": False, "result_commit": result_commit,
            "labelled_commit": sheet_commit, "meaning_decision": meaning, "wording_decision": wording, "rows": rows},
            indent=1)
    elif args.verify:
        if not authentic(result, library, items):
            raise ValueError("searching again does not give the committed result")
        print("searching again gives the committed result")
    elif args.confirm:
        rows, units = run(library, items)
        result = {"head": git(root, "rev-parse", "HEAD").strip(), **identity(panel),
                  "python": platform.python_version(), "platform": platform.platform(), "build_ns": library.build_ns,
                  "wording_decision": decide(rows), "wording_summary": summary(rows), "rows": rows, "units": units}
        check(result, panel, library.full)
        folder.mkdir(parents=True)
        save(folder / "result.json", result, separators=(",", ":"))
        print("saved; commit and push it now, and label the sheet before looking at the decision")
    else:
        for line in summary(run(library, panel["development"])[0]):
            print(json.dumps(line, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
