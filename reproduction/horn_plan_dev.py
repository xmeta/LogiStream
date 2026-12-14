"""#205 fixed synthetic ordering discriminator, not a deployment policy."""
from collections import ChainMap
from itertools import chain
import json
from reproduction.horn_budget_solver import Query, Meter, Stop, make_index, oracle, suspended, verify
from reproduction.horn_ring_dev import cases, CAPS


def fixtures():
    for (size, shared, support), q in cases():
        yield f"ring-{size}-{int(shared)}-{int(support)}", q
    # One deep producer plus dead alternatives, vs three already known facts.
    for width in (1, 16, 32):
        deep = ((10, (11,)), (11, (12,)), (12, (1,)))
        extra = tuple((10, (100+i,)) for i in range(width-1))
        for reverse in (False, True):
            roots = ((0, (10,)), (0, (1, 2, 3)))
            if reverse:
                roots = roots[::-1]
            yield f"fork-{width}-{int(reverse)}", Query(frozenset((1, 2, 3)), roots+deep+extra, 0)


def solve(q, mode, cap):
    if mode not in ("A", "B", "C") or type(cap) is not int or cap < 1:
        raise ValueError("one output credit required")
    m = Meter(cap)
    m.costs.update(output=0, estimate=0, export=0)
    m.phase = "output"
    m.tick()  # reserve exactly one outcome, even for UNKNOWN
    status, stop = "UNKNOWN", ""
    try:
        m.phase = "index"
        prod, _, _ = make_index(q, m)
        prod_search = prod
        if mode != "A":
            # Estimate local certificate check length + first unresolved child's
            # enqueue cost. Move only the best root rule, preserving other ties.
            m.phase = "estimate"
            roots = prod.get(q.goal, ())
            best = None
            for j, i in enumerate(roots):
                m.tick()
                body = q.rules[i][1]
                score = 1 + len(body)
                for b in body:
                    m.tick()
                    if b not in q.facts:
                        score += len(prod.get(b, ()))
                        break
                best = min(best, (score, j)) if best is not None else (score, j)
            if best is not None:
                planned = []
                for i in roots:
                    m.tick()
                    if i != roots[best[1]]:
                        planned.append(i)
                m.tick()
                ordered = chain((roots[best[1]],), planned)
                # No permutation of the checker's original producer map.
                prod_search = ChainMap({q.goal: ordered if mode == "C" else roots}, prod)
        m.phase = "search"
        yes, candidate = suspended(q, prod_search, m, False)
        # Candidate construction within suspended remains in search. Here
        # materialize a separate checker input; no charge twice for the same write.
        m.phase = "export"
        cert = [] if yes else set()
        for entry in candidate:
            m.tick()
            if yes:
                cert.append(entry)
            else:
                cert.add(entry)
        m.phase = "check"
        if not verify(q, prod, yes, cert, m):
            raise AssertionError("certificate")
        status = "VERIFIED" if yes else "NONDERIVED"
    except Stop:
        stop = m.phase
    if sum(m.costs.values()) != m.used or m.used > cap:
        raise AssertionError("meter")
    return dict(status=status, stop=stop, used=m.used, costs=m.costs)


def report(caps=CAPS):
    rows = []
    for key, query in fixtures():
        expected = "VERIFIED" if oracle(query) else "NONDERIVED"
        for cap in caps:
            runs = {k: solve(query, k, cap) for k in "ABC"}
            if any(r["status"] not in (expected, "UNKNOWN") for r in runs.values()):
                raise AssertionError("oracle")
            rows.append(dict(key=key, cap=cap, expected=expected, runs=runs))
    return rows


if __name__ == "__main__":
    print(json.dumps(report()))
