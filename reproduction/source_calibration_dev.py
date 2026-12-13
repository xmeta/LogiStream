"""Synthetic source/region calibration diagnostics, never a proposition API."""
from dataclasses import asdict, dataclass, replace
from fractions import Fraction as F
import json
import math
from random import Random

N = 1024
COST = 3 * N
# P(report+ | true), P(report- | false), P(true), units of 1/20
CELLS = (("A", "rare", 18, 18, 2), ("A", "common", 18, 18, 10),
         ("B", "rare", 16, 19, 2), ("B", "common", 15, 17, 10))


@dataclass(frozen=True)
class Scope:
    source: str
    domain: str
    model: str = "dev-v1"
    tick: int = 1
    iid: bool = True


@dataclass(frozen=True)
class GroupRate:
    scope: Scope
    positive: bool
    seeds: tuple
    successes: tuple
    estimate: F
    lower: F
    upper: F


def _ratio(true_mass, false_mass):
    return true_mass / (true_mass + false_mass)


def estimate(scope, positive, budget):
    """Compute a synthetic group statistic or None (UNKNOWN); no external samples."""
    if (type(scope) is not Scope or type(scope.tick) is not int or scope.iid is not True
            or type(positive) is not bool or type(budget) is not int or budget < COST):
        return None
    for i, (source, domain, se, sp, prevalence) in enumerate(CELLS):
        if scope == Scope(source, domain):
            break
    else:
        return None

    def sample(seed, target):
        rng = Random(seed)
        return sum(rng.randrange(20) < target for _ in range(N))

    seeds = tuple(75000 + 10*i + j for j in range(3))
    counts = tuple(sample(seed, p) for seed, p in zip(seeds, (se, sp, prevalence)))
    sensitivity, specificity, p = (F(k, N) for k in counts)
    # a,b: likelihood of this sign given true and false respectively.
    a, b = (sensitivity, 1-specificity) if positive else (1-sensitivity, specificity)
    da = F(1, 16)
    al, bl, pl = (max(F(0), x-da) for x in (a, b, p))
    ah, bh, ph = (min(F(1), x+da) for x in (a, b, p))
    if pl*al + (1-ph)*bl == 0:
        return None
    return GroupRate(scope, positive, seeds, counts, _ratio(p*a, (1-p)*b),
                     _ratio(pl*al, (1-pl)*bh), _ratio(ph*ah, (1-ph)*bl))


def population(i):
    """Independent finite joint table, not a sample or a holdout."""
    _, _, se, sp, p = CELLS[i]
    for x in range(20):
        for y in range(20):
            truth = x < p
            yield truth, (y < se if truth else y >= sp)


def diagnose(i):
    source, domain, se, sp, p = CELLS[i]
    scope = Scope(source, domain)
    rates = {sign: estimate(scope, sign, COST) for sign in (False, True)}
    joint = tuple(population(i))
    rows = []
    for sign, rate in rates.items():
        if rate is None:
            raise ValueError("unsupported fixed calibration")
        group = [truth for truth, report in joint if report == sign]
        exact = F(sum(group), len(group))
        rows.append(dict(positive=sign, estimate=rate.estimate, bounds=[rate.lower, rate.upper],
                         exact=exact, covered=rate.lower <= exact <= rate.upper,
                         flipped_exact=1-exact))
    dev_seed = 75100 + i
    rng = Random(dev_seed)
    brier = nll = 0.0
    for _ in range(N):
        truth = rng.randrange(20) < p
        report = rng.randrange(20) < (se if truth else 20-sp)
        prediction = float(rates[report].estimate)
        brier += (truth - prediction)**2
        nll -= math.log(prediction if truth else 1-prediction)
    holds = {
        "time": estimate(replace(scope, tick=2), True, COST),
        "dependence": estimate(replace(scope, iid=False), True, COST),
        "budget": estimate(scope, True, COST-1),
    }
    if any(value is not None for value in holds.values()):
        raise ValueError("unexpected estimate outside scope")
    return dict(scope=asdict(scope), seeds=rates[True].seeds, dev_seed=dev_seed,
                calibration_counts=dict(zip(("sensitivity", "specificity", "base_rate"),
                                            rates[True].successes)),
                population_accuracy=F(sum(a == b for a, b in joint), len(joint)),
                groups=rows, brier=brier/N, nll=nll/N, unknown=list(holds))


def report():
    return dict(calibration_n_each=N, dev_n_each=N, cells=[diagnose(i) for i in range(4)])


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, default=str, allow_nan=False))
