"""Test-only independent Python wire v1 codec for fixed admitted fixtures.

Trust context is constructed out of band. This is not a general typed admission
API, a production decoder, or an authentication protocol.
"""
import itertools
import json
from pathlib import Path
import re
import struct
import subprocess

from logistream.core.semantic_core import Snapshot, verify

PREDICATES = ("ancestor", "likes", "parent", "prami")
SORTS = ("entity", "person", "object")
TOKEN = re.compile(rb"[a-z][a-z0-9_]*")
LIMITS = (16384, 20, 20, 100)
Q = ("likes", "a", "o")
WRONG = ("parent", "a", "b")
VARIANTS = ("base", "source", "domain", "templates", "origins", "rules", "facts", "version")


def u64(n):
    return struct.pack(">Q", n)


def seq(values):
    return u64(len(values)) + b"".join(values)


def tok(s):
    raw = s.encode("ascii")
    if TOKEN.fullmatch(raw) is None:
        raise ValueError("token")
    return u64(len(raw)) + raw


def pred(p):
    return bytes([PREDICATES.index(p)])


def sort(s):
    return bytes([SORTS.index(s)])


def atom(a):
    p, x, y = a
    return pred(p) + tok(x) + tok(y)


def pattern(p):
    name, *terms = p
    return pred(name) + b"".join(
        b"\x01" + u64(t) if type(t) is int else b"\x00" + tok(t) for t in terms
    )


def context(variant="base"):
    # Explicit known-admitted fixture; no Rust output used as trusted input.
    schema = {"ancestor": ("person", "person"), "likes": ("person", "object"),
              "parent": ("person", "person"), "prami": ("entity", "entity")}
    domain = {"a": "person", "b": "person", "e": "entity", "o": "object"}
    if variant == "domain":
        domain["p"] = "object"
    body = (("parent", 0, "b"),) * 2
    templates = [(13 if variant == "source" else 11, ("person",), ("likes", 0, "o"), body),
                 (12, ("person",), ("likes", 0, "o"), body),
                 (22, (), ("prami", "e", "e"), (("ancestor", "a", "b"),))]
    rules, origins = [], []
    # Independent Cartesian lowering for the known fixture.
    for source, variables, head, premises in templates:
        choices = [sorted(c for c, s in domain.items() if s == v) for v in variables]
        for binding in itertools.product(*choices):
            def instantiate(p):
                return tuple(binding[t] if type(t) is int else t for t in p)
            rules.append((instantiate(head), tuple(map(instantiate, premises))))
            origins.append((source, binding))
    if variant == "templates":
        templates[0], templates[1] = templates[1], templates[0]
    elif variant == "origins":
        origins[0], origins[2] = origins[2], origins[0]
    elif variant == "rules":
        rules[0], rules[1] = rules[1], rules[0]
        origins[0], origins[1] = origins[1], origins[0]
    facts = {("ancestor", "a", "b"), ("likes", "b", "o"), ("parent", "a", "b")}
    if variant == "facts":
        facts.remove(("likes", "b", "o"))
    snap = Snapshot(8 if variant == "version" else 7, frozenset(facts), tuple(rules))
    meta = (
        seq([pred(p) + b"".join(map(sort, schema[p])) for p in PREDICATES if p in schema])
        + seq([tok(c) + sort(s) for c, s in sorted(domain.items())])
        + seq([u64(i) + seq(list(map(sort, vs))) + pattern(h) + seq(list(map(pattern, b)))
               for i, vs, h, b in templates])
        + seq([u64(i) + seq(list(map(tok, bs))) for i, bs in origins])
    )
    return snap, meta


def snapshot_bytes(s):
    return (b"LSGS\x01" + u64(s.version) + seq([atom(a) for a in sorted(s.facts)])
            + seq([atom(h) + seq(list(map(atom, b))) for h, b in s.rules]))


def encode_ground(s, steps):
    assert verify(s, s.identity, Q, steps)
    identity = snapshot_bytes(s)
    return (b"LSPF\x01" + u64(len(identity)) + identity
            + seq([b"\x00" + atom(a) if r == -1 else
                   b"\x01" + atom(a) + u64(r) + seq(list(map(u64, refs)))
                   for a, r, refs in steps]))


class Cursor:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, n):
        if n > len(self.data) - self.pos:
            raise ValueError("truncated")
        start = self.pos
        self.pos += n
        return self.data[start:self.pos]

    def integer(self):
        return struct.unpack(">Q", self.take(8))[0]

    def byte(self):
        return self.take(1)[0]

    def field(self):
        return self.take(self.integer())

    def atom(self):
        p = self.byte()
        if p >= len(PREDICATES):
            raise ValueError("predicate")
        args = [self.field(), self.field()]
        if not all(TOKEN.fullmatch(a) for a in args):
            raise ValueError("token")
        return (PREDICATES[p], *(a.decode("ascii") for a in args))


