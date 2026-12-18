"""Private-prototype-ready, purely synthetic R02 candidate comparison ledger."""
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

AUTHORITY = "fixture-independent-oracle-v1"


def token(value):
    if type(value) is not str or re.fullmatch(r"[A-Za-z0-9_.-]+", value) is None:
        raise ValueError("expected an exact token")
    return value


def natural(value, maximum=4096):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("invalid integer bound")
    return value


@dataclass(frozen=True)
class Reading:
    predicate: str
    actor: str
    patient: str
    polarity: str
    day: str
    context: str
    revision: str

    def __post_init__(self):
        for s in (self.predicate, self.actor, self.patient, self.context, self.revision):
            token(s)
        if type(self.polarity) is not str or self.polarity not in ("+", "-"):
            raise ValueError("invalid polarity")
        if type(self.day) is not str or date.fromisoformat(self.day).isoformat() != self.day:
            raise ValueError("noncanonical day")


@dataclass(frozen=True)
class Origin:
    raw_id: str
    start: int
    end: int

    def __post_init__(self):
        token(self.raw_id)
        if natural(self.start) >= natural(self.end):
            raise ValueError("empty or reversed span")


@dataclass(frozen=True)
class Occurrence:
    oid: str
    key: Reading
    origin: Origin

    def __post_init__(self):
        token(self.oid)
        if type(self.key) is not Reading or type(self.origin) is not Origin:
            raise ValueError("untyped occurrence")


@dataclass(frozen=True)
class Fact:
    fid: str
    key: Reading
    origin: Origin

    def __post_init__(self):
        token(self.fid)
        if type(self.key) is not Reading or type(self.origin) is not Origin:
            raise ValueError("untyped fact")


@dataclass(frozen=True)
class Profile:
    scan: int
    raw: int
    distinct: int
    receipts: int

    def __post_init__(self):
        for cap in (self.scan, self.raw, self.distinct, self.receipts):
            natural(cap, 128)
        if self.raw > self.scan or self.distinct > self.scan:
            raise ValueError("view cap exceeds scan cap")


@dataclass(frozen=True)
class Input:
    case_id: str
    input_id: str
    target: Reading
    profile: Profile
    occurrences: tuple
    declared: tuple
    facts: tuple

    def __post_init__(self):
        token(self.case_id)
        token(self.input_id)
        if type(self.target) is not Reading or type(self.profile) is not Profile:
            raise ValueError("untyped case")
        for seq, cls in ((self.occurrences, Occurrence), (self.facts, Fact), (self.declared, str)):
            if type(seq) is not tuple or len(seq) > 128 or any(type(v) is not cls for v in seq):
                raise ValueError("untyped or oversize manifest")
        ids = {x.oid for x in self.occurrences}
        if len(ids) != len(self.occurrences) or set(self.declared) != ids:
            raise ValueError("occurrence manifest does not match predeclared emissions")
        if len({x.fid for x in self.facts}) != len(self.facts):
            raise ValueError("duplicate trusted fact ID")

    def frame(self):
        # Ordering is intentionally absent for the A/B comparison. Multiplicity,
        # exact input/profile, provenance and all initial facts are present.
        record = (
            "r02-dev-v1", self.case_id, self.input_id, asdict(self.target),
            asdict(self.profile), sorted(Counter(self.declared).items()),
            [asdict(x) for x in sorted(self.occurrences, key=lambda o: o.oid)],
            [asdict(x) for x in sorted(self.facts, key=lambda f: f.fid)],
        )
        data = json.dumps(record, sort_keys=True, separators=(",", ":")).encode("ascii")
        return sha256(data).hexdigest()


@dataclass(frozen=True)
class Receipt:
    frame: str
    authority: str
    oid: str
    key: Reading
    origin: Origin
    leaf: str
    status: str


def _check(case, item, slip, known, frame):
    if slip is None:
        return "NO_INDEPENDENT_RECEIPT"
    if type(slip) is not Receipt:
        return "INVALID_RECEIPT"
    if (
        type(slip.frame) is not str or type(slip.authority) is not str
        or type(slip.oid) is not str or type(slip.key) is not Reading
        or type(slip.origin) is not Origin or type(slip.leaf) is not str
        or type(slip.status) is not str
    ):
        return "INVALID_RECEIPT"
    if slip.authority != AUTHORITY:
        return "UNTRUSTED_CHECKER"
    if (slip.frame, slip.oid, slip.key, slip.origin) != (frame, item.oid, case.target, item.origin):
        return "RECEIPT_BINDING_MISMATCH"
    if slip.status != "VERIFIED":
        return "NO_VERIFIED_RECEIPT"
    # Verify the one-leaf synthetic proof against a separate, immutable trust
    # manifest; possession of a VERIFIED-tagged receipt cannot create a fact.
    support = known.get(slip.leaf)
    if support is None or (support.key, support.origin) != (case.target, item.origin):
        return "TRUSTED_LEAF_MISMATCH"
    return "VERIFIED_SYNTHETIC"


