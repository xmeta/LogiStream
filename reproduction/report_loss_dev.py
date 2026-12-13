"""#75: group diagnostics with paid but missing reports, synthetic dev only."""
from dataclasses import asdict, dataclass
from fractions import Fraction as F
from itertools import product
import json

from reproduction.observation_value_dev import CHANNELS


@dataclass(frozen=True)
class Counts:
    # Counts out of 800; uniform mixture may be fractional.
    missing: F
    hold: F
    wrong: F
    squared: F
    price: F

    @property
    def loss(self):
        return (20*self.wrong + 6*(self.hold+self.missing))/F(800) + self.price

    def metrics(self):
        scored = 800 - self.missing
        decided = scored - self.hold
        return dict(missing=self.missing/F(800), held_with_score=self.hold/F(800),
                    decision=decided/F(800), error=self.wrong/F(800),
                    decision_error=self.wrong/F(decided) if decided else None,
                    brier=self.squared/F(scored) if scored else None,
                    price=self.price, total=self.loss)


def _one(n, channel, model):
    se, sp, price = CHANNELS[channel]
    copies = 2 if model == "complete" else {"none": 2, "A": 1, "B": 0}[channel]
    pos, neg = n*se, (20-n)*(20-sp)
    missing = (2-copies)*(pos+neg)
    held = wrong = 0
    squared = F()
    for yes, no in ((copies*pos, copies*neg), (2*n*(20-se), 2*(20-n)*sp)):
        if not yes + no:
            continue
        squared += F(yes*no, yes+no)
        if 20*min(yes, no) >= 6*(yes+no):
            held += yes + no
        else:
            wrong += min(yes, no)
    return Counts(missing, held, wrong, squared, price)


def compare(n, budget, model):
    if (type(n) is not int or n not in (4, 10, 16) or type(budget) is not int
            or budget not in (0, 1, 3) or type(model) is not str
            or model not in ("complete", "selective")):
        return None
    options = [_one(n, k, model) for k in ("none", "A", "B") if CHANNELS[k][2] <= budget]
    paid = options[1:] or options
    mixture = Counts(*(sum(asdict(r)[key] for r in paid)/F(len(paid))
                       for key in asdict(options[0])))
    return dict(none=options[0], fixed=paid[0], random=mixture,
                value=min(options, key=lambda r: r.loss))


if __name__ == "__main__":
    rows = [dict(prior=n, budget=b, model=m, policy=k, **r.metrics())
            for n, b, m in product((4, 10, 16), (0, 1, 3), ("complete", "selective"))
            for k, r in compare(n, b, m).items()]
    print(json.dumps(rows, default=str))
