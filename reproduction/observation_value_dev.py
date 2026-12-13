"""One optional observation in a fixed synthetic development model only."""
from dataclasses import asdict, dataclass
from fractions import Fraction as F
from itertools import product
import json

PRIORS = (1, 4, 10, 16, 19)
CHANNELS = {"none": (20, 0, 0), "A": (16, 17, 1), "B": (19, 19, 3)}
POLICIES = ("none", "fixed", "random", "value")


@dataclass(frozen=True)
class Risk:
    error: F
    abstain: F
    cost: F

    @property
    def total(self):
        return 20*self.error + 6*self.abstain + self.cost


def _risk(n, name):
    se, sp, cost = CHANNELS[name]
    # Each pair gives unnormalized mass of true, false in one report group.
    groups = ((n*se, (20-n)*(20-sp)), (n*(20-se), (20-n)*sp))
    errors = abstentions = 0
    for yes, no in groups:
        if 6*(yes+no) <= 20*min(yes, no):
            abstentions += yes+no
        else:
            errors += min(yes, no)
    return Risk(F(errors, 400), F(abstentions, 400), F(cost))


def compare(n, budget, *, model="stable-v1"):
    """Aggregate statistics, never an instruction or an individual answer."""
    if (type(n) is not int or n not in PRIORS or type(budget) is not int
            or budget not in range(4) or type(model) is not str or model != "stable-v1"):
        return None
    feasible = {k: _risk(n, k) for k, (_, _, price) in CHANNELS.items() if price <= budget}
    paid = [v for k, v in feasible.items() if k != "none"] or [feasible["none"]]
    uniform = Risk(*(sum(getattr(v, field) for v in paid) / len(paid)
                     for field in ("error", "abstain", "cost")))
    best = min(feasible.values(), key=lambda x: x.total)
    return dict(none=feasible["none"], fixed=paid[0], random=uniform, value=best)


def _enumerate(n, name, flip=False):
    # Independent count table: explicit worlds, every response table and
    # direct integer losses. Hold the selected responses fixed under shift.
    worlds = []
    for x, y in product(range(20), repeat=2):
        truth = x < n
        if name == "none":
            signal = 0
        elif name == "A":
            signal = int(y < 16 if truth else y >= 17)
        else:
            signal = int(y < 19 if truth else y >= 19)
        worlds.append((truth, signal))

    def metrics(actions, shifted=False):
        misses = holds = 0
        for truth, signal in worlds:
            action = actions[1-signal if shifted else signal]
            if action is None:
                holds += 1
            elif action != truth:
                misses += 1
        return 20*misses + 6*holds, misses, holds

    tables = product((None, False, True), repeat=1 if name == "none" else 2)
    chosen = min(tables, key=lambda a: metrics(a)[0])
    loss, errors, abstain = metrics(chosen, flip)
    cost = {"none": 0, "A": 1, "B": 3}[name]
    return loss + 400*cost, errors, abstain, cost


def _reference(n, budget):
    choices = [_enumerate(n, "none")]
    if budget >= 1:
        choices.append(_enumerate(n, "A"))
    if budget >= 3:
        choices.append(_enumerate(n, "B"))
    uniform = tuple(F(sum(column), len(choices[1:] or choices))
                    for column in zip(*(choices[1:] or choices)))
    return (choices[0], choices[int(budget > 0)], uniform, min(choices, key=lambda r: r[0]))


def report():
    rows = []
    for n, budget in product(PRIORS, range(4)):
        estimates = compare(n, budget)
        for method, expected in zip(POLICIES, _reference(n, budget), strict=True):
            r = estimates[method]
            actual = (400*r.total, 400*r.error, 400*r.abstain, r.cost)
            if actual != expected or r.cost > budget:
                raise ValueError("reference or budget mismatch")
            rows.append(dict(true_tickets=n, budget=budget, method=method, **asdict(r),
                             total=r.total, net_gain=estimates["none"].total-r.total))
    refused = {}
    for model in ("shift", "dependent", "unknown"):
        if compare(10, 3, model=model) is not None:
            raise ValueError("unsupported model accepted")
        refused[model] = "UNKNOWN"
    stale = {name: F(_enumerate(10, name, True)[0], 400) for name in ("A", "B")}
    return dict(rows=rows, refused=refused, flipped_total_at_half=stale)


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, default=str))
