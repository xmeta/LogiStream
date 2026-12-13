"""#69 exploratory H cut verification. Requires the LogiStream modules from #135."""
from collections import Counter, defaultdict, deque
from hashlib import sha256
import json
from statistics import median
from logistream.core.proof_tasks import Config, generate, oracle
from reproduction.horn_budget_followup import adapt
from reproduction.horn_budget_solver import Meter, Stop, cone, make_index, run, verify

BASE = "7c0cf329eec02e467501dab6c1fee010934df9c6"
INDICES = range(12000, 12384)
CAPS = (256, 512, 768, 2048)
MODES = ("scan", "witness", "witness_write")
CONFIG = Config(depth=6, branch=2, distractors=3, constants=24)


def reference_cut(q, blocked):
    """Independent audit only: no index, no position hints, inspect original rules."""
    return (q.goal in blocked and not (q.facts & blocked)
            and all(h not in blocked or not blocked.isdisjoint(body)
                    for h, body in q.rules))


def _check_witness(q, producers, blocked, hints, m):
    """Producers MUST be built locally from this query; never accept an external index."""
    m.tick()
    if type(blocked) is not set or type(hints) is not dict or q.goal not in blocked:
        return False
    checked = 0
    for h in blocked:
        m.tick()
        if type(h) is not int or h in q.facts:
            return False
        for i in producers.get(h, ()):
            m.tick()
            head, body = q.rules[i]
            j = hints.get(i)
            if head != h or type(j) is not int or not 0 <= j < len(body):
                return False
            m.tick()
            if body[j] not in blocked:
                return False
            checked += 1
    return checked == len(hints)


def _search(q, prod, consumers, empty, allowed, mode, m):
    """Same order and tick convention as the slice_resume forward stage.

    This route always resumes the same queue, so pausing is unnecessary.
    A blocked rule's first missing body offset is available during export.
    """
    proof_of, remaining, queue = {}, {}, deque()
    for f in sorted(q.facts):
        m.tick()
        if f in allowed:
            proof_of[f] = None
            queue.append(f)
    for i in empty:
        m.tick()
        h = q.rules[i][0]
        if h in allowed and h not in proof_of:
            proof_of[h] = i
            queue.append(h)
    while queue and q.goal not in proof_of:
        m.tick()
        for i in consumers.get(queue.popleft(), ()):
            m.tick()
            head, body = q.rules[i]
            if head not in allowed or head in proof_of:
                continue
            remaining[i] = remaining.get(i, len(body)) - 1
            if not remaining[i]:
                proof_of[head] = i
                queue.append(head)
    if q.goal in proof_of:
        proof, seen, todo = [], set(), [(q.goal, False)]
        while todo:
            m.tick()
            h, after = todo.pop()
            if h in seen or proof_of[h] is None:
                continue
            i = proof_of[h]
            if after:
                proof.append(i)
                seen.add(h)
            else:
                todo.append((h, True))
                for atom in q.rules[i][1]:
                    m.tick()
                    todo.append((atom, False))
        return True, proof, {}
    blocked, todo, hints = {q.goal}, [q.goal], {}
    while todo:
        m.tick()
        for i in prod.get(todo.pop(), ()):
            m.tick()
            for j, b in enumerate(q.rules[i][1]):
                m.tick()
                if b in proof_of:
                    continue
                if mode != "scan":
                    if mode == "witness_write":
                        m.tick()
                    hints[i] = j
                if b not in blocked:
                    blocked.add(b)
                    todo.append(b)
                break
            else:
                raise ValueError("inconsistent closure")
    return False, blocked, hints


def trial(q, mode, cap):
    if mode not in MODES or type(cap) is not int or cap < 0:
        raise ValueError("invalid trial settings")
    m = Meter(cap)
    status, reason, certified = "UNKNOWN", "", None
    try:
        # Index originates here, is never supplied by the certificate producer,
        # and is not modified after construction.
        prod, consumers, empty = make_index(q, m)
        m.phase = "slice"
        allowed = cone(q, prod, m)
        m.phase = "search"
        positive, cert, hints = _search(q, prod, consumers, empty, allowed, mode, m)
        m.phase = "check"
        if positive or mode == "scan":
            ok = verify(q, prod, positive, cert, m)
        else:
            ok = _check_witness(q, prod, cert, hints, m)
        if ok:
            status = "VERIFIED" if positive else "NONDERIVED"
            if not positive:
                certified = cert
        else:
            reason = "invalid_certificate"
    except Stop:
        reason = m.phase
    return dict(status=status, stop=reason, used=m.used, **m.costs), certified


def compare():
    def task(i):
        return generate("test", i, CONFIG)
    earlier = {task(i).fingerprint for i in (*range(500), *range(7000, 7256))}
    fingerprints = []
    summary = {cap: {k: Counter() for k in MODES} for cap in CAPS}
    changes = {cap: {k: {"gained": [], "lost": []} for k in MODES[1:]} for cap in CAPS}
    totals = Counter()
    unlimited = defaultdict(list)
    for i in INDICES:
        t = task(i)
        fingerprints.append(t.fingerprint)
        q = adapt(t)
        expected = "VERIFIED" if oracle(t.snapshot, t.query) else "NONDERIVED"
        totals[expected] += 1
        for cap in CAPS:
            original = run(q, "slice_resume", cap)
            for mode in MODES:
                o, blocked = trial(q, mode, cap)
                if o["status"] not in (expected, "UNKNOWN") or o["stop"] == "invalid_certificate":
                    raise ValueError(("wrong outcome", i, cap, mode))
                if o["used"] > cap or o["used"] != sum(o[k] for k in ("index","search","slice","check")):
                    raise ValueError("meter mismatch")
                if mode == "scan" or expected == "VERIFIED":
                    if any(original[k] != v for k,v in o.items()):
                        raise ValueError(("replay mismatch", i, cap, mode))
                if o["status"] == "NONDERIVED":
                    if not reference_cut(q, blocked):
                        raise ValueError("independent full-rule certificate rejection")
                    totals["audited_non_derivations"] += 1
                c = summary[cap][mode]
                if expected == "VERIFIED":
                    c["positive_decided"] += int(o["status"] == expected)
                    continue
                c["negative_decided"] += int(o["status"] == expected)
                if o["stop"]:
                    c["negative_stop_"+o["stop"]] += 1
                c["negative_work"] += o["used"]
                if mode != "scan" and o["status"] != original["status"]:
                    tag = "gained" if original["status"] == "UNKNOWN" else "lost"
                    changes[cap][mode][tag].append(i)
        if expected == "NONDERIVED":
            for mode in MODES:
                o, cert = trial(q, mode, 100000)
                if o["status"] != expected or not reference_cut(q, cert):
                    raise ValueError("uncapped reference mismatch")
                for k in ("used","check","index","search","slice"):
                    unlimited[(mode,k)].append(o[k])
    if len(set(fingerprints)) != len(INDICES) or set(fingerprints) & earlier:
        raise ValueError("duplicate or overlap")
    stats = {mode:{k:dict(median=median(v),total=sum(v)) for (r,k),v in unlimited.items() if r==mode}
             for mode in MODES}
    return dict(base=BASE, test_indices=[INDICES.start, INDICES.stop-1], prior_fingerprint_overlap=0,
                fingerprint_sha256=sha256("".join(fingerprints).encode()).hexdigest(),
                totals=totals,caps=summary,negative_changes_vs_scan=changes,negative_high_cap=stats)


if __name__ == "__main__":
    print(json.dumps(compare(),sort_keys=True,indent=2))
