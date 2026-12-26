"""Check development findings and the document catalogue, then render two pages.

Generated: docs/research-map.md and docs/document-index.md. The checks compare
references, pinned bytes and quoted numbers. They do not judge the science.
"""
import argparse
import os
from pathlib import Path
import re
import sys

from reproduction.promotions import CONDITIONS, DECISIONS, PROMOTIONS, check_reviews, check_stages
from reproduction.verify_research_registry import (
    REGISTRY, ROOT, _load_json, blob_sha, fields, indexed, issues, local_file, refs, require, sha, string)

FINDINGS = "research/findings.json"
DOCUMENTS = "research/documents.json"
DEVELOPMENT = "research/development_evidence.json"
MAP = "docs/research-map.md"
INDEX = "docs/document-index.md"
PAGES = {MAP: "LogiStream の能力と研究成果", INDEX: "全文書の索引"}
ISSUE_URL = "https://github.com/xmeta/LogiStream/issues/"
PR_URL = "https://github.com/xmeta/LogiStream/pull/"

# Every axis is stated separately so that "not adopted" cannot hide that a
# method was implemented, checked and measured.
AXES = {
    "preregistration": ("事前登録", {"NONE": "なし"}),
    "implementation": ("実装", {"EXPERIMENT_MODULE": "実験用モジュール",
                              "REPRODUCTION_SCRIPT": "再現スクリプト内の試作"}),
    "correctness": ("正しさ", {"CHECKED_IN_SCOPE": "限定範囲で照合済み", "NOT_CHECKED": "未照合"}),
    "performance": ("性能", {"GAIN_AND_REGRESSION": "短縮と退行の両方を計測",
                           "LOGICAL_WORK_ONLY": "論理作業量だけ計測", "NOT_MEASURED": "未計測"}),
    "generalization": ("一般化", {"NOT_TESTED": "未検証"}),
    "replication": ("独立再現", {"NONE_RECORDED": "記録なし"}),
    "adoption": ("採用", {"NOT_ADOPTED": "未採用"}),
    "integration": ("統合", {"OPT_IN": "既定経路の外"}),
}
KINDS = {"WALL_TIME": "壁時計時間", "LOGICAL_WORK": "論理作業量", "ROW_BUILDS": "行構築数",
         "RETAINED_BYTES": "証拠容器のバイト数", "RETAINED_REFERENCES": "保持した出典番号数",
         "AGREEMENT": "照合件数"}
RELATIONS = {"BUILDS_ON": "土台", "EXTENDS_IDEA": "考え方を拡張", "ADDRESSES": "反例に対処"}
OUTCOMES = {"RESOLVED_IN_SCOPE": "範囲内で解消", "PARTIAL": "一部だけ対処"}
SUPERSEDED = "（後継あり）"
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers(text):
    return {n.rstrip(",").replace(",", "") for n in NUMBER.findall(text)}


def quoted(claim, quotes, report, label):
    require(type(quotes) is list and bool(quotes), f"{label}: quote required")
    for quote in quotes:
        string(quote, label)
        require(quote in report, f"{label}: quote not found in report: {quote}")
    missing = numbers(claim) - numbers(" ".join(quotes))
    require(not missing, f"{label}: number not in quoted source: {', '.join(sorted(missing))}")


def texts(values, label):
    require(type(values) is list and bool(values), f"{label}: nonempty list required")
    for value in values:
        string(value, label)


