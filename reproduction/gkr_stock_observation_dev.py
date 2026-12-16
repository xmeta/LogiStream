"""Synthetic development binding for one synthetic count and its explicit metadata."""
from dataclasses import dataclass, replace
from datetime import date

from logistream.core import gkr as g, gkr_replay as r

# Fixed caller-side vocabulary for this fixture; not a conversion table.
VOCABULARY = (("piece", "piece-v1", "fixture unit source: pieces"),
              ("box", "box-v1", "fixture unit source: boxes"))


@dataclass(frozen=True, eq=False)
class Receipt:
    quantity: r.BoundResult
    metadata: r.BoundResult
    definition: tuple
    allocation: tuple  # (total, quantity cap, metadata cap, unallocated)


def _scope(q, total, quantity_cap, metadata_cap):
    if (type(q) is not g.Query or q.entity != "sku" or q.attribute != "stock_count"
            or q.context.tz != "UTC"
            or any(type(n) is not int or n < 0 for n in (total, quantity_cap, metadata_cap))
            or quantity_cap + metadata_cap > total):
        return None
    return (replace(q, attribute="stock_count_context"),
            (total, quantity_cap, metadata_cap, total - quantity_cap - metadata_cap))


def _definition(store, q, metadata_q, quantity, metadata):
    if quantity is None or metadata is None:
        return None
    rows = {}
    for expected, bound in ((q, quantity), (metadata_q, metadata)):
        result = bound.result
        if result.status != g.VALUE or result.rule:
            return None
        matches = [row for row in store.log if row.rid in result.deps
                   and type(row) is g.Fact]
        if (len(matches) != 1 or matches[0].entity != expected.entity
                or matches[0].attribute != expected.attribute
                or matches[0].kind != "BaseHistorical"
                or matches[0].status not in ("Observed", "Reported")):
            return None
        rows[expected.attribute] = matches[0]
    raw, context = rows[q.attribute], rows[metadata_q.attribute]
    if type(raw.value) is not int or raw.value < 0:
        return None
    val = context.value
    if type(val) is not tuple or len(val) != 4:
        return None
    rid, unit, observed, definition_id = val
    if (type(rid) is not str or rid != raw.rid or type(unit) is not str
            or type(definition_id) is not str or type(observed) is not date
            or observed > context.known_at or observed > q.t_known):
        return None
    return next((x for x in VOCABULARY if x[:2] == (unit, definition_id)), None)


def bind(store, snapshot, q, total, quantity_cap, metadata_cap):
    scope = _scope(q, total, quantity_cap, metadata_cap)
    if scope is None:
        return None
    metadata_q, allocation = scope
    quantity = r.bind(store, snapshot, q, quantity_cap)
    metadata = r.bind(store, snapshot, metadata_q, metadata_cap)
    definition = _definition(store, q, metadata_q, quantity, metadata)
    if definition is not None:
        return Receipt(quantity, metadata, definition, allocation)
    return None


def replay(store, snapshot, q, total, quantity_cap, metadata_cap, candidate):
    scope = _scope(q, total, quantity_cap, metadata_cap)
    if scope is None or type(candidate) is not Receipt:
        return None
    metadata_q, allocation = scope
    if (type(candidate.allocation) is not tuple
            or any(type(n) is not int for n in candidate.allocation)
            or candidate.allocation != allocation):
        return None
    # Each existing replay performs one fresh evaluation within its assigned cap.
    # No second bind pass; derive only from original facts after exact agreement.
    if (r.replay(store, snapshot, q, quantity_cap, candidate.quantity) is None
            or r.replay(store, snapshot, metadata_q, metadata_cap, candidate.metadata) is None):
        return None
    definition = _definition(store, q, metadata_q, candidate.quantity, candidate.metadata)
    if (definition is None or type(candidate.definition) is not tuple
            or any(type(s) is not str for s in candidate.definition)
            or candidate.definition != definition):
        return None
    return definition
