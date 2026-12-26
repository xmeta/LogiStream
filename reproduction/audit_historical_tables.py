"""Read-only audit of selected inherited v0.1 numeric tables against archived JSON.

No timing rerun, paper rewrite, or claim of mathematical/scientific validity.
"""
import json
import re
import sys
from statistics import mean

from reproduction.render_paper_tables import HISTORICAL_PAPER, PAPER, check_historical, number, count, probability
from reproduction.verify_research_registry import ROOT, local_file, blob_sha, require, unique_object

PINS = "research/historical_results.json"
SECTIONS = ("10.2", "10.4", "10.5", "10.7", "10.8", "10.9", "10.10", "10.11", "10.12", "10.13", "10.14", "10.15")
SOURCES = ("results", "structured_results", "reasoning_results", "compositional_results", "block_results", "demand_results", "routing_results", "budget_results", "evidence_results", "hourglass_results", "cpu_benchmark_results")


def one(rows, **keys):
    matches = [r for r in rows if all(r.get(k) == v for k, v in keys.items())]
    require(len(matches) == 1, f"missing or duplicate result: {keys}")
    return matches[0]


def p(value, suffix=""):
    return f"{100 * probability(value):.2f}{suffix}"


def fixed(value, digits):
    return f"{number(value):.{digits}f}"


def integer(value):
    return f"{count(value):,}"


def section_tables(text, section):
    pattern = rf"^## {re.escape(section)} .*$"
    headings = list(re.finditer(pattern, text, re.M))
    require(len(headings) == 1, f"{section}: missing or ambiguous section")
    start = headings[0].end()
    end = re.search(r"^#{1,2} ", text[start:], re.M)
    body = text[start:start + end.start()] if end else text[start:]
    tables = []
    current = []
    for line in body.splitlines():
        if line.startswith("|") and line.endswith("|"):
            current.append([c.strip() for c in line[1:-1].split("|")])
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    require(all(len(t) >= 3 and len(t[0]) == len(t[1])
                and all(re.fullmatch(r":?-{3,}:?", c) for c in t[1]) for t in tables),
            f"{section}: invalid Markdown table")
    return [(t[0], t[2:]) for t in tables]


def check_table(tables, section, index, header, expected):
    require(index < len(tables[section]), f"{section}/{index}: missing table")
    actual_header, actual = tables[section][index]
    require(actual_header == header, f"{section}/{index}: header mismatch")
    expected = [[str(c) for c in row] for row in expected]
    require(len(actual) == len(expected), f"{section}/{index}: row count mismatch")
    for i, (a, e) in enumerate(zip(actual, expected), 1):
        require(len(a) == len(e), f"{section}/{index} row {i}: column count mismatch")
        for j, (av, ev) in enumerate(zip(a, e), 1):
            require(av == ev, f"{section}/{index} row {i} col {j}: paper={av!r}, archived={ev!r}")
    return sum(map(len, expected))