def accepts(kind, ctx, q, limits, raw):
    max_bytes, max_nodes, max_refs, fuel = limits
    if len(raw) > max_bytes:
        return False
    snap, meta = ctx
    try:
        c = Cursor(raw)
        if kind == "typed":
            if c.take(5) != b"LSTP\x01" or c.field() != meta:
                return False
        if c.take(5) != b"LSPF\x01" or c.field() != snapshot_bytes(snap):
            return False
        count = c.integer()
        if not 0 < count <= min(max_nodes, fuel):
            return False
        fuel -= count
        nodes = []
        for _ in range(count):
            tag, a = c.byte(), c.atom()
            if tag == 0:
                nodes.append((a, -1, ()))
            elif tag == 1:
                rule, n = c.integer(), c.integer()
                if n > min(max_refs, fuel, (len(raw) - c.pos) // 8):
                    return False
                max_refs -= n
                fuel -= n
                refs = tuple(c.integer() for _ in range(n))
                if any(i >= len(nodes) for i in refs):
                    return False
                nodes.append((a, rule, refs))
            else:
                return False
        return c.pos == len(raw) and verify(snap, snap.identity, q, tuple(nodes), max_nodes)
    except (ValueError, struct.error):
        return False


def main():
    root = Path(__file__).resolve().parents[1]
    contexts = {v: context(v) for v in VARIANTS}
    s, meta = contexts["base"]
    steps = ((("ancestor", "a", "b"), -1, ()), (("likes", "b", "o"), -1, ()),
             (("parent", "a", "b"), -1, ()), (("prami", "e", "e"), 4, (0,)),
             (Q, 0, (2, 2)))
    ground = encode_ground(s, steps)
    typed = b"LSTP\x01" + u64(len(meta)) + meta + ground
    golden = json.loads((root / "reproduction/fixtures/wire_v1.json").read_text())
    assert ground.hex() == golden["ground"] and typed.hex() == golden["typed"]
    records = []

    def add(kind, raw, variant="base", query="good", limits=LIMITS):
        q = Q if query == "good" else WRONG
        expected = accepts(kind, contexts[variant], q, limits, raw)
        records.append((kind, variant, query, *limits, raw.hex() or "-", expected))

    for kind, raw in (("ground", ground), ("typed", typed)):
        exact = (len(raw), 5, 3, 8)
        add(kind, raw, limits=exact)
        assert records[-1][-1]
        for i in range(4):
            limits = list(exact)
            limits[i] -= 1
            add(kind, raw, limits=limits)
            assert not records[-1][-1]
        add(kind, raw, query="wrong")
        assert not records[-1][-1]
        for variant in VARIANTS:
            add(kind, raw, variant)
            # Ground proofs deliberately do not bind type-only metadata.
            expected = variant == "base" or (
                kind == "ground" and variant in ("source", "domain", "templates", "origins")
            )
            assert records[-1][-1] == expected
        for end in range(len(raw)):
            add(kind, raw[:end])
            assert not records[-1][-1]
        for i in range(len(raw)):
            mutated = raw[:i] + bytes([raw[i] ^ 1]) + raw[i + 1:]
            add(kind, mutated)
        add(kind, raw + b"\x00")
        add(kind, raw[:5] + b"\xff" * 8 + raw[13:])
    add("ground", typed)
    add("typed", ground)
    assert not records[-1][-1] and not records[-2][-1]
    # A distinct valid proof (omit irrelevant facts/constant-rule node).
    alternate = encode_ground(s, ((("parent", "a", "b"), -1, ()), (Q, 0, (0, 0))))
    add("ground", alternate)
    add("typed", b"LSTP\x01" + u64(len(meta)) + meta + alternate)
    assert records[-1][-1] and records[-2][-1]
    payload = "".join(" ".join(map(str, row[:-1])) + "\n" for row in records)
    run = subprocess.run(
        ["cargo", "+1.85.1", "run", "--locked", "--offline", "--quiet",
         "--manifest-path", str(root / "rust/semantic-kernel/Cargo.toml"),
         "--example", "wire_interop"],
        input=payload, text=True, capture_output=True, check=True, timeout=120)
    emitted_ground, emitted_typed, *decisions = run.stdout.splitlines()
    assert emitted_ground == "GROUND " + ground.hex()
    assert emitted_typed == "TYPED " + typed.hex()
    assert accepts("ground", contexts["base"], Q, LIMITS, bytes.fromhex(emitted_ground[7:]))
    assert accepts("typed", contexts["base"], Q, LIMITS, bytes.fromhex(emitted_typed[6:]))
    assert len(decisions) == len(records)
    for i, (row, actual) in enumerate(zip(records, decisions)):
        assert actual == ("ACCEPT" if row[-1] else "REJECT"), (i, row[:7], actual)
    accepted = sum(row[-1] for row in records)
    print(f"PASS wire interop: 2 golden vectors, {len(records)} decisions, "
          f"{accepted} accepted, {len(records) - accepted} rejected; "
          f"ground={len(ground)} bytes typed={len(typed)} bytes")


if __name__ == "__main__":
    main()
