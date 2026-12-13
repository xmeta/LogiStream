"""Render selected v0.2 result tables from registry-pinned, saved JSON.

No experiment execution, dependency install, or evidence mutation.
"""
import argparse
import json
import math
from pathlib import Path
import re
import sys

from reproduction.verify_research_registry import ROOT, load, validate, local_file, require, unique_object, blob_sha

PAPER = "docs/LogiStream_Paper_v02_ja.md"
TABLES = {
    "frontier": ("E-FRONTIER", "results/system-frontier/manifest.json"),
    "role": ("E-ROLE", "results/role-minimum.json"),
    "stage-b": ("E-STAGEB", "results/stage-b/decision.json"),
    "transfer": ("E-TRANSFER", "results/transfer-v2.json"),
    "envo": ("E-ENVO", "results/envo-revisions-v1.json"),
}


# Generated results belong to specific claim ranges and numbered sections.
# A complete marker block must not be movable to another claim or section.
TABLE_PLACEMENT = {
    "frontier": ("10.19", "LS-FRONTIER"),
    "role": ("10.19", "LS-ROLE"),
    "stage-b": ("10.20", "LS-CD"),
    "transfer": ("10.21", "LS-TRANSFER"),
    "envo": ("10.21", "LS-ENVO"),
}


def check_placement(text, name, start, end):
    require(name in TABLE_PLACEMENT, f"{name}: missing placement contract")
    section, claim = TABLE_PLACEMENT[name]
    anchor = f'<a id="{claim}"></a>'
    require(text.count(anchor) == 1, f"{name}: missing or duplicate claim anchor")
    match = re.search(r"^" + re.escape(anchor) + r"\n### " + re.escape(claim)
                      + r" — [A-Z]+$", text, re.MULTILINE)
    require(match is not None, f"{name}: missing claim heading")
    headings = list(re.finditer(r"^(#{1,6}) .+$", text, re.MULTILINE))
    parents = [h for h in headings if h.start() < match.start() and len(h[1]) <= 2]
    require(bool(parents) and parents[-1][0].startswith(f"## {section} "),
            f"{name}: wrong section")
    following = [h.start() for h in headings if h.start() >= match.end()]
    boundary = min(following, default=len(text))
    # A following claim anchor immediately precedes its heading. Exclude
    # that anchor too rather than permitting a block inside its marker.
    following_anchors = [a.start() for a in re.finditer(
        r'^<a id="LS-[A-Z0-9-]+"></a>$', text, re.MULTILINE)
        if a.start() >= match.end()]
    boundary = min([boundary, *following_anchors])
    require(match.end() <= start < end <= boundary, f"{name}: wrong claim placement")


def number(value):
    require(type(value) in (int, float) and math.isfinite(value), "invalid numeric result")
    return value


def count(value):
    require(type(value) is int and value >= 0, "invalid count")
    return value


def probability(value):
    value = number(value)
    require(0 <= value <= 1, "invalid probability")
    return value


def pct(value):
    return f"{100 * probability(value):.2f}%"


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    lines.extend("| " + " | ".join(map(str, row)) + " |" for row in rows)
    return "\n".join(lines)


def frontier(data):
    rows = []
    for route, label in (("scan", "全探索"), ("witness", "最短"), ("reuse", "再利用"), ("transformer", "Transformer案内"), ("gated", "Gated Delta案内"), ("compact", "圧縮役割案内")):
        cells = []
        for workload in ("single", "repeat", "vary", "revoke"):
            r = data["summary"][workload]["routes"][route]
            p50, correct, n = number(r["p50"]), count(r["time_correct"]), count(r["n"])
            require(p50 >= 0 and 0 <= correct <= n and n > 0, "invalid frontier cell")
            cells.append(f"{p50:.2f} / {correct}/{n}")
        rows.append([label, *cells])
    return table(["方式", "単発", "反復", "始点変更", "撤回"], rows)