def load_sources(root):
    manifest = json.loads(local_file(root, PINS).read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    require(set(manifest) == {"schema_version", "snapshot", "pins"}, "historical pin fields")
    require(type(manifest["schema_version"]) is int and manifest["schema_version"] == 1, "historical pin schema")
    require(re.fullmatch(r"[0-9a-f]{40}", manifest["snapshot"]), "historical snapshot syntax")
    paths = {f"results/{name}.json" for name in SOURCES}
    require(set(manifest["pins"]) == paths, "historical source coverage")
    data = {}
    for name in SOURCES:
        path = f"results/{name}.json"
        file = local_file(root, path)
        require(blob_sha(file) == manifest["pins"][path], f"{path}: historical result blob mismatch")
        data[name] = json.loads(file.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    return data


def audit(text, d):
    tables = {s: section_tables(text, s) for s in SECTIONS}
    covered = set()
    cells = 0

    def check(section, index, header, rows):
        nonlocal cells
        require((section, index) not in covered, "duplicate audit target")
        cells += check_table(tables, section, index, header, rows)
        covered.add((section, index))

    modes = ("entity_only", "dense_composite", "role_banks")
    rows, errors = [], []
    for key, label in (("balanced", "均衡"), ("skew", "偏り")):
        for n in (16, 32, 64, 128, 256):
            r = one(d["results"]["rows"], distribution=key, facts=n)["methods"]
            rows.append([label, n, *(p(r[m]["accuracy"]) for m in modes)])
            if n == 64:
                errors.append([label, *(fixed(r[m]["mean_squared_l2"], 4) for m in modes)])
    check("10.2", 0, ["分布", "事実数", "Entity-only", "Dense-composite", "Role-banks"], rows)
    check("10.2", 1, ["分布", "Entity-only", "Dense-composite", "Role-banks"], errors)

    summary = d["structured_results"]["summary"]
    rows = [[label, n, *(p(one(summary, n=n, distribution=dist, key=k, update="delta")["accuracy"]) for k in ("hash", "binding", "concat", "entity"))]
            for n in (64, 128, 256) for dist, label in (("uniform", "均一"), ("skew_role", "偏り"))]
    check("10.4", 0, ["分布", "事実数", "全タプルハッシュ", "要素積束縛", "連結", "実体のみ"], rows)
    rows = [[n, *(p(one(summary, n=n, distribution="uniform", key="hash", update=u)["accuracy"]) for u in ("delta", "delta4", "ls", "rls"))] for n in (64, 128, 256)]
    check("10.4", 1, ["事実数", "1パス", "4パス", "バッチ最小二乗", "RLS"], rows)

    rows = []
    for alpha, beta in ((1, 1), (.99, .5), (.95, .5), (.5, 1)):
        vals = []
        for mode in ("delta", "gdn"):
            subset = [r for r in d["structured_results"]["gate_comparison"] if (r["alpha"], r["beta"], r["update"]) == (alpha, beta, mode)]
            require(len(subset) == 20 and len({r["seed"] for r in subset}) == 20, "gate coverage")
            vals.append(p(mean(probability(r["accuracy"]) for r in subset)))
        rows.append([fixed(alpha, 2), fixed(beta, 2), *vals])
    check("10.5", 0, [r"$\alpha$", r"$\beta$", "提案式（%）", "標準GDN式（%）"], rows)

    rows = []
    for delta in (.1, .5, 1, 2, 4):
        summaries = []
        for mode in ("linear", "checked", "checked_fallback"):
            subset = [r for r in d["reasoning_results"]["rows"] if (r["delta"], r["depth"], r["mode"]) == (delta, 64, mode)]
            require(len(subset) == 20 and len({r["seed"] for r in subset}) == 20, "reasoning coverage")
            total, answered, correct, fallbacks = [sum(count(r[k]) for r in subset) for k in ("total", "answered", "correct", "fallbacks")]
            require(total == 640 and correct <= answered <= total, "reasoning counts")
            summaries.append((answered, correct, fallbacks))
        rows.append([fixed(delta, 1), summaries[0][1], f"{summaries[1][1]} / {summaries[1][0]}", summaries[2][1], integer(summaries[2][2])])
    check("10.7", 0, [r"$\delta$", "未訂正正答 / 640", "検査・棄権の正答 / 回答数", "検査＋厳密代替の正答 / 640", "代替回数"], rows)

    modes = ("zero", "mean", "hash", "binding", "concat", "additive", "schema_pairs", "all_pairs_hash")
    regimes = ("additive", "schema_pair", "other_pair", "random")
    summary = d["compositional_results"]["summary"]
    check("10.8", 0, ["特徴・基準", "加法 NMSE", "スキーマ対 NMSE", "別の対 NMSE", "独立乱数 NMSE"],
          [[m, *(fixed(one(summary, mode=m, regime=r)["nmse"], 6) for r in regimes)] for m in modes])
    check("10.8", 1, ["特徴・基準", "加法 argmax (%)", "スキーマ対 (%)", "別の対 (%)", "独立乱数 (%)"],
          [[m, *(p(one(summary, mode=m, regime=r)["accuracy"]) for r in regimes)] for m in modes])

    rows = []
    summary = d["block_results"]["summary"]
    for m in ("delta", "block1", "block4", "block16", "block32", "delta4", "rls", "ls"):
        a, b = [one(summary, n=128, regime=r, method=m) for r in ("independent", "correlated")]
        rows.append([m, p(a["accuracy"]), p(b["accuracy"]), f"{number(a['mse_l2']):.4g}", f"{number(b['mse_l2']):.4g}"])
    check("10.9", 0, ["方式", "独立 正答率 (%)", "相関 正答率 (%)", "独立 誤差", "相関 誤差"], rows)

    rows = []
    for n in (1, 4, 16):
        a, b = [one(d["demand_results"]["summary"], components=n, mode=m) for m in ("all", "demand")]
        # These two archived fields are means encoded as floats, not raw counts.
        totals = [number(a["total_rules"]), number(b["selected_rules"])]
        require(all(v >= 0 and v == int(v) for v in totals), "nonintegral archived rule means")
        rows.append([n, *(int(v) for v in totals), fixed(a["forward_body_visits"], 2),
                     fixed(b["slice_body_visits"] + b["forward_body_visits"], 2), fixed(a["bfs_edge_visits"], 2)])
    check("10.10", 0, ["領域数", "全規則数", "選択規則数", "全方式の前提出現訪問", "抽出＋前向きの訪問", "直接探索の辺訪問"], rows)

    rows = []
    for m in ("delta", "block4", "block16", "block32", "delta4", "rls", "ls"):
        vals = []
        for regime in ("independent", "correlated"):
            r = one(d["cpu_benchmark_results"]["summary"], regime=regime, method=m)
            vals.append(f"{fixed(r['median_ms'],3)} [{fixed(r['p25_ms'],3)}, {fixed(r['p75_ms'],3)}]")
        rows.append([m, *vals])
    check("10.11", 0, ["方式", "独立 中央値 [Q1,Q3]", "相関 中央値 [Q1,Q3]"], rows)

    rows = []
    selected = d["routing_results"]["selected"]
    for key, label in (("add", "add"), ("schema", "schema"), ("select", "select"), ("cascade_005", "cascade早期0.05"), ("cascade_02", "cascade早期0.2")):
        policy = selected[key]
        r = policy["test"]
        require(r["total"] == 1600, "routing denominator")
        rows.append([f"{label} ({number(policy['threshold']):g})", integer(r["accepted"]), integer(r["errors"]), p(r["coverage"], "%"), p(r["risk"], "%"), f"{number(r['mean_work']):,.0f}"])
    require(selected["other"] is None and selected["wide"] is None, "unexpected eligible policy")
    rows.append(["other / wide", "—", "—", "—", "—", "校正適格設定なし"])
    check("10.12", 0, ["方式（校正で選択した受理閾値）", "テスト受理/全1,600", "誤り/受理", "回答率", "選択的誤り率", "平均計上費用"], rows)

    rows = []
    for key, label in (("cal", "校正"), ("test", "IIDテスト"), ("shift", "混合分布変化"), ("label_shift", "条件付きラベル変化")):
        r = d["budget_results"]["results"][key]
        rows.append([label, f"{integer(r['accepted'])}/{integer(r['total'])}", integer(r["errors"]), p(r["coverage"], "%"), p(r["risk"], "%"), f"{number(r['mean_work']):,.0f}", f"{number(r['max_work']):,.0f}"])
    check("10.13", 0, ["データ", "受理数/全数", "受理誤り数", "回答率", "受理誤り率", "平均計上費用", "最大計上費用"], rows)

    reports = d["evidence_results"]["reports"]
    rows = []
    for key, label in (("iid", "IID"), ("group_mix", "群構成変更"), ("conditional_label_change", "強い条件付きラベル変更"), ("moderate_label_change", "軽度の条件付きラベル変更"), ("within_group_change", "潜在生成分布変更")):
        vals = []
        for m in ("pooled", "group"):
            r = reports[key][m]["overall"]
            vals.extend([f"{count(r['accepted'])}/{count(r['total'])}", p(r["risk"], "%")])
        rows.append([label, *vals])
    check("10.14", 0, ["条件", "全体校正 回答数/総数", "誤り率", "群別校正 回答数/総数", "誤り率"], rows)

    rows = []
    for key, label in (("uniform", "均一"), ("bursty", "集中"), ("round_robin", "巡回")):
        r = d["hourglass_results"]["aggregate"][key]["batch"]
        for m, name in (("direct", "直接"), ("fixed32_raw", "固定32・合成なし"), ("fixed32_merge", "固定32・合成あり"), ("fixed128_merge", "固定128・合成あり"), ("semantic_merge", "意味集約")):
            x = r[m]
            if m == "direct":
                vals = [f"{number(x[k]):,.0f}" for k in ("batches", "records", "accounted_work")]
            else:
                vals = [fixed(x["batches"], 2), "512" if x["records"] == 512 else fixed(x["records"], 2), f"{number(x['accounted_work']):,.2f}"]
            rows.append([label, name, *vals])
    check("10.15", 0, ["負荷", "方策", "上位呼出し数", "上位要約数", "会計費用"], rows)
    rows = []
    for key, label in (("uniform", "均一"), ("bursty", "集中"), ("round_robin", "巡回")):
        for n in (16, 32, 64):
            r = d["hourglass_results"]["aggregate"][key]["memory"][str(n)]
            rows.append([label, f"{n} B", *(p(r[m]["uniform_coverage"], "%") for m in ("raw_suffix", "event_suffix", "lru", "static_table"))])
    check("10.15", 1, ["負荷（均一照会）", "容量", "生トークン末尾", "イベント末尾", "LRU", "固定部分表"], rows)
    return len(covered), cells


def main():
    try:
        old = local_file(ROOT, HISTORICAL_PAPER).read_text(encoding="utf-8")
        current = local_file(ROOT, PAPER).read_text(encoding="utf-8")
        check_historical(ROOT, current)
        tables, cells = audit(old, load_sources(ROOT))
    except (ValueError, TypeError, KeyError, IndexError, OSError, OverflowError) as error:
        print(f"historical table audit FAIL: {error}", file=sys.stderr)
        return 1
    print(f"historical table audit PASS: {tables} tables, {cells} compared cells, {len(SOURCES)} pinned archives")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
