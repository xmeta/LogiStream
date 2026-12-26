"""Compare two possible futures after the same observable history."""
from reproduction.transfer_cost_dev import ARMS, load, run, pool, CAP, history
from reproduction.transfer_oracle import advance, events, labels, replay, profile


def fork(free=False):
    p = pool()
    a, b = p[:8], p[9:18]
    prefix = a*2 + (b*3)[:20]
    branches = [prefix + tail for tail in ((b*5)[20:44], a*3)]
    states = advance({(0, ()): (0, ())}, events(labels(prefix)), free)
    fresh = {c: profile.evaluate(c, CAP, mode="whole") for c in p}
    columns = []
    for seq in branches:
        suffix = [e for e in events(labels(seq)) if e.position >= len(prefix)]
        column = []
        for state, value in states.items():
            best, path = max(advance({state: value}, suffix, free).values())
            history.require(tuple(i for i in path if i < len(prefix)) == value[1], "prefix")
            replay(seq, best, path, fresh, free)
            column.append(best)
        columns.append(column)
    pairs = sorted(zip(*columns))
    x, y = map(max, columns)
    regret = min(max(x-i, y-j) for i, j in pairs)
    split = [run(seq, "whole", "split")[1] for seq in branches]
    return pairs, (x, y), regret, [(s["reads"], s["writes"]) for s in split]


def summary():
    rows = list(zip(load("grid"), load("oracle"), strict=True))
    for back in (False, True):
        group = [(r, o) for r, o in rows if r["back"] == back]
        for r, o in group:
            history.require(all(r[k] == o[k] for k in ("back", "duration", "overlap")), "order")
        print(back, "oracle", sum(o["best"] for _, o in group))
        for arm in ARMS:
            diff = [o["best"] - r["stats"][arm]["reads"] for r, o in group]
            totals = [sum(r["stats"][arm][k] for r, _ in group)
                      for k in ("reads", "writes", "ticks", "switches")]
            print(back, arm, *totals, sum(diff), max(diff), min(diff))


if __name__ == "__main__":
    for free in (False, True):
        pairs, best, regret, split = fork(free)
        print(free, len(pairs), best, regret, split, sorted(set(pairs)))
    summary()
