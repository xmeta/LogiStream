"""Fresh partitions for the independent order-normalization replication (#115).

The earlier trial held out form 3 on the pair split of seed 11501. Here a new
pair split is drawn and a different construction is withheld in each cell.
"""
from itertools import combinations, product
from random import Random

# form: 0 "x が y を V", 1 "y を x が V", 2 "y が x に V-passive",
#       3 "x に y が V-passive"; (x, y) is (actor, target).
CELLS = {
    "H1": dict(train=(0, 2, 3), novel=(1,)),
    "H2": dict(train=(0, 1, 3), novel=(2,)),
    # Scope control: no passive particle pair is ever observed in training.
    "N": dict(train=(0, 1), novel=(2, 3)),
}
SEEDS = tuple(range(11611, 11616))


def pairs(split):
    pool = list(combinations(range(32), 2))
    Random(11601).shuffle(pool)
    return {"train": pool[:96], "dev": pool[96:128], "test": pool[128:]}[split]


def sentence(x, y, negative, form):
    words = [f"u{x}", "が", f"u{y}", "を"]
    if form >= 2:
        words = [f"u{y}", "が", f"u{x}", "に"]
    if form % 2:
        words = words[2:] + words[:2]
    verb = ("支援した", "支援しなかった", "支援された", "支援されなかった")[2 * (form >= 2) + negative]
    return " ".join(words + [verb])


def panel(split, forms):
    for group, (a, b) in enumerate(pairs(split)):
        for reverse, negative, form in product(range(2), range(2), forms):
            x, y = (b, a) if reverse else (a, b)
            yield group, form, sentence(x, y, negative, form), (x, y, negative)
