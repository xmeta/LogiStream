"""#72: checked positive ground proofs to synthetic, source-bound event bounds."""
from dataclasses import dataclass
from sqlite3 import Error as StorageError

from logistream.core.ledger import Answer, Ledger, parse, transition
from logistream.core.semantic_core import Snapshot
from reproduction.dependent_bounds import Model, Refusal, evaluate, interval, require


@dataclass(frozen=True)
class Identity:
    subject: tuple
    time: int
    model: str


@dataclass(frozen=True)
class Estimate:
    tip: str
    event: int              # 1-based original Record, never the ADMIT
    identity: Identity
    bounds: tuple


@dataclass(frozen=True)
class Origin:
    estimate: Estimate
    source: str
    status: str


@dataclass(frozen=True)
class Endpoint:
    tip: str
    event: int
    identity: Identity


@dataclass(frozen=True)
class Joint:
    """Caller-supplied simultaneous constraint, not an independence witness."""
    left: Endpoint
    right: Endpoint
    bounds: tuple
    source: str


def _typed(key):
    return (type(key) is Identity and type(key.time) is int and type(key.model) is str
            and type(key.subject) is tuple and all(type(x) is str for x in key.subject))


@dataclass(frozen=True, eq=False)
class AxiomScope:
    """Trusted caller's local allowlist, not an assertion from a proof producer.

    The same contents under a different scope do not carry an authorization.
    Only positive parent axioms exist in this ledger profile.
    """
    name: str
    tip: str
    snapshot: Snapshot
    approved: tuple  # Endpoint entries selected independently of submitted paths


@dataclass(frozen=True)
class AxiomLeaf:
    scope: AxiomScope
    endpoint: Endpoint


def _checked_axioms(scope, leaves, supporting, snapshot, tip, records, time, model):
    if scope is None:
        require(not leaves, "axiom_scope")
        return {}
    require(type(scope) is AxiomScope and type(scope.name) is str and scope.name.strip()
            and type(scope.tip) is str and scope.tip == tip
            and type(scope.snapshot) is Snapshot and scope.snapshot == snapshot
            and scope.snapshot.identity == snapshot.identity, "axiom_scope")
    require(type(scope.approved) is tuple and len(scope.approved) <= 3, "axiom_scope")
    authorized = {}
    for ep in scope.approved:
        require(type(ep) is Endpoint and type(ep.event) is int and type(ep.tip) is str
                and ep.tip == tip and _typed(ep.identity)
                and supporting.get(ep.identity.subject) == ep.event
                and ep.event not in authorized, "axiom_binding")
        r = records[ep.event - 1]
        require(ep.identity == Identity(parse(r.raw, "parent"), r.acquired, model)
                and ep.identity.time == time, "axiom_scope")
        authorized[ep.event] = ep
    # Authorization is exact membership and current ledger replay, not a tag.
    checked = {}
    for leaf in leaves:
        require(type(leaf) is AxiomLeaf and leaf.scope is scope
                and type(leaf.endpoint) is Endpoint and type(leaf.endpoint.event) is int
                and authorized.get(leaf.endpoint.event) is leaf.endpoint
                and leaf.endpoint.event not in checked, "axiom_binding")
        checked[leaf.endpoint.event] = leaf.endpoint
    require(checked == authorized, "incomplete")
    return checked


def _support_pairs(joints, origins, supporting, axioms):
    rows = []
    for j in joints:
        require(type(j) is Joint and type(j.source) is str and j.source.strip(), "joint_source")
        for end in (j.left, j.right):
            require(type(end) is Endpoint and type(end.event) is int
                    and end.event in supporting and type(end.tip) is str, "joint_binding")
            bound = axioms[end.event] if end.event in axioms else origins[end.event].estimate
            require(end.tip == bound.tip and _typed(end.identity)
                    and end.identity == bound.identity, "joint_scope")
        require(j.left.event != j.right.event, "joint_binding")
        rows.append((str(j.left.event), str(j.right.event), interval(j.bounds)))
    return tuple(rows)


def _leaves(answer):
    """Topological pass on the reachable cone only; do not expand shared paths."""
    nodes = answer.proof
    needed = {len(nodes) - 1}
    for i in reversed(range(len(nodes))):
        if i in needed:
            needed.update(nodes[i][2])
    dependencies = {}
    leaves = set()
    for i in sorted(needed):
        atom, rule, refs = nodes[i]
        below = set()
        for ref in refs:
            below.update(dependencies[ref])
        # Backward references alone do not rule out a proposition depending
        # on another occurrence of itself. Conservatively reject such paths.
        require(atom not in below, "self_support")
        dependencies[i] = below | {atom}
        if rule == -1:
            leaves.add(atom)
    return frozenset(leaves)


