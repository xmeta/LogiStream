"""Apply the rules fixed in docs/unified-audit-protocol.md to raw rows."""
import json
from pathlib import Path
from statistics import median
import sys

from reproduction.unified_audit import (BUDGETS, CONFIGS, CONFIRM_SEEDS, FORGERIES, FULL,
                                        GENESIS_REPEATS, KINDS, QUESTIONS, REPEATS, SYNTHETIC,
                                        VERSIONS)
from reproduction.unseen_ontologies import SOURCES

# The unmodified incremental verifier has no byte cap and less bookkeeping than V,
# which makes the comparison harder for the full configuration.
SINGLES = ("P", "V", "VR", "F", "X", "ref/IncrementalAudit")
# component -> (alone, its reference, full configuration without it)
# Without V, replay hides every other effect, so the others start from V.
COMPONENTS = {"V": ("V", "0", "PFX"), "P": ("PV", "V", "VRFX"), "R": ("VR", "V", "PVFX"),
              "F": ("VF", "V", "PVRX"), "X": ("VX", "V", "PVRF")}
GAIN, LOSS = 0.95, 1.05
AA = 0.02


def expected(name):
    return REPEATS if CONFIGS[name].incremental else len(GENESIS_REPEATS)


def planned(name):
    """(questions, forged) that a complete check of one cell must reach."""
    # verify_batch replays everything per call, so only one question per version is forged.
    forged = 1 if CONFIGS[name].published == "verify_batch" else QUESTIONS
    return VERSIONS * QUESTIONS, VERSIONS * forged * FORGERIES


def failures(name, cell):
    """Count of disagreements and wrong acceptances. Zero is required."""
    c = cell["check"]
    count = (c["wrong"] + c["rejected_valid"] + c["accepted_forged"] + c["errors"]
             + (not cell["ok"]))
    # A failing check may stop early. A clean one must have covered everything.
    if not count and (c["questions"], c["forged"]) != planned(name):
        raise ValueError("incomplete check " + name)
    return count


def same_platform(a, b):
    """Equal apart from the kernel release (#578).

    platform.platform() on Linux reads system-release-machine-with-libc. The
    release can change when the host restarts, the rest cannot be ignored.
    """
    def parts(text):
        head, sep, libc = text.partition("-with-")
        words = head.split("-")
        if len(words) < 3:  # No release to leave out.
            return (text,)
        return words[0], words[-1], sep, libc
    return parts(a) == parts(b)


def same_run(a, b):
    """Rows of one run: every recorded field equal but the kernel release."""
    return (set(a) == set(b) and all(a[k] == b[k] for k in a if k != "platform")
            and same_platform(a["platform"], b["platform"]))


def cost(cell, warm):
    return median(sum(t[2:] if warm else t) for t in cell["times_ns"])


def label(ratio):
    return "gain" if ratio <= GAIN else "loss" if ratio >= LOSS else "neutral"


def decide(rows):
    wanted = {(g, k, s, b) for g in SOURCES for k in KINDS for s in CONFIRM_SEEDS for b in BUDGETS}
    wanted |= {("synthetic", k, 0, b) for k in SYNTHETIC for b in BUDGETS}
    table = {(r["graph"], r["kind"], r["seed"], r["budget"]): r for r in rows}
    if len(rows) != len(table) or set(table) != wanted:
        raise ValueError("incomplete or duplicate cells")
    environment = rows[0]["environment"]
    if not all(same_run(r["environment"], environment) for r in rows):
        raise ValueError("mixed runs")
    if not environment["confirm"] or environment["dirty"]:
        raise ValueError("not a confirmatory run")
    bad = dict.fromkeys(CONFIGS, 0)
    for r in rows:
        if set(r["configs"]) != set(CONFIGS):
            raise ValueError("missing configuration")
        for name, cell in r["configs"].items():
            if len(cell["times_ns"]) != expected(name):
                raise ValueError("missing repeats")
            count = failures(name, cell)
            if not count and None in cell["times_ns"]:
                raise ValueError("missing time")
            bad[name] += count
    excluded = sorted(n for n, k in bad.items() if k)
    result = dict(environment=environment, failures={n: bad[n] for n in excluded})
    kernels = sorted({r["environment"]["platform"] for r in rows})
    if len(kernels) > 1:  # A resumed run (#578); only the kernel release differs.
        result["platforms"] = kernels
    needed = {FULL, FULL + "/again", *SINGLES}
    if needed & set(excluded):
        return dict(result, status="INVALID")
    for metric, warm in (("total", False), ("after_first", True)):
        result[metric] = summarize(table, set(CONFIGS) - set(excluded), warm)
    return dict(result, status=result["total"]["status"])


def summarize(table, usable, warm):
    costs = {key: {n: cost(r["configs"][n], warm) for n in usable} for key, r in table.items()}

    def by_graph(function):
        return {g: median(function(c) for key, c in costs.items() if key[0] == g)
                for g in SOURCES}

    full = by_graph(lambda c: c[FULL] / min(c[n] for n in SINGLES))
    control = by_graph(lambda c: c[FULL + "/again"] / c[FULL])
    wins = sum(x <= GAIN for x in full.values())
    if any(abs(x - 1) > AA for x in control.values()):
        status = "UNRESOLVED"  # The clock cannot resolve the margin.
    elif wins == len(full):
        status = "SUPPORTED"
    else:
        status = "UNRESOLVED" if wins else "REFUTED"
    cells = {"/".join(map(str, key)): dict(
        ratio=c[FULL] / min(c[n] for n in SINGLES), best=min(SINGLES, key=c.get))
        for key, c in costs.items()}
    components = {}
    for name, (alone, reference, without) in COMPONENTS.items():
        if not {alone, reference, without} <= usable:
            components[name] = None
            continue
        a = by_graph(lambda c: c[alone] / c[reference])
        b = by_graph(lambda c: c[FULL] / c[without])
        components[name] = {g: dict(alone=a[g], in_full=b[g], alone_label=label(a[g]),
                                    in_full_label=label(b[g]),
                                    cancelled=a[g] <= GAIN < b[g]) for g in SOURCES}
    # Synthetic cells are listed here but never enter the medians above.
    return dict(status=status, full_over_best_single=full, control=control,
                regressions=sorted(k for k, v in cells.items() if v["ratio"] >= LOSS),
                components=components, cells=cells,
                replay_only={n: by_graph(lambda c, n=n: c[n] / c["0"])
                             for n in ("P", "F", "X") if {n, "0"} <= usable},
                over_full={n: by_graph(lambda c, n=n: c[n] / c[FULL]) for n in sorted(usable)})


if __name__ == "__main__":
    data = [json.loads(line) for name in sys.argv[1:]
            for line in Path(name).read_text(encoding="utf8").splitlines()]
    print(json.dumps(decide(data), indent=1, sort_keys=True))
