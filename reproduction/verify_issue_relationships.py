"""Validate the explicitly managed issue relationships, not live GitHub state."""
import json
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


def acyclic(pairs, name):
    graph = {}
    for a, b in pairs:
        graph.setdefault(a, set()).add(b)
    visiting, done = set(), set()

    def visit(node):
        if node in visiting:
            raise ValueError(f"{name}: cycle")
        if node in done:
            return
        visiting.add(node)
        for other in graph.get(node, ()):
            visit(other)
        visiting.remove(node)
        done.add(node)

    for node in graph:
        visit(node)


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
    except (OSError, ValueError, RecursionError) as exc:
        raise SystemExit(f"issue relationship validation failed: {exc}")
    print(f"validated {counts[0]} parent links, {counts[1]} mandatory dependencies, {counts[2]} scoped dependencies (offline)")


if __name__ == "__main__":
    main()
