"""Exploratory replay of the already-exposed Stage B H cell, not a new test."""
from collections import Counter
import hashlib
import json
from pathlib import Path

from logistream.core.demand_core import Index
from logistream.core.experimental_negative_certificate import verify_blocker
from logistream.core.guided_search import search
from logistream.core.proof_tasks import Config, generate, least_model
from logistream.core.semantic_core import Snapshot, verify

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    "logistream/core/demand_core.py": "725f91930c5121b7e335c0e22d8306391e194ed3",
    "logistream/core/guided_search.py": "ca2252faaeaf1d85bc931ffd4fa682b878f71977",
    "logistream/core/proof_tasks.py": "929dd777e8e220a86ee5d82de6a9a09f839b5a9a",
    "logistream/core/semantic_core.py": "48374f835b3554c767af78c69c5a308b1169def4",
    "results/stage-b/test-meta.json": "f0f067849653673776271190546048a0bf548a69",
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    for name, expected in PINS.items():
        data = (ROOT / name).read_bytes()
        got = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        require(got == expected, "source blob changed: " + name)
    meta = json.loads((ROOT / "results/stage-b/test-meta.json").read_text())
    budget = meta["selection"]["budget"]["H"]
    require(budget == 16, "unexpected firing budget")
    config = Config(depth=6, branch=2, distractors=3, constants=24)
    tasks = [generate("test", i, config) for i in range(500)]
    digest = hashlib.sha256("".join(t.fingerprint for t in tasks).encode()).hexdigest()
    require(digest == meta["test_sha256"]["H"], "task fingerprint mismatch")
    totals = Counter()
    for task in tasks:
        snap, q = task.snapshot, task.query
        positive = q in least_model(snap)
        totals["positive" if positive else "negative"] += 1
        index = Index(snap)
        cone, ids, _ = index.slice(q)
        restricted = Snapshot(snap.version, snap.facts,
                              tuple(snap.rules[i] for i in ids))
        reached = set(snap.facts)

        def observe(state, legal):
            # With equal scores, guided_search picks the smallest legal ID.
            reached.update(state.derived)
            reached.add(restricted.rules[min(legal)][0])
            return [1.0] * len(legal)

        result = search(restricted, q, observe, budget=budget)
        require(len(reached - snap.facts) == result.firings, "trace mismatch")
        if result.status == "VERIFIED":
            proof = tuple((a, ids[i] if i >= 0 else -1, refs)
                          for a, i, refs in result.proof)
            require(positive and verify(snap, snap.identity, q, proof),
                    "original positive proof failed")
            totals["positive_proofs"] += 1
        else:
            cut = frozenset(cone - reached)
            # This verification budget is deliberately NOT the firing budget.
            # It suffices to examine the entire original rule set.
            fuel = 1 + len(cut) + sum(1 + len(body) for _, body in snap.rules)
            checked = verify_blocker(snap, snap.identity, q, cut, budget=fuel)
            require(not positive or checked.status != "ACCEPTED",
                    "false negative certificate")
            if checked.status == "ACCEPTED":
                totals["negative_certificates"] += 1
            if result.status == "NONDERIVED":
                require(not positive and checked.status == "ACCEPTED",
                        "restricted saturation without accepted original certificate")
                totals["negative_restricted_saturated"] += 1
            else:
                totals["positive_unknown" if positive else "negative_restricted_unknown"] += 1
        if not positive:
            full = search(snap, q, budget=budget)
            require(full.status in ("NONDERIVED", "UNKNOWN"), "full false positive")
            totals["negative_full_saturated" if full.status == "NONDERIVED"
                   else "negative_full_unknown"] += 1
    print(json.dumps({"status": "EXPLORATORY", "task_sha256": digest,
                      "firing_budget": budget, "counts": dict(totals)},
                     sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
