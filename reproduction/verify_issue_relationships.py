"""Validate the explicitly managed issue relationships, not live GitHub state."""
import json
import sys
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[1] / "research" / "issue_relationships.json"


def positive_id(value):
    return type(value) is int and value > 0


def key_id(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise ValueError("invalid issue key")
    n = int(value)
    if not positive_id(n) or str(n) != value:
        raise ValueError("noncanonical issue key")
    return n


def edges(mapping, name):
    if not isinstance(mapping, dict):
        raise ValueError(f"{name}: expected object")
    out = set()
    for key, values in mapping.items():
        n = key_id(key)
        if not isinstance(values, list) or not values:
            raise ValueError(f"{name}: expected nonempty list")
        for other in values:
            if not positive_id(other) or other == n or (n, other) in out:
                raise ValueError(f"{name}: invalid or repeated edge")
            out.add((n, other))
    return out


def find_cycle(pairs):
    """Return one deterministic closed walk, or None for a DAG."""
    graph = {}
    for a, b in pairs:
        graph.setdefault(a, set()).add(b)
    active, stack, done = {}, [], set()

    for root in sorted(graph):
        if root in done:
            continue
        active[root] = 0
        stack.append(root)
        children = [iter(sorted(graph[root]))]
        while children:
            try:
                other = next(children[-1])
            except StopIteration:
                children.pop()
                node = stack.pop()
                del active[node]
                done.add(node)
                continue
            if other in active:
                return stack[active[other]:] + [other]
            if other not in done:
                active[other] = len(stack)
                stack.append(other)
                children.append(iter(sorted(graph.get(other, ()))))
    return None


def acyclic(pairs, name):
    cycle = find_cycle(pairs)
    if cycle is not None:
        raise ValueError(f"{name}: cycle: " + " -> ".join(f"#{n}" for n in cycle))


def scoped_cycle_warning(data):
    """Conservative completion-graph check; call only after validate."""
    parents = edges(data["parents"], "parents")
    hard = edges(data["hard_dependencies"], "hard_dependencies")
    scoped = {(row["issue"], row["requires"]) for row in data["scoped_dependencies"]}
    cycle = find_cycle(parents | hard | scoped)
    if cycle is None:
        return None
    path = " -> ".join(f"#{n}" for n in cycle)
    # A parent-completion edge may also be registered as a dependency.
    kinds = (("parent-completion", parents), ("mandatory", hard), ("conditional", scoped))
    labels = ["+".join(label for label, pairs in kinds if edge in pairs)
              for edge in zip(cycle, cycle[1:])]
    return ("potential conditional dependency cycle (all scoped edges assumed active; "
            "condition compatibility not evaluated): " + path + " [edges: " + ", ".join(labels) + "]")


def validate(data):
    expected = {"schema_version", "scope", "parents", "hard_dependencies", "scoped_dependencies"}
    if not isinstance(data, dict) or set(data) != expected:
        raise ValueError("invalid root schema")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ValueError("unsupported schema version")
    if not isinstance(data["scope"], str) or not data["scope"].strip():
        raise ValueError("missing scope")
    parents = edges(data["parents"], "parents")
    hard = edges(data["hard_dependencies"], "hard_dependencies")
    if len({child for _, child in parents}) != len(parents):
        raise ValueError("multiple parents")
    acyclic(parents, "parents")
    acyclic(hard, "hard_dependencies")
    scoped = data["scoped_dependencies"]
    if not isinstance(scoped, list):
        raise ValueError("scoped_dependencies: expected list")
    seen = set()
    for row in scoped:
        if not isinstance(row, dict) or set(row) != {"issue", "requires", "condition"}:
            raise ValueError("invalid scoped dependency")
        a, b, condition = row["issue"], row["requires"], row["condition"]
        if not positive_id(a) or not positive_id(b) or a == b:
            raise ValueError("invalid scoped edge")
        if not isinstance(condition, str) or not condition.strip():
            raise ValueError("missing dependency condition")
        if (a, b) in seen or (a, b) in hard:
            raise ValueError("duplicate or unconditional scoped edge")
        seen.add((a, b))
    # Parent completion depends on its children; mixing a child->parent blocker
    # with that relationship would deadlock completion.
    acyclic(parents | hard, "parent completion / mandatory dependencies")
    return len(parents), len(hard), len(seen)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def main():
    try:
        data = json.loads(DEFAULT.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        counts = validate(data)
        warning = scoped_cycle_warning(data)
    except (OSError, ValueError, RecursionError) as exc:
        raise SystemExit(f"issue relationship validation failed: {exc}")
    if warning is not None:
        print(f"WARNING: {warning}", file=sys.stderr)
    print(f"validated {counts[0]} parent links, {counts[1]} mandatory dependencies, {counts[2]} scoped dependencies (offline)")


if __name__ == "__main__":
    main()
