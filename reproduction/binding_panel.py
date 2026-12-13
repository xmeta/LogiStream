"""Synthetic development and sealed pair partitions for issue 115."""
from itertools import combinations, product
from random import Random


def pairs(split):
    pool = list(combinations(range(32), 2))
    Random(11501).shuffle(pool)
    return {"train": pool[:96], "dev": pool[96:128], "test": pool[128:]}[split]


def panel(split):
    for group, (a, b) in enumerate(pairs(split)):
        for reverse, negative, form in product(range(2), range(2), range(3 if split == "train" else 4)):
            x, y = (b, a) if reverse else (a, b)
            words = [f"u{x}", "が", f"u{y}", "を"]
            if form >= 2:
                words = [f"u{y}", "が", f"u{x}", "に"]
            if form % 2:
                words = words[2:] + words[:2]
            verb = ("支援した", "支援しなかった", "支援された", "支援されなかった")[2 * (form >= 2) + negative]
            yield group, form, " ".join(words + [verb]), (x, y, negative)