def check_findings(root, data, registry):
    fields(data, "schema_version scope capabilities findings", "findings")
    require(type(data["schema_version"]) is int and data["schema_version"] == 1, "findings: unsupported schema")
    string(data["scope"], "findings")
    findings = indexed(data["findings"], "id", "F-", "findings")
    evidence = {r["id"] for r in registry["experiments"]}
    counterexamples, reports = {}, set()
    for k, row in findings.items():
        fields(row, "id title problem issues pull_request integrated_commit report implementation tests results "
                    "status measurements counterexamples limits relations", k)
        string(row["title"], k)
        string(row["problem"], k)
        issues(row["issues"], k)
        issues([row["pull_request"]], k)
        sha(row["integrated_commit"], k)
        fields(row["report"], "path blob_sha", k)
        path = row["report"]["path"]
        report = local_file(root, path)
        require(path not in reports, f"{k}: duplicate report: {path}")
        reports.add(path)
        require(blob_sha(report) == row["report"]["blob_sha"],
                f"{k}: report changed; review this finding, then update its blob_sha: {path}")
        text = report.read_text(encoding="utf-8")
        require(type(row["implementation"]) is dict and bool(row["implementation"]), f"{k}: implementation required")
        for name, pin in row["implementation"].items():
            local_file(root, name)
            sha(pin, f"{k} implementation")
        texts(row["tests"], f"{k} tests")
        for name in row["tests"]:
            local_file(root, name)
            require(re.fullmatch(r"tests/test_[a-z0-9_]+\.py", name) is not None, f"{k}: not a test file: {name}")
        require(type(row["results"]) is dict and bool(row["results"]), f"{k}: saved results required")
        for name, pin in row["results"].items():
            require(blob_sha(local_file(root, name)) == pin, f"{k}: saved result changed: {name}")
        cited = {"results/" + name for name in re.findall(r"\]\(\.\./results/([^)#]+)\)", text)}
        require(cited <= set(row["results"]), f"{k}: results linked by the report are missing: "
                + ", ".join(sorted(cited - set(row["results"]))))
        fields(row["status"], " ".join(AXES), f"{k} status")
        for axis, (_, allowed) in AXES.items():
            require(type(row["status"][axis]) is str and row["status"][axis] in allowed, f"{k}: {axis} not allowed for a development finding")
        require(type(row["measurements"]) is list and bool(row["measurements"]), f"{k}: measurements required")
        for m in row["measurements"]:
            fields(m, "kind condition result quote" + (" source" if type(m) is dict and "source" in m else ""),
                   f"{k} measurement")
            require(m["kind"] in KINDS, f"{k}: unknown measurement kind")
            source = m.get("source")
            require(source is None or source in row["tests"], f"{k}: measurement source must be one of its tests")
            string(m["condition"], k)
            string(m["result"], k)
            quoted(m["result"], m["quote"],
                   local_file(root, source).read_text(encoding="utf-8") if source else text, k)
        kinds = {m["kind"] for m in row["measurements"]}
        performance = row["status"]["performance"]
        require((performance == "GAIN_AND_REGRESSION") == ("WALL_TIME" in kinds)
                and (performance != "LOGICAL_WORK_ONLY" or "LOGICAL_WORK" in kinds),
                f"{k}: performance status does not match its measurements")
        require((row["status"]["correctness"] == "CHECKED_IN_SCOPE") == ("AGREEMENT" in kinds),
                f"{k}: correctness status needs an AGREEMENT record")
        cases = indexed(row["counterexamples"], "id", "C", f"{k} counterexamples")
        for c in cases.values():
            fields(c, "id text quote" + (" followup" if "followup" in c else ""), f"{k} counterexample")
            string(c["text"], k)
            quoted(c["text"], c["quote"], text, f"{k} {c['id']}")
            if "followup" in c:
                after = c["followup"]
                fields(after, "outcome text quote", f"{k} {c['id']} followup")
                require(after["outcome"] in OUTCOMES, f"{k}: unknown outcome")
                string(after["text"], k)
                quoted(after["text"], after["quote"], text, f"{k} {c['id']} followup")
        counterexamples[k] = set(cases)
        texts(row["limits"], f"{k} limits")

    graph = {}
    for k, row in findings.items():
        require(type(row["relations"]) is list, f"{k}: relations must be a list")
        seen = set()
        for rel in row["relations"]:
            require(type(rel) is dict and rel.get("type") in RELATIONS, f"{k}: unknown relation")
            target = rel.get("to")
            string(target, k)
            if rel["type"] == "ADDRESSES":
                fields(rel, "type to counterexample outcome", f"{k} relation")
                require(rel["counterexample"] in counterexamples.get(target, ()),
                        f"{k}: unknown counterexample {target} {rel['counterexample']}")
                require(rel["outcome"] in OUTCOMES, f"{k}: unknown outcome")
            else:
                fields(rel, "type to", f"{k} relation")
                if target.startswith("docs/"):
                    local_file(root, target)
                else:
                    require(target in findings or target in evidence, f"{k}: unknown reference {target}")
            key = (rel["type"], target, rel.get("counterexample"))
            require(key not in seen, f"{k}: duplicate relation")
            seen.add(key)
            if target in findings:
                graph.setdefault(k, set()).add(target)
    done = set()
    while len(done) < len(findings):
        ready = [k for k in findings if k not in done and graph.get(k, set()) <= done]
        require(bool(ready), "findings: relation cycle: " + ", ".join(sorted(set(findings) - done)))
        done.update(ready)

    capabilities = indexed(data["capabilities"], "id", "CAP-", "capabilities")
    claims = {r["id"] for r in registry["claims"]}
    used_claims, used_findings = [], []
    for k, row in capabilities.items():
        fields(row, "id title now claims findings documents open", k)
        string(row["title"], k)
        string(row["now"], k)
        refs(row["claims"], claims, k)
        refs(row["findings"], findings, k)
        require(type(row["documents"]) is list, f"{k}: documents must be a list")
        for name in row["documents"]:
            local_file(root, name)
        used_claims += row["claims"]
        used_findings += row["findings"]
        require(type(row["open"]) is list and bool(row["open"]), f"{k}: open questions required")
        for item in row["open"]:
            fields(item, "question issues", f"{k} open question")
            string(item["question"], k)
            issues(item["issues"], k)
    for label, used, expected in (("claim", used_claims, claims), ("finding", used_findings, set(findings))):
        require(len(used) == len(set(used)), f"capabilities: {label} listed twice")
        require(set(used) == expected, f"capabilities: {label} not in any capability: "
                + ", ".join(sorted(expected - set(used))))
    return findings