def _view(case, items, trusted_receipts, known, frame):
    calls = 0
    status = []
    candidate = False
    verified_origins = {}
    for item in items:
        if item.key != case.target:
            check = "WRONG_TYPED_READING"
        else:
            candidate = True
            if calls == case.profile.receipts:
                check = "RECEIPT_CAP"
            else:
                calls += 1
                check = _check(case, item, trusted_receipts.get(item.oid), known, frame)
            if check == "VERIFIED_SYNTHETIC":
                verified_origins[item.origin] = None
        status.append({"occurrence": item.oid, "reason": check})
    return {
        "candidate_hit": int(candidate),
        "verified_answer_hit": int(bool(verified_origins)),
        "answer_status": "VERIFIED_SYNTHETIC" if verified_origins else "UNKNOWN",
        "receipt_checks": calls,
        "selected_emissions": len(items),
        "checks": status,
        "verified_origins": [asdict(x) for x in verified_origins],
    }


def compare(case, a, b, trusted_receipts):
    """Score two orderings with a separate, authority-owned receipt mapping."""
    if type(case) is not Input or type(trusted_receipts) is not dict:
        raise ValueError("untyped comparison inputs")
    inventory = Counter(case.declared)
    for arm in (a, b):
        if (type(arm) is not tuple or len(arm) != len(case.declared)
                or any(type(i) is not str for i in arm) or Counter(arm) != inventory):
            raise ValueError("both arms must match the exact declared occurrence multiset")
    items = {o.oid: o for o in case.occurrences}
    if any(type(k) is not str or k not in items for k in trusted_receipts):
        raise ValueError("receipt map key not in the occurrence manifest")
    known = {f.fid: f for f in case.facts}
    frame = case.frame()
    out = {"case": case.case_id, "frame": frame, "profile": asdict(case.profile)}
    for label, arm in (("A", a), ("B", b)):
        prefix = [items[oid] for oid in arm[:case.profile.scan]]
        groups = {}
        for item in prefix:
            by_origin = groups.setdefault(item.key, {})
            by_origin.setdefault(item.origin, []).append(item)
        selected = set(tuple(groups)[:case.profile.distinct])
        # Keep occurrence order within the chosen keys. Grouping by origin must
        # never move a later occurrence ahead of an earlier proof-budget slot.
        unique_items = list({item.oid: item for item in prefix if item.key in selected}.values())
        out[label] = {
            "scan_count": len(prefix),
            "unobserved_emissions": len(arm) - len(prefix),
            "distinct_seen": len(groups),
            "groups": [
                {
                    "key": asdict(key),
                    "origins": [
                        {"origin": asdict(origin), "raw_emissions": [x.oid for x in entries]}
                        for origin, entries in raw.items()
                    ],
                }
                for key, raw in groups.items()
            ],
            "raw": _view(case, prefix[:case.profile.raw], trusted_receipts, known, frame),
            "distinct": _view(case, unique_items, trusted_receipts, known, frame),
        }
        out[label]["distinct"]["distinct_slots"] = len(selected)
    return out


def fixture_case(row, profile):
    """Decode only the transparent, hand-written fixture format."""
    case = Input(
        row["case"], row["input"], Reading(*row["target"]), profile,
        tuple(Occurrence(i, Reading(*k), Origin(*o)) for i, k, o in row["occurrences"]),
        tuple(row["declared"]),
        tuple(Fact(i, Reading(*k), Origin(*o)) for i, k, o in row["trusted_facts"]),
    )
    frame = case.frame()
    receipts = {
        oid: Receipt(frame, AUTHORITY, oid, Reading(*k), Origin(*org), leaf, status)
        for oid, k, org, leaf, status in row["trusted_receipts"]
    }
    if len(receipts) != len(row["trusted_receipts"]):
        raise ValueError("duplicate receipt fixture slot")
    return case, tuple(row["A"]), tuple(row["B"]), receipts


def run_fixture(fixture):
    profile = Profile(**fixture["profile"])
    arrays = [compare(*fixture_case(row, profile)) for row in fixture["rows"]]
    if len({x["case"] for x in arrays}) != len(arrays):
        raise ValueError("duplicate request slot")
    totals = {}
    for arm in ("A", "B"):
        totals[arm] = {}
        for view in ("raw", "distinct"):
            totals[arm][view] = {
                name: sum(row[arm][view][name] for row in arrays)
                for name in ("candidate_hit", "verified_answer_hit")
            }
    return {"scope": "synthetic-only", "all_requests": len(arrays), "totals": totals, "rows": arrays}


def load_fixture(text):
    def exact_keys(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise ValueError("duplicate fixture field")
            out[key] = value
        return out
    return json.loads(text, object_pairs_hook=exact_keys)


def main():
    if sys.argv[1:] in (["--help"], ["-h"]):
        print(
            "Usage: r02_candidate_ledger_dev [--stdin | --help]\n\n"
            "Read the fixed fixture, or use --stdin with a trusted synthetic fixture only.\n"
            "Its JSON supplies candidates, synthetic trusted leaves, and labeled receipts\n"
            "together. This is not authentication or an adversarial-input trust boundary.\n"
            "Raw and shadow views do not establish equal physical cost. Receipt checks and hits\n"
            "are separate. Missing verification remains UNKNOWN, never NONDERIVED.\n"
            "No production, ranking, or performance claim."
        )
        return
    if sys.argv[1:] == ["--stdin"]:
        source = sys.stdin.read()
    elif not sys.argv[1:]:
        source = Path(__file__).with_name("r02_candidate_ledger_dev_fixture.json").read_text(encoding="utf-8")
    else:
        raise SystemExit("usage: r02_candidate_ledger_dev [--stdin | --help]")
    print(json.dumps(run_fixture(load_fixture(source)), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