def role(data):
    rows = []
    for key, name in (("independent", "独立"), ("correlated", "相関")):
        for mode, label in (("role", "役割別"), ("minimum", "最小干渉")):
            vals = data["summary"][key]["means"][mode]
            require(len(vals) == 3, "invalid role metrics")
            rows.append([name, label, *(pct(x) for x in vals)])
    return table(["キー", "割当", "同分布", "未知組", "32書込"], rows)


def stage_b(data):
    rows = []
    for key in ("G", "H", "I"):
        r = data["cells"][key]
        rows.append([key, count(r["budget"]), count(r["positives"]), *(pct(r[m]) for m in ("w0_accuracy", "cd_accuracy", "w_margin_accuracy", "slice_accuracy"))])
    low, high = map(number, data["ci95_pt"])
    estimate = number(data["primary_difference_pt"])
    threshold = number(data["threshold_pt"])
    require(low <= estimate <= high, "invalid primary interval")
    status = data["status"]
    expected = "SUPPORTED" if low > threshold else "REFUTED" if high < threshold else "UNRESOLVED"
    require(status == expected and count(data["wrong_decided_all_rows"]) == 0, "invalid Stage B decision or wrong decided rows")
    return table(["セル", "予算", "肯定例数", "w=0", "CD", "w_margin", "slice"], rows) + (
        f"\n\n一次差: {estimate:+.2f}ポイント、95%区間 [{low:+.2f}, {high:+.2f}]、"
        f"事前基準: {threshold:+.0f}ポイント、判定: **{status}**。誤った確定判定: {data['wrong_decided_all_rows']}。"
    )


def transfer(data):
    rows = data["rows"]
    require(type(rows) is list and bool(rows), "empty transfer rows")
    keys = [(r["panel"], count(r["index"])) for r in rows]
    require(len(set(keys)) == len(keys), "duplicate transfer row")
    def verified(row, name):
        variant = row[name]
        if variant["reason"] is not None:
            return False
        branches = count(variant["branches"])
        proofs = count(variant["scan"]["verified"])
        require(branches > 0 and proofs <= branches, "invalid transfer branch count")
        return proofs == branches
    groups = []
    for panel in sorted({p for p, _ in keys}):
        subset = [r for r in rows if r["panel"] == panel]
        groups.append([panel, len(subset), sum(verified(r, "base") for r in subset), sum(verified(r, "expanded") for r in subset)])
    groups.append(["計", len(rows), sum(row[2] for row in groups), sum(row[3] for row in groups)])
    return table(["パネル", "全件", "初回文法の検査済み", "拡張文法の検査済み"], groups)


def envo(data):
    sources, rows = data["sources"], data["rows"]
    require(len(sources) == len(rows) > 0, "ENVO version mismatch")
    output = []
    for source, row in zip(sources, rows):
        date = source[0]
        require(type(date) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date), "invalid ENVO version")
        output.append([date, *(count(row[m]) for m in ("nodes", "edges", "reachable", "lost", "gained", "questions", "positives", "spurious"))])
    return table(["版", "頂点", "辺", "到達対", "減少", "増加", "質問", "肯定", "余分な到達対"], output)


RENDERERS = {"frontier": frontier, "role": role, "stage-b": stage_b, "transfer": transfer, "envo": envo}


def render(root, registry):
    records = {r["id"]: r for r in registry["experiments"]}
    output = {}
    for name, (evidence, path) in TABLES.items():
        record = records[evidence]
        require(record["kind"] == "RESULT_REPORT", f"{name}: not result evidence")
        require(sum(a["path"] == path for a in record["artifacts"]) == 1, f"{name}: source not pinned")
        data = json.loads(local_file(root, path).read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        output[name] = RENDERERS[name](data)
    return output


def synchronize(text, blocks, write=False):
    markers = re.findall(r"<!-- research-table:(start|end):([a-z-]+) -->", text)
    expected = sorted((kind, name) for name in blocks for kind in ("start", "end"))
    require(sorted(markers) == expected, "missing, duplicate or unknown table marker")
    require(len(re.findall(r"<!-- research-table:", text)) == len(expected), "malformed marker")
    spans = []
    for name, block in blocks.items():
        start = f"<!-- research-table:start:{name} -->"
        end = f"<!-- research-table:end:{name} -->"
        begin = text.index(start) + len(start)
        finish = text.index(end)
        require(begin <= finish, f"{name}: reversed markers")
        spans.append((begin, finish, "\n\n" + block + "\n\n", name))
    spans.sort()
    require(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), "nested or overlapping tables")
    for begin, finish, block, name in spans:
        start = f"<!-- research-table:start:{name} -->"
        end = f"<!-- research-table:end:{name} -->"
        check_placement(text, name, begin - len(start), finish + len(end))
    for begin, finish, block, name in reversed(spans):
        if not write:
            require(text[begin:finish] == block, f"{name}: stale generated table")
        else:
            text = text[:begin] + block + text[finish:]
    return text


