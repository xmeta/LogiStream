"""Direct Rust/Python status and proof differential; no saved results modified."""
import subprocess
from pathlib import Path

from logistream.core.semantic_core import Snapshot, ancestor_rules, atom, derive, verify
from logistream.core.demand_core import Index


def main():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["cargo", "+1.85.1", "run", "--locked", "--offline", "--quiet",
         "--manifest-path", str(root / "rust/semantic-kernel/Cargo.toml"),
         "--example", "differential"],
        cwd=root, check=True, capture_output=True, text=True,
    )
    domain = ("a", "b", "c")
    rules = ancestor_rules(domain)
    cases = {}
    for mask in range(512):
        facts = frozenset(
            ("parent", a, b) for x, a in enumerate(domain)
            for y, b in enumerate(domain) if mask & (1 << (3*x+y))
        )
        snapshot = Snapshot(mask, facts, rules)
        _, seen = derive(snapshot)
        cases[mask] = (snapshot, seen, Index(snapshot))
    keys = set()
    proved = 0
    for line in result.stdout.splitlines():
        mask, x, y, mode, status, encoded = line.split("\t")
        mask, x, y = map(int, (mask, x, y))
        assert 0 <= x < 3 and 0 <= y < 3 and mode in ("scan", "all", "demand", "bounded")
        key = (mask, x, y, mode)
        assert key not in keys, key
        keys.add(key)
        snapshot, seen, index = cases[mask]
        query = ("ancestor", domain[x], domain[y])
        expected = "PROVED" if query in seen else "NONDERIVED"
        assert status == expected, (key, status, expected)
        if mode in ("all", "demand"):
            py_status, _, _ = index.checked(query, mode=mode)
            assert status == py_status, key
        if status == "PROVED":
            nodes = []
            for node in encoded.split(";"):
                text, rule, refs = node.split(":")
                nodes.append((atom(text), int(rule), tuple(map(int, refs.split(","))) if refs else ()))
            assert verify(snapshot, snapshot.identity, query, tuple(nodes)), key
            proved += 1
        else:
            assert not encoded, key
    expected_keys = {(m, x, y, mode) for m in range(512) for x in range(3)
                     for y in range(3) for mode in ("scan", "all", "demand", "bounded")}
    assert keys == expected_keys
    print(f"PASS Rust/Python: {len(keys)} status comparisons, {proved} independently checked positive certificates")


if __name__ == "__main__":
    main()
