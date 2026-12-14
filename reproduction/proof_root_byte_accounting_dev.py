"""#206: account actual canonical LSRA/1 frame bytes, not persistent costs."""
from contextlib import closing
from dataclasses import asdict, dataclass
import json

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import admit, raw
from reproduction import proof_root_layouts_dev as layouts
from reproduction import proof_root_manifest_dev as manifest
from reproduction.rust_wire_interop import Cursor


@dataclass(frozen=True)
class Sections:
    format_layout: int
    ledger_tip: int
    context_length: int
    context: int
    query: int
    root_count: int
    rule_ids: int
    arity_fields: int
    flat_pairs: int
    pool_count: int
    pool_pairs: int
    references: int

    @property
    def total(self):
        return sum(asdict(self).values())

    @property
    def common(self):
        return (self.format_layout + self.ledger_tip + self.context_length + self.context
                + self.query + self.root_count + self.rule_ids + self.arity_fields)


def account(layout, frame, *, ledger, tip, rules, query, roots):
    """Return no accounting for frames outside the exact admitted workset."""
    decoded = layouts.decode(layout, frame, ledger=ledger, tip=tip, rules=rules,
                             query=query, expected_roots=roots)
    if decoded.status is not manifest.Match.SAME:
        return None
    r = Cursor(frame)
    format_layout = len(r.take(len(layouts.MAGIC) + 1))
    ledger_tip = len(r.take(32))
    start = r.pos
    context = len(r.field())
    context_length = r.pos - start - context
    start = r.pos
    r.atom()
    query_bytes = r.pos - start
    pool_count = pool_pairs = 0
    if layout is layouts.Layout.INTERNED:
        start = r.pos
        entries = r.integer()
        pool_count = r.pos - start
        pool_pairs = len(r.take(entries * 16))
    start = r.pos
    n_roots = r.integer()
    root_count = r.pos - start
    rules_bytes = arity = flat_pairs = references = 0
    for _ in range(n_roots):
        rules_bytes += len(r.take(8))
        start = r.pos
        n_leaves = r.integer()
        arity += r.pos - start
        if layout is layouts.Layout.FLAT:
            flat_pairs += len(r.take(n_leaves * 16))
        else:
            references += len(r.take(n_leaves * 8))
    result = Sections(format_layout, ledger_tip, context_length, context, query_bytes,
                      root_count, rules_bytes, arity, flat_pairs, pool_count, pool_pairs,
                      references)
    if result.total != r.pos or r.pos != len(frame):
        raise RuntimeError("LSRA/1 byte accounting does not cover the admitted frame")
    return result


def pair(*, ledger, tip, rules, query, roots):
    """Build and check both real output frames under the same pinned policy."""
    same = dict(ledger=ledger, tip=tip, rules=rules, query=query, roots=roots)
    parts = []
    for layout in (layouts.Layout.FLAT, layouts.Layout.INTERNED):
        frame = layouts.encode(layout, **same)
        counted = account(layout, frame, **same)
        if counted is None:
            raise RuntimeError("encoded frame did not match the common workset")
        parts.append(counted)
    flat, interned = parts
    occurrences = sum(len(root.origins) for root in roots)
    unique = len({origin for root in roots for origin in root.origins})
    difference = interned.total - flat.total
    if flat.common != interned.common or difference != 8 * (1 + 2*unique - occurrences):
        raise RuntimeError("LSRA/1 byte equation disagrees with actual encoded sections")
    return dict(roots=len(roots), occurrences=occurrences, unique_pairs=unique,
                flat=dict(asdict(flat), total=flat.total),
                interned=dict(asdict(interned), total=interned.total),
                interned_minus_flat=difference)


def _fixture(edges, goal, bodies, retained):
    events = []
    for edge in edges:
        events += [raw(edge, "same-report"), admit(edge, len(events) + 1)]
    rules = tuple((goal, tuple(("parent", *edges[i]) for i in body) if body else (goal,))
                  for body in bodies)
    roots = tuple(manifest.Root(i, tuple(manifest.Origin(2*j + 1, 2*j + 2) for j in body))
                  for i, body in enumerate(bodies) if body)
    with closing(Ledger(":memory:")) as ledger:
        tip = ledger.append(GENESIS, events)
        return [pair(ledger=ledger, tip=tip, rules=rules, query=goal, roots=roots[:n])
                for n in retained]


def report():
    """Small hand-selected development controls, not a performance/evidence panel."""
    edges = (("a", "b"), ("b", "c"), ("c", "d"), ("d", "e"), ("e", "f"))
    base = _fixture(edges[:3], ("ancestor", "a", "d"), ((0, 1), (0, 2), (1, 2), ()), (2,))
    # Pair routes contain A; the two triples do not. The distinct support sets
    # are inclusion-incomparable. All three retained root sets share one context.
    antichain = _fixture(edges, ("ancestor", "a", "f"),
                         ((0, 1), (0, 2), (0, 3), (0, 4), (1, 2, 3), (1, 2, 4)),
                         (4, 5, 6))
    rows = [dict(row, case=name) for name, row in zip(
        ("original_ab_ac", "antichain_four", "antichain_five", "antichain_six"),
        (*base, *antichain), strict=True)]
    return dict(scope="canonical LSRA/1 frames only", persistent_total="UNDEFINED",
                excluded=("source-ledger storage", "retained versions and locators",
                          "reverse dependencies and invalidation state",
                          "staging, journal and recovery", "physical allocation and runtime"),
                rows=rows)


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