def check_documents(root, data):
    fields(data, "schema_version areas kinds titles superseded documents", "documents")
    require(type(data["schema_version"]) is int and data["schema_version"] == 1, "documents: unsupported schema")
    for group in ("areas", "kinds", "titles", "superseded", "documents"):
        require(type(data[group]) is dict, f"documents: {group} must be an object")
    for group in ("areas", "kinds", "titles"):
        for label in data[group].values():
            string(label, f"documents {group}")
    listed = data["documents"]
    present = {p.relative_to(root).as_posix() for p in (root / "docs").rglob("*.md")} - {MAP, INDEX}
    require(not present - set(listed), f"document not catalogued; add it to {DOCUMENTS}: "
            + ", ".join(sorted(present - set(listed))))
    require(not set(listed) - present, "catalogued document missing: " + ", ".join(sorted(set(listed) - present)))
    require(set(data["titles"]) <= set(listed), "documents: title for an unknown document")
    for path, entry in data["superseded"].items():
        label = f"{path} superseded"
        require(path in listed, f"{label}: unknown document")
        fields(entry, "until by", label)
        string(entry["until"], f"{label} until")
        texts(entry["by"], f"{label} by")
        text = local_file(root, path).read_text(encoding="utf-8")
        for name in entry["by"]:
            require(name in listed or name in (MAP, INDEX), f"{label}: unknown successor {name}")
            require(name != path and name not in data["superseded"], f"{label}: {name} is not current")
            require(f"]({relative(name, path)})" in text, f"{label}: add a link to {name} in the document")
    out = {}
    for path, entry in listed.items():
        require(type(entry) is list and len(entry) == 2 and entry[0] in data["areas"] and entry[1] in data["kinds"],
                f"{path}: expected [area, kind]")
        heading = re.search(r"^# +(.+?)\s*$", local_file(root, path).read_text(encoding="utf-8"), re.M)
        title = data["titles"].get(path) or (heading and heading[1])
        require(bool(title), f"{path}: no heading; add a title to {DOCUMENTS}")
        out[path] = (entry[0], entry[1], title + (SUPERSEDED if path in data["superseded"] else ""))
    return out


def relative(path, page):
    return os.path.relpath(path, os.path.dirname(page)).replace(os.sep, "/")


def link(text, path, page):
    text = text.replace("[", "\\[").replace("]", "\\]")
    return f"[{text}]({relative(path, page)})"


def cell(text):
    return text.replace("|", "\\|").replace("\n", " ")


def issue_links(values):
    return " ".join(f"[#{n}]({ISSUE_URL}{n})" for n in values)


def table(head, rows):
    return ["|" + "|".join(head) + "|", "|" + "---|" * len(head)] + ["|" + "|".join(r) + "|" for r in rows]


