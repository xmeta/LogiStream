"""Untimed checks for the two-expert threshold rule and physical transitions."""
from reproduction.evidence_spill import _exact_key
from reproduction.shadow_receipts import ShadowTier, SLOTS
from reproduction.transfer_cost import CostTier
from reproduction.shadow_receipts_dev import CAP, SCOPE, history, profile, streams
from reproduction.spill_freeze import FreezeTier, RefillTier


def check_prefix(tier):
    """A normal, uninterrupted epoch, with neither failed checks nor I/O errors."""
    scores = [m.hits for m in tier.models]
    target = tier.models[tier.leader].codes
    gap = sum(code not in tier._shelf.directory for code in target)
    actual = tier.promotions - tier.start_promotions
    history.require(tier.missed + gap <= tier.gaps <= (SLOTS - 1) * tier.switches,
                    "uncovered virtual hit")
    history.require(actual == tier.selected - tier.missed + tier.bonus, "accounting")
    if isinstance(tier, CostTier):
        trailing = max(scores) - scores[tier.leader]
        loss = tier.advantages + trailing + tier.missed - tier.bonus
        history.require(max(scores) - actual == loss and 0 <= trailing < SLOTS
                        and tier.switches <= tier.advantages <= SLOTS * tier.switches,
                        "adaptive loss accounting")
        history.require(tier.estimated_gaps == tier.gaps
                        and tier.estimated_writes == tier.switch_writes, "switch quote")
        bound = tier.advantages + trailing + tier.estimated_gaps
    else:
        slack = max(0, tier.margin - 1)
        bound = abs(tier.threshold) + slack + (slack + SLOTS) * tier.switches
    history.require(max(scores) - actual <= bound, "regret")
    return actual


def trace(seq, mode):
    """Trace both real controls once. Return each post-request directory."""
    experts = [cls(**SCOPE, mode=mode) for cls in (FreezeTier, RefillTier)]
    data = []
    try:
        for case in seq:
            baseline = profile.evaluate(case, CAP, mode=mode)
            snapshot = []
            for t in experts:
                result = t.step(case, CAP, **SCOPE)
                history.require(result.route in ("INITIAL", "RECHECKED")
                                and t._shelf.errors == 0, "invalid control")
                shelf = t._shelf
                order = bytes(shelf.directory[(shelf.cursor - shelf.count + j) % SLOTS]
                              for j in range(shelf.count))
                snapshot.append((t.promotions, order))
            data.append((case, baseline, snapshot))
    finally:
        for t in experts:
            t.clear()
    return data


def replay(data, mode, threshold, margin=0, warm=False):
    t = ShadowTier(**SCOPE, mode=mode, threshold=threshold, margin=margin, warm=warm)
    try:
        for case, baseline, snapshot in data:
            r = t.step(case, CAP, **SCOPE)
            history.require(r.route in ("INITIAL", "RECHECKED") and t._shelf.errors == 0
                            and r.used <= CAP, "invalid replay")
            d = r.decision
            history.require((d.status, d.reason, d.binding, d.allow, d.deny) ==
                            (baseline.status, baseline.reason, baseline.binding,
                             baseline.allow, baseline.deny), "evidence")
            history.require(snapshot == [(m.hits, bytes(m.codes)) for m in t.models],
                            "reference directory")
            history.require(list(t._hot)[-1] == _exact_key(case), "RAM order")
            check_prefix(t)
        return t.promotions, t.switches, t.missed, t.bonus
    finally:
        t.clear()


def sweep(seq, width=16):
    """Exact average over a fixed threshold chosen once, never per request."""
    data = trace(seq, "whole")
    delta = [snap[1][0] - snap[0][0] for _, _, snap in data]
    disagreements = sum(x != y for x, y in zip([0] + delta, delta))
    results = [replay(data, "whole", b) for b in range(-width, width)]
    best = max(count for count, _ in data[-1][2])
    regret = sum(best - count for count, _, _, _ in results)
    switches = sum(s for _, s, _, _ in results)
    history.require(switches <= disagreements, "more than one boundary per disagreement")
    history.require(regret <= width**2 + SLOTS * disagreements, "average bound")
    return best, disagreements, switches, regret, width**2 + SLOTS * disagreements


if __name__ == "__main__":
    for name, mode, seq in streams():
        if mode == "whole":
            print(name, *sweep(seq), flush=True)
