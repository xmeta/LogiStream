"""Untimed payload counts and phase-switch controls, separate from timed outputs."""
from reproduction.evidence_spill import Tier, SIZE
from reproduction.evidence_spill_dev import ARMS, CAP, SCOPE, keys


def observe(policy, seq):
    tier = Tier(**SCOPE, mode="whole", policy=policy)
    binding_peak = file_peak = 0
    try:
        for case in seq:
            r = tier.step(case, CAP, **SCOPE)
            if r.decision.status == "UNKNOWN":
                raise ValueError("undecided input")
            binding_peak = max(binding_peak, sum(len(lane._receipt.binding)
                                                 for lane in tier._hot.values()))
            shelf = tier._shelf
            if shelf and shelf.file:
                size = shelf.file.seek(0, 2)
                if size != shelf.count * SIZE or shelf.errors:
                    raise ValueError("incomplete shelf")
                file_peak = max(file_peak, size)
        return (binding_peak, file_peak, tier.promotions,
                shelf.reads if shelf else 0, shelf.writes if shelf else 0)
    finally:
        tier.clear()


def controls():
    pool = keys()
    for name, seq in (("eight", pool[:8] * 5), ("nine", pool * 5),
                      ("eight-nine", pool[:8] * 5 + pool * 5),
                      ("nine-eight", pool * 5 + pool[:8] * 5)):
        for policy in ARMS:
            yield name, policy, *observe(policy, seq)


def rotations():
    """Shift only the starting phase of a nine-key cycle after warmup."""
    pool = keys()
    for offset in range(len(pool)):
        seq = pool[:8] * 5 + (pool[offset:] + pool[:offset]) * 5
        yield offset, observe("index", seq), observe("defer", seq)


if __name__ == "__main__":
    for row in controls():
        print(*row)
    for row in rotations():
        print(*row)