def notice(sources):
    return ("<!-- 自動生成。手で編集せず、" + "・".join(sources)
            + " を直してから python -m reproduction.render_research_map --write を実行する。 -->")


def render_map(root, data, registry, documents, reviews, superseded):
    findings = {r["id"]: r for r in data["findings"]}
    claims = {r["id"]: r for r in registry["claims"]}
    papers = {r["claim"]: r for r in registry["paper_mapping"]}
    experiments = {r["id"]: r for r in registry["experiments"]}
    home = {f: cap["id"] for cap in data["capabilities"] for f in cap["findings"]}

    old = {k for k, row in findings.items() if row["report"]["path"] in superseded}
    changed = {k: [n for n, pin in row["implementation"].items() if blob_sha(local_file(root, n)) != pin]
               for k, row in findings.items()}

    def finding_title(k):
        return findings[k]["title"] + (SUPERSEDED if k in old else "")

    def finding_link(k):
        return f"[{finding_title(k)}](#{k.lower()})"

    out = ["# LogiStream の能力と研究成果", "", notice([FINDINGS, REGISTRY, DOCUMENTS, PROMOTIONS]), "",
           "何ができ、どこまで確かめ、何が未解決かをまとめる。判定と採否の正本は[研究台帳](../research/README.md)で、"
           "このページは判定を追加しない。文書の一覧は[全文書の索引](document-index.md)にある。", "",
           "「開発成果」は事前登録の無い探索的な実験で、限られた条件の観察を示す。"
           "条件・分母・単位が異なるため、数値どうしの足し算や掛け算はできない。", "",
           "### 読むための用語", "",
           "- **始点・終点**: 到達性の問い「A から B へ行けるか」の A と B。",
           "- **行**: 一つの始点から到達できる終点を、証拠とともに調べた結果。残しておくと同じ始点の問いに使い回せる。",
           "- **版差分**: 公開データの連続する二つの版の間で追加・撤回された関係。ENVO と PATO は使った公開オントロジー。",
           "- **列**: グラフ・照会条件・容量・乱数などの組み合わせ一つ分の測定。複数の列が同じグラフを共有するので、"
           "独立したデータの数ではない。",
           "- **時間比**: 対照を1とした所要時間。1未満なら速い。",
           "- **FIFO・LRU**: 上限に達したとき、古く入れた順・長く使っていない順に捨てる方式。",
           "- **台帳の判定**: OBSERVED は観察、SUPPORTED は事前基準で支持、REFUTED は反証、UNRESOLVED は未決、"
           "PROPOSED は提案、POLICY は方針。", "", "## 能力の一覧", ""]
    out += table(["能力", "台帳の主張", "開発成果", "未解決の問い"], [
        [f"[{c['title']}](#{c['id'].lower()})", str(len(c["claims"])), str(len(c["findings"])),
         "<br>".join(cell(o["question"]) + " " + issue_links(o["issues"]) for o in c["open"])]
        for c in data["capabilities"]])
    for cap in data["capabilities"]:
        out += ["", f'<a id="{cap["id"].lower()}"></a>', f"## {cap['title']}", "", cap["now"], ""]
        out += table(["主張", "判定", "内容"], [
            [f"[{k}]({os.path.relpath(papers[k]['path'], 'docs')}#{papers[k]['anchor']})", claims[k]["status"],
             cell(claims[k]["statement"])] for k in cap["claims"]])
        if cap["findings"]:
            out += ["", "開発成果: " + "、".join(finding_link(k) for k in cap["findings"])]
        if cap["documents"]:
            out += ["", "関連する文書: " + "、".join(link(documents[d][2], d, MAP) for d in cap["documents"])]

    out += ["", "## 開発成果の状態", "",
            "採用されていないことは、未実装や未計測を意味しない。軸ごとに読む。"
            "「統合後の変更」は、成果を統合した版と現在の実装ファイルの内容を比べる。変更があれば数値を確認し直す必要があるが、"
            "それだけで結論が誤りになるわけではない。呼び出し先の変更は検出しない。", ""]
    out += table(["成果"] + [label for label, _ in AXES.values()] + ["統合後の変更"], [
        [finding_link(k)] + [allowed[row["status"][axis]] for axis, (_, allowed) in AXES.items()]
        + ["あり" if changed[k] else "なし"]
        for k, row in findings.items()])

    out += ["", "## 限定成果への昇格の審査", "",
            f"開発成果 {len(findings)} 件のうち {len(reviews)} 件を[昇格の手順](promotion.md)で審査した。"
            "昇格しても採用や仮説の判定にはならない。", ""]
    if reviews:
        out += table(["成果", "結論", "満たさない条件", "理由", "再審査の条件"], [
            [finding_link(k), DECISIONS[row["decision"]],
             "、".join(CONDITIONS[c] for c, item in row["conditions"].items() if not item["met"]) or "なし",
             cell(row["reason"]), cell(row["next"])] for k, row in reviews.items()])

    out += ["", "## 成果どうしの関係", "",
            "矢印は土台から発展先へ向かう。点線は考え方だけの拡張を示す。"
           "隣り合う方式の組み合わせは一部を測定した。"
           "短絡判定と行の優先による回答の生成から、差分検査・保持・共有による検査までを通した構成と、"
           "同じ条件での単独・組み合わせ・除去の比較は未測定で、[#505](" + ISSUE_URL + "505) で扱う。", "",
            "```mermaid", "flowchart LR"]
    nodes = {}

    def node(target):
        if target not in nodes:
            nodes[target] = f"n{len(nodes)}"
            label = documents[target][2] if target in documents else finding_title(target) if target in findings else (
                documents[experiments[target]["path"]][2])
            out.append(f'  {nodes[target]}["{label.replace('"', "'")}"]')
        return nodes[target]

    for k, row in findings.items():
        for rel in row["relations"]:
            if rel["type"] != "ADDRESSES":
                source, dest = node(rel["to"]), node(k)
                out.append(f"  {source} {'-.->' if rel['type'] == 'EXTENDS_IDEA' else '-->'} {dest}")
    out += ["```", "", "## 反例と対処", ""]
    fixes = {}
    for k, row in findings.items():
        for c in row["counterexamples"]:
            if "followup" in c:
                after = c["followup"]
                fixes[k, c["id"]] = [f"同じ報告の追試: {OUTCOMES[after['outcome']]}。{cell(after['text'])}"]
    for k, row in findings.items():
        for rel in row["relations"]:
            if rel["type"] == "ADDRESSES":
                fixes.setdefault((rel["to"], rel["counterexample"]), []).append(
                    f"{finding_link(k)}: {OUTCOMES[rel['outcome']]}")
    out += table(["成果", "反例・退行", "その後の対処"], [
        [finding_link(k), cell(c["text"]),
         "<br>".join(fixes.get((k, c["id"]), [])) or "記録なし"]
        for k, row in findings.items() for c in row["counterexamples"]])

    out += ["", "## 開発成果の詳細"]
    for k, row in findings.items():
        out += ["", f'<a id="{k.lower()}"></a>', f"### {finding_title(k)}", "", f"{row['problem']}。", "",
                f"`{k}` · {link('報告', row['report']['path'], MAP)} · "
                + "、".join(link(Path(p).name, p, MAP) for p in [*row["implementation"], *row["tests"]])
                + f" · [PR #{row['pull_request']}]({PR_URL}{row['pull_request']}) · {issue_links(row['issues'])}"
                + f" · [能力](#{home[k].lower()})", ""]
        if k in old:
            entry = superseded[row["report"]["path"]]
            out += [f"**後継あり**（{entry['until']}）: "
                    + "、".join(link(documents[n][2] if n in documents else PAGES[n], n, MAP) for n in entry["by"]), ""]
        if changed[k]:
            out += ["**統合後に変更された実装**: " + "、".join(link(Path(n).name, n, MAP) for n in changed[k])
                    + "。下の数値は変更前の版のもの。", ""]
        out += table(["指標", "条件と対照", "報告された結果"], [
            [KINDS[m["kind"]], cell(m["condition"]), cell(m["result"])] for m in row["measurements"]])
        out += ["", "確かめていないこと・前提: " + "。".join(row["limits"]) + "。", "",
                "測定記録: " + "、".join(link(Path(p).name, p, MAP) for p in row["results"])]
    return "\n".join(out) + "\n"