HISTORICAL_INVENTORY = "research/historical_inventory.json"
HISTORICAL_PAPER = "docs/LogiStream_Paper_ja.md"


def historical_items(text):
    propositions = []
    sections = []
    for i, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^(?:\*\*命題([0-9]+)（([^）]+)）|#{1,6} [0-9.]+ 命題([0-9]+)：(.+)$)", line)
        if match:
            ident, title = (match.group(1), match.group(2)) if match.group(1) else (match.group(3), match.group(4))
            propositions.append({"id": "P-" + ident, "title": title, "source_line": i, "review_status": "NOT_REASSESSED"})
        match = re.match(r"^## (10\.[0-9]+) (.+)$", line)
        if match:
            sections.append({"section": match.group(1), "title": match.group(2), "source_line": i, "review_status": "NOT_REASSESSED"})
    propositions.sort(key=lambda p: int(p["id"][2:]))
    return propositions, sections


def span(text, start, end):
    require(text.count(start) == 1 and text.count(end) == 1, "ambiguous preserved section boundaries")
    i, j = text.index(start), text.index(end)
    require(i < j, "reversed preserved section")
    return text[i:j]


def check_historical(root, paper):
    inventory = json.loads(local_file(root, HISTORICAL_INVENTORY).read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    require(set(inventory) == {"schema_version", "source", "blob_sha", "propositions", "experimental_sections"}, "invalid historical inventory")
    require(type(inventory["schema_version"]) is int and inventory["schema_version"] == 1 and inventory["source"] == HISTORICAL_PAPER, "invalid historical inventory version/source")
    source = local_file(root, HISTORICAL_PAPER)
    require(blob_sha(source) == inventory["blob_sha"], "historical paper blob mismatch")
    old = source.read_text(encoding="utf-8")
    props, sections = historical_items(old)
    require([p["id"] for p in props] == [f"P-{n}" for n in range(1, 20)], "historical proposition coverage mismatch")
    require([s["section"] for s in sections] == [f"10.{n}" for n in range(1, 18)], "historical experiment section coverage mismatch")
    require(props == inventory["propositions"] and sections == inventory["experimental_sections"], "historical inventory mismatch")
    require(span(old, "# 4. Semantic Compiler", "# 9. 計算量・メモリ・実装設計") ==
            span(paper, "# 4. Semantic Compiler", "## 8.5 認識論的信頼"), "inherited mathematical sections changed")
    require(span(old, "# 10. 予備数値実験", "# 11. 本格評価計画") ==
            span(paper, "# 10. 予備数値実験", "## 10.18 Phase 2–5"), "inherited experimental sections changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--write", action="store_true", help="update only the generated blocks of the v0.2 paper")
    args = parser.parse_args()
    try:
        registry = load(args.root)
        validate(args.root, registry)
        blocks = render(args.root, registry)
        path = local_file(args.root, PAPER)
        text = path.read_text(encoding="utf-8")
        check_historical(args.root, text)
        result = synchronize(text, blocks, args.write)
        if args.write and result != text:
            path.write_text(result, encoding="utf-8", newline="\n")
    except (ValueError, TypeError, KeyError, IndexError, OSError, OverflowError) as error:
        print(f"paper tables FAIL: {error}", file=sys.stderr)
        return 1
    print(f"paper tables PASS: {len(blocks)} pinned-source tables")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
