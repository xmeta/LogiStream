"""Render selected v0.2 result tables from registry-pinned, saved JSON.

No experiment execution, dependency install, or evidence mutation.
"""
import argparse
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

from reproduction.checked_rows import PATO
from reproduction.envo_source import SOURCES as ENVO_SOURCES
from reproduction.verify_research_registry import ROOT, load, validate, local_file, require, unique_object, blob_sha

PAPER = "docs/LogiStream_Paper_v02_ja.md"
TABLES = {
    "binding": ("E-BINDING", "results/binding-v1.json"),
    "binding-repair": ("E-BINDING", "results/binding-repair-v1.json"),
    "release-delta": ("E-VROWS", "results/release-delta-v1.json"),
    "frontier": ("E-FRONTIER", "results/system-frontier/manifest.json"),
    "role": ("E-ROLE", "results/role-minimum.json"),
    "stage-b": ("E-STAGEB", "results/stage-b/decision.json"),
    "transfer": ("E-TRANSFER", "results/transfer-v2.json"),
    "envo": ("E-ENVO", "results/envo-revisions-v1.json"),
    "checked-rows": ("E-ROWS", "results/checked-rows-v1.json"),
    "versioned-rows": ("E-VROWS", "results/versioned-rows-v1.json"),
}


# Generated results belong to specific claim ranges and numbered sections.
# A complete marker block must not be movable to another claim or section.
TABLE_PLACEMENT = {
    "binding": ("10.21", "LS-BINDING"),
    "binding-repair": ("10.21", "LS-ORDER"),
    "release-delta": ("10.21", "LS-DELTA"),
    "frontier": ("10.19", "LS-FRONTIER"),
    "role": ("10.19", "LS-ROLE"),
    "stage-b": ("10.20", "LS-CD"),
    "transfer": ("10.21", "LS-TRANSFER"),
    "envo": ("10.21", "LS-ENVO"),
    "checked-rows": ("10.21", "LS-ROWS"),
    "versioned-rows": ("10.21", "LS-VROWS"),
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


CHECKED_ROUTES = ("indexed", "cached", "shared")
CHECKED_REPETITIONS = 6


def checked_row_counts(rows, source_count):
    require(type(rows) is list and len(rows) == source_count, "checked rows: invalid release count")
    old_edges = old_reachable = 0
    for row in rows:
        nodes, edges, added, removed, reachable, lost, gained, questions, positives, spurious, denominator = (
            count(row[key]) for key in ("nodes", "edges", "added", "removed", "reachable",
                                       "lost", "gained", "questions", "positives", "spurious",
                                       "denominator"))
        require(0 < nodes and denominator == nodes**2 and edges <= reachable
                and reachable + spurious <= denominator and count(row["collisions"]) <= nodes // 2,
                "checked rows: invalid graph counts")
        require(removed <= old_edges and added <= edges and edges == old_edges - removed + added,
                "checked rows: inconsistent edge counts")
        require(lost <= old_reachable and gained <= reachable
                and reachable == old_reachable - lost + gained,
                "checked rows: inconsistent reachability counts")
        # The previous closure and its reversal are unioned, then the same
        # number of random queries is appended.
        require(2 * old_reachable <= questions <= 4 * old_reachable
                and questions % 2 == 0 and positives <= questions,
                "checked rows: invalid question counts")
        old_edges, old_reachable = edges, reachable


def checked_runs(cell, audited_rows, reference_tips):
    runs, peaks = cell["runs"], cell["peaks"]
    require(set(runs) == set(peaks) == set(CHECKED_ROUTES), "checked rows: wrong routes")
    totals, heap = {}, {}
    for route in CHECKED_ROUTES:
        trials = runs[route]
        require(type(trials) is list and len(trials) == CHECKED_REPETITIONS,
                "checked rows: wrong repetition count")
        heap[route] = count(peaks[route])
        require(heap[route] > 0, "checked rows: invalid peak heap")
        totals[route] = []
        for trial in trials:
            times = trial["times"]
            require(type(times) is list and len(times) == len(audited_rows),
                    "checked rows: invalid stage count")
            require(trial["tips"] == reference_tips, "checked rows: inconsistent tips")
            stages = 0
            for pair, row in zip(times, audited_rows, strict=True):
                require(type(pair) is list and len(pair) == 2, "checked rows: invalid timing pair")
                update, query = map(count, pair)
                require(row["questions"] > 0 or query == 0, "checked rows: timing without questions")
                stages += update + query
            total = count(trial["ns"])
            require(total > 0 and total == stages, "checked rows: inconsistent total time")
            totals[route].append(total)
    return totals, heap


def checked_rows(data, expected_status=None):
    for field in ("python", "platform"):
        require(type(data[field]) is str and data[field].strip(), "checked rows: invalid runtime metadata")
    measurements, audits = [], []
    for panel, sources in (("envo", ENVO_SOURCES), ("pato", PATO)):
        report = data[panel]
        require(report["sources"] == [list(source) for source in sources],
                "checked rows: wrong release sources")
        rows = report["rows"]
        checked_row_counts(rows, len(sources))
        short_questions = sum(min(256, r["questions"]) for r in rows)
        full_questions = sum(r["questions"] for r in rows)
        positive = sum(r["positives"] for r in rows)
        lost = sum(r["lost"] for r in rows)
        require(0 < short_questions < full_questions and positive > 0 and lost > 0,
                "checked rows: empty workload or audit")
        audit = report["audit"]
        require(set(audit) == set(CHECKED_ROUTES), "checked rows: wrong audit routes")
        accepted = []
        for route in CHECKED_ROUTES:
            checks = audit[route]
            require(count(checks["positive"]) == positive and count(checks["lost"]) == lost,
                    "checked rows: inconsistent audit counts")
            empty = count(checks["empty_accepted"])
            require(empty <= positive and (route != "shared" or empty == 0),
                    "checked rows: invalid empty witness acceptance")
            accepted.append(f"{empty:,}/{positive:,}")
        audits.append([panel.upper(), f"{full_questions:,}", *accepted, f"{lost:,}"])

        # All timings replay the same sequence of revisions within a panel.
        trials = report["full"]["runs"]["indexed"]
        require(type(trials) is list and bool(trials), "checked rows: missing indexed runs")
        tips = trials[0]["tips"]
        require(type(tips) is list and len(tips) == len(rows)
                and all(type(tip) is str and re.fullmatch(r"[0-9a-f]{64}", tip) for tip in tips),
                "checked rows: invalid tips")
        for prior, current, row in zip(tips[:-1], tips[1:], rows[1:], strict=True):
            require((prior != current) == bool(row["added"] or row["removed"]),
                    "checked rows: inconsistent revision tip")

        for mode, questions in (("short", short_questions), ("full", full_questions)):
            times, peaks = checked_runs(report[mode], rows, tips)
            cells = [f"{median(times[route]) / 10**6:.2f} / {peaks[route] / 2**20:.2f}"
                     for route in CHECKED_ROUTES]
            measurements.append([panel.upper(), mode, f"{questions:,}", *cells])
            if panel == "pato":
                pairs = zip(*(times[route] for route in CHECKED_ROUTES), strict=True)
                if mode == "short":
                    short_over = sum(4 * shared > 5 * indexed for indexed, _, shared in pairs)
                else:
                    full_half = sum(2 * shared <= min(indexed, cached) for indexed, cached, shared in pairs)
                    heap_ok = peaks["shared"] <= 2 * peaks["indexed"]
                    heap_ratio = peaks["shared"] / peaks["indexed"]

    status = "SUPPORTED" if full_half >= 5 and heap_ok else "REFUTED"
    if expected_status is not None:
        require(status == expected_status, "checked rows: registry decision mismatch")
    adoption = "汎用採用を見送り" if short_over >= 2 else "短い負荷の見送り条件は不成立"
    names = ["索引＋BFS", "経路保存", "検査共有"]
    return (
        table(["パネル", "負荷", "質問数", *names], measurements)
        + "\n\n各方式は6反復の総時間中央値（ms） / 別走行のピークヒープ（MiB）。\n\n"
        + table(["パネル", "全質問数", *names, "消失到達対数"], audits)
        + "\n\n各方式は全問負荷の肯定照会で経路を空にした証人の受理件数 / 改変件数。"
        + "消失到達対では全方式が旧証人と tip 差替えを拒否。"
        + f"\n\nPATO 全問では同じ反復の最速対照の半分以下が {full_half}/{CHECKED_REPETITIONS} 回"
        + f"（基準は5回以上）、共有方式のピークヒープは索引＋BFSの {heap_ratio:.2f} 倍"
        + f"（基準は2倍以下）。主仮説の判定は **{status}**。"
        + f"短い負荷で索引＋BFSの1.25倍を超えたのは {short_over}/{CHECKED_REPETITIONS} 回"
        + f"（見送り基準は2回以上）で、{adoption}。"
    )


def versioned_rows(data, decisions=None):
    routes = ("shared", "flush", "fifo", "select")
    require(data["sources"] == [list(ENVO_SOURCES[-1]), list(PATO[-1])], "versioned sources")
    rows = data["rows"]
    require(len(rows) == 36, "versioned panel size")
    tips = {}
    output = []
    accepted = {"H-VROWS": True, "H-ADMIT": True}
    for graph in ("envo", "pato"):
        for mode in ("uniform", "hot", "mixed"):
            panel = [r for r in rows if r["graph"] == graph and r["mode"] == mode]
            require([r["seed"] for r in panel] == list(range(711, 717)), "versioned seeds")
            samples = []
            half = faster = 0
            for row in panel:
                counts, runs = row["counts"], row["runs"]
                require(set(counts) <= {"00", "10", "01", "11"}
                        and sum(map(count, counts.values())) == 4096, "versioned counts")
                require(set(runs) == set(routes), "versioned routes")
                expected_peaks = set(routes) if row["seed"] == 711 else set()
                require(set(row["peaks"]) == expected_peaks, "versioned peaks")
                values = []
                for route in routes:
                    trials = runs[route]
                    require(len(trials) == 4, "versioned repetitions")
                    for trial in trials:
                        total, setup, p95, tip, retained, reused = trial
                        require(count(total) > count(setup) > 0 and 0 < count(p95) <= total - setup,
                                "versioned time")
                        require(type(tip) is str and re.fullmatch("[0-9a-f]{64}", tip)
                                and tips.setdefault((graph, row["seed"]), tip) == tip,
                                "versioned history")
                        require(count(retained) <= (32 if route in ("shared", "flush") else 256)
                                and count(reused) <= (0 if route in ("shared", "flush") else 4096)
                                and trial[4:] == trials[0][4:], "versioned counters")
                    values.append([median(t[i] for t in trials) for i in (0, 2)])
                samples.append(values)
                half += 2 * values[2][0] <= values[1][0]
                faster += values[3][0] < values[2][0]
            peaks = [count(panel[0]["peaks"][r]) for r in routes]
            require(min(peaks) > 0, "versioned peak")
            if mode == "hot":
                accepted["H-VROWS"] &= half >= 5 and peaks[2] <= 2 * peaks[1]
            if mode == "mixed":
                accepted["H-ADMIT"] &= faster >= 5 and peaks[3] <= peaks[2]
            cells = []
            for j, peak in enumerate(peaks):
                total, tail = (median(v[j][i] for v in samples) / 1e6 for i in (0, 1))
                cells.append(f"{total:.2f} / {tail:.3f} / {peak / 2**20:.2f}")
            output.append([graph.upper(), mode, *cells, f"{half}/6", f"{faster}/6"])
    states = {k: "SUPPORTED" if passed else "REFUTED" for k, passed in accepted.items()}
    if decisions is not None:
        require(states == decisions, "versioned decision mismatch")
    return (table(["投影", "負荷", "全再構築", "索引更新", "FIFO", "選択保持", "半減", "選択短縮"], output)
            + f"\n\n固定始点群での半減とヒープの主基準は **{states['H-VROWS']}**、"
            + f"交替時の選択保持の副基準は **{states['H-ADMIT']}**。")


def release_delta(data, expected_status=None):
    routes = ("shared", "flush", "sparse")
    require(data["sources"] == [[list(s) for s in series[-2:]]
                                for series in (ENVO_SOURCES, PATO)], "delta sources")
    rows = data["rows"]
    require(len(rows) == 24, "delta panel size")
    passed, output = True, []
    for graph, changes in (("envo", 387), ("pato", 229)):
        tip = None
        for bulk in (False, True):
            panel = [r for r in rows if r["graph"] == graph and r["bulk"] is bulk]
            require([r["seed"] for r in panel] == list(range(811, 817)), "delta seeds")
            samples = []
            wins = regressions = positives = 0
            for row in panel:
                require(count(row["changes"]) == changes and count(row["positive"]) <= changes * 32,
                        "delta denominator")
                positives += row["positive"]
                require(set(row["runs"]) == set(row["rejected"]) == set(routes)
                        and all(count(v) == row["positive"] for v in row["rejected"].values()),
                        "delta omissions")
                require(set(row["peaks"]) == (set(routes) if row["seed"] == 811 else set()),
                        "delta peaks")
                times = []
                for route in routes:
                    runs = row["runs"][route]
                    require(len(runs) == 3, "delta repetitions")
                    for total, setup, digest in runs:
                        require(count(total) > count(setup) > 0, "delta timing")
                        require(type(digest) is str and re.fullmatch("[0-9a-f]{64}", digest)
                                and tip in (None, digest), "delta history")
                        tip = digest
                    times.append(median(t[0] for t in runs))
                samples.append(times)
                wins += times[2] * 3 <= times[0]
                regressions += times[2] * 4 > times[0] * 5
            peaks = [count(panel[0]["peaks"][r]) for r in routes]
            require(min(peaks) > 0, "delta peak")
            if not bulk:
                passed &= wins >= 5 and peaks[2] * 4 <= peaks[0] * 5
            cells = [f"{median(v[j] for v in samples) / 1e6:.2f} / {peak / 2**20:.2f}"
                     for j, peak in enumerate(peaks)]
            output.append([graph.upper(), "一括" if bulk else "逐次", str(changes),
                           f"{positives}/{changes * 32 * 6}", *cells, f"{wins}/6", f"{regressions}/6"])
    status = "SUPPORTED" if passed else "REFUTED"
    if expected_status is not None:
        require(status == expected_status, "delta decision mismatch")
    return (table(["投影", "照会", "変更", "肯定/全問", "全再構築", "索引更新", "軽量版",
                   "1/3以下", "1.25倍超"], output)
            + f"\n\n逐次照会での時間とヒープの追試基準は **{status}**。")


def binding(data, repair=False):
    methods = ["rule", "direct", "position"] + ([] if repair else ["scramble"])
    rows = data["rows"]
    require(len(rows) == 10 * len(methods), "binding panel")
    output = []
    for novel in (False, True):
        size = 4 if novel else 12
        for method in methods:
            panel = [r for r in rows if r["novel"] is novel and r["method"] == method]
            require([r["seed"] for r in panel] == list(range(11511, 11516)), "binding seeds")
            for r in panel:
                require(count(r["n"]) == 368 * size
                        and sum(count(r[k]) for k in ("correct", "wrong", "abstain")) == r["n"]
                        and sum(count(r[k]) for k in ("wrong", "stale", "withdrawn")) == 0,
                        "binding answers")
                require(0 < number(r["median_ns"]) <= count(r["p95_ns"]), "binding time")
                if repair:
                    require(count(r["before"]) <= r["n"] and count(r["inconsistent"]) == 0,
                            "binding invariance")
                else:
                    require(len(r["per_pair"]) == 368 and all(count(v) <= size for v in r["per_pair"])
                            and sum(r["per_pair"]) == count(r["exact"]) == r["correct"]
                            and count(r["actor_errors"]) == r["abstain"]
                            and count(r["polarity_errors"]) == 0, "binding errors")
            metric = "before" if repair else "actor_errors"
            values = [sum(r[k] for r in panel) for k in ("correct", "n", "abstain", metric)]
            times = [f"{median(r[k] for r in panel) / 1000:.2f}" for k in ("median_ns", "p95_ns")]
            output.append(["逆順受動" if novel else "既知", method,
                           f"{values[0]}/{values[1]}", *values[2:], *times])
    return table(["構文", "方式", "正答/全件", "棄権", "補正前交換不一致" if repair else "役割誤り",
                  "中央値 µs", "p95 µs"], output)


RENDERERS = {
    "binding": binding, "binding-repair": lambda data: binding(data, True),
    "release-delta": release_delta,
    "frontier": frontier, "role": role, "stage-b": stage_b, "transfer": transfer, "envo": envo,
    "checked-rows": checked_rows,
    "versioned-rows": versioned_rows,
}


def render(root, registry):
    records = {r["id"]: r for r in registry["experiments"]}
    output = {}
    for name, (evidence, path) in TABLES.items():
        record = records[evidence]
        require(record["kind"] == "RESULT_REPORT", f"{name}: not result evidence")
        require(sum(a["path"] == path for a in record["artifacts"]) == 1, f"{name}: source not pinned")
        data = json.loads(local_file(root, path).read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        if name == "checked-rows":
            decisions = [h["status"] for h in registry["hypotheses"] if h["id"] == "H-ROWS"]
            require(len(decisions) == 1, "checked rows: missing hypothesis")
            output[name] = checked_rows(data, decisions[0])
        elif name == "release-delta":
            decisions = [h["status"] for h in registry["hypotheses"] if h["id"] == "H-DELTA"]
            require(len(decisions) == 1, "delta: missing hypothesis")
            output[name] = release_delta(data, decisions[0])
        elif name == "versioned-rows":
            states = {h["id"]: h["status"] for h in registry["hypotheses"]
                      if h["id"] in ("H-VROWS", "H-ADMIT")}
            output[name] = versioned_rows(data, states)
        else:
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