def render_index(root, documents, catalogue, data, registry, development):
    finding = {r["report"]["path"]: r["id"] for r in data["findings"]}
    evidence = {r["path"]: r["id"] for r in registry["experiments"]}
    boundary = {name for row in development["rows"] for name in row["files"]}

    def record(path):
        known = [f"台帳 {evidence[path]}"] if path in evidence else []
        if path in finding:
            known.append(f"[開発成果 {finding[path]}](research-map.md#{finding[path].lower()})")
        if path in catalogue["superseded"]:
            entry = catalogue["superseded"][path]
            known.append(f"{entry['until']}。後継: " + "、".join(
                f"「{documents[n][2] if n in documents else PAGES[n]}」" for n in entry["by"]))
        return "<br>".join(known) or ("境界試験の記録" if path in boundary else ("未登録" if documents[path][1] in ("DEV", "RESULT") else "—"))

    unlisted = [p for p in documents if record(p) == "未登録"]
    used = {p for c in data["capabilities"] for p in c["documents"]}
    used |= {rel["to"] for row in data["findings"] for rel in row["relations"]}
    waiting = {"能力マップか既存の成果から参照されている": 0, "保存結果へのリンクがある": 0, "それ以外": 0}
    for p in unlisted:
        if documents[p][1] == "DEV":
            linked = "](../results/" in (root / p).read_text(encoding="utf-8")
            waiting[list(waiting)[0 if p in used else 1 if linked else 2]] += 1
    out = ["# 全文書の索引", "", notice([DOCUMENTS, FINDINGS, REGISTRY, DEVELOPMENT]), "",
           f"`docs/` の {len(documents)} 文書を領域ごとに並べる。まず[能力と研究成果](research-map.md)を読むと、全体の中での位置が分かる。", "",
           f"「成果の記録」は、構造化した記録の有無だけを示す。「未登録」の {len(unlisted)} 件は本文を読む必要があり、"
           "実験が未実施・不成功という意味ではない。索引への掲載は査読や採用を意味しない。", "",
           f"このうち開発記録は {sum(waiting.values())} 件ある。次の順に内容を確かめて[開発成果](research-map.md)へ登録する。"
           "登録した成果を台帳へ進めるときは、下の一覧にある昇格の手順に従う。", ""]
    out += table(["順", "未登録の開発記録", "残り"], [
        [str(n), label, f"{count}件"] for n, (label, count) in enumerate(waiting.items(), 1)]) + [""]
    for area, label in catalogue["areas"].items():
        rows = [(p, v) for p, v in documents.items() if v[0] == area]
        out += [f"## {label}（{len(rows)}件）", ""]
        out += table(["文書", "種別", "成果の記録"], [
            [link(cell(v[2]), p, INDEX), catalogue["kinds"][v[1]], record(p)] for p, v in sorted(rows)])
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def build(root):
    registry = _load_json(root / REGISTRY, REGISTRY)
    data = _load_json(root / FINDINGS, FINDINGS)
    catalogue = _load_json(root / DOCUMENTS, DOCUMENTS)
    development = _load_json(root / DEVELOPMENT, DEVELOPMENT)
    promotions = _load_json(root / PROMOTIONS, PROMOTIONS)
    documents = check_documents(root, catalogue)
    findings = check_findings(root, data, registry)
    reviews = check_reviews(root, promotions, findings)
    check_stages(root, catalogue["documents"], findings, reviews, registry)
    pages = {MAP: render_map(root, data, registry, documents, reviews, catalogue["superseded"]),
             INDEX: render_index(root, documents, catalogue, data, registry, development)}
    readme = (root / "README.md").read_text(encoding="utf-8")
    for page in pages:
        require(f"({page})" in readme, f"README.md: link to {page} is missing")
    return pages, len(data["findings"]), len(documents)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--write", action="store_true", help="regenerate the two pages")
    args = parser.parse_args()
    try:
        pages, findings, documents = build(args.root)
        for name, text in pages.items():
            path = args.root / name
            if args.write:
                path.write_text(text, encoding="utf-8", newline="\n")
            else:
                require(path.is_file() and path.read_text(encoding="utf-8") == text,
                        f"{name} is out of date; run: python -m reproduction.render_research_map --write")
    except (ValueError, TypeError, KeyError, OSError) as error:
        print(f"research map FAIL: {error}", file=sys.stderr)
        return 1
    print(f"research map PASS: {findings} development findings, {documents} catalogued documents")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