def _channel(origins, paths, label, pairs=(), fixed=()):
    # IDs have already been bound one-to-one within this channel.
    roots = tuple((str(x.estimate.event), x.estimate.bounds) for x in origins)
    # Absorption: retain all provenance, but no extra support for E OR (E AND F).
    minimal = tuple(p for p in paths if not any(set(q) < set(p) for q in paths))
    gates = tuple((f"path{i}", "and", tuple(map(str, path))) for i, path in enumerate(minimal))
    model = Model(roots, gates + ((label, "or", tuple(g[0] for g in gates)),), joints=pairs, fixed=fixed)
    result = evaluate(model, label)
    if result["status"] != "OK":
        raise Refusal(result["reason"])
    return dict(root=label, origins=origins, paths=paths,
                outer=result["outer"], exact=result["exact"],
                outer_role=result["outer_role"], exact_role=result["exact_role"])


def project(store, tip, text, answers, estimates, time, model, *, joints=(), scope=None, axioms=()):
    """Trusted caller selects current tip, target, scope and synthetic estimates.

    Return bounds on the supplied support routes and separately on recorded
    objections to their premises. Neither is P(query) or P(not query).
    """
    try:
        require(type(store) is Ledger and type(tip) is str and type(text) is str)
        require(type(time) is int and 0 <= time < 2**63)
        require(type(model) is str and model.strip())
        require(type(answers) is tuple and answers and type(estimates) is tuple)
        require(type(joints) is tuple and type(axioms) is tuple)
        require(len(axioms) <= 3, "capacity")
        require(len(answers) <= 16 and len(estimates) <= 6 and len(joints) <= 6, "capacity")
        try:
            snapshot, records, _ = store.read(tip)
        except RecursionError:
            # A corrupt JSON event can exceed decoder depth before replay.
            return dict(status="UNKNOWN", reason="invalid")
        query = parse(text, "ancestor")
        routes = set()
        for answer in answers:
            require(type(answer) is Answer and answer.recheck(snapshot, tip, text), "proof")
            routes.add(_leaves(answer))
        used = frozenset().union(*routes)
        require(len(used) <= 3, "capacity")

        # Snapshot.facts loses multiplicity, so reconstruct active originals.
        history, active = [], {}
        for r in records:
            transition(history, active, r)
        supporting = {}
        opposing = {}
        for event, fact in active.items():
            if fact in used:
                require(fact not in supporting, "ambiguous_origin")
                supporting[fact] = event
        require(set(supporting) == used, "missing_origin")
        for event, r in enumerate(records, 1):
            if r.status == "REFUTED":
                fact = parse(r.raw, "parent")
                if fact in used:
                    require(fact not in opposing, "ambiguous_objection")
                    opposing[fact] = event

        checked = _checked_axioms(scope, axioms, supporting, snapshot, tip, records, time, model)
        uncertain = set(supporting.values()) - checked.keys()
        expected = uncertain | set(opposing.values())
        origins = {}
        for e in estimates:
            require(type(e) is Estimate and type(e.event) is int and e.event in expected
                    and e.event not in origins and type(e.tip) is str and e.tip == tip, "binding")
            r = records[e.event - 1]
            key = e.identity
            require(_typed(key) and key == Identity(parse(r.raw, "parent"), r.acquired, model)
                    and key.time == time, "scope")
            interval(e.bounds)
            origins[e.event] = Origin(e, r.source, r.status)
        require(set(origins) == expected, "incomplete")
        paths = tuple(sorted(tuple(sorted(supporting[f] for f in route)) for route in routes))
        pairs = _support_pairs(joints, origins, set(supporting.values()), checked)
        positive = _channel(tuple(origins[i] for i in sorted(uncertain)),
                            paths, "support", pairs, tuple((str(i), True) for i in sorted(checked)))
        if checked:
            positive["axioms"] = axioms
            positive["axiom_sources"] = tuple((i, records[i-1]) for i in sorted(checked))
        if joints:
            positive["joints"] = joints  # all source rows, before pair normalization
        negative = None
        if opposing:
            ids = sorted(opposing.values())
            negative = _channel(tuple(origins[i] for i in ids), tuple((i,) for i in ids), "objection")
        return dict(status="OK", tip=tip, snapshot=snapshot.identity, query=query,
                    support=positive, opposition=negative)
    except StorageError:
        return dict(status="UNKNOWN", reason="storage")
    except Refusal as exc:
        return dict(status="UNKNOWN", reason=str(exc))
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
        return dict(status="UNKNOWN", reason="invalid")
