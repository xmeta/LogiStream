"""Fixed synthetic R01 threshold control; not a release or authentication gate."""
from collections import Counter
from dataclasses import dataclass, replace
from hashlib import sha256
from itertools import islice

from logistream.core import faithfulness as fa


@dataclass(frozen=True)
class Slot:
    trial: str
    stratum: str
    frontend: str
    source_sha: str
    raw: bytes
    query: tuple
    base_identity: str
    version: int
    gold: frozenset
    expected: str


@dataclass(frozen=True)
class Receipt:
    trial: str
    stratum: str
    frontend: str
    source_sha: str
    query: tuple
    base_identity: str
    version: int
    verdict: fa.Verdict
    label: str


def observe(slot, base, persons, raw, query, *, abstain=False):
    """Instrument the actual local call, not a claim by an outside sender."""
    sem = fa.translate(slot.frontend, raw, persons, query)
    if abstain:
        sem = replace(sem, status=fa.UNSUPPORTED, readings=())
    verdict = fa.decide(base, sem, tuple(fa.formalize(base, r) for r in sem.readings))
    return Receipt(slot.trial, slot.stratum, sem.provenance.language,
                   sha256(raw).hexdigest(), query, base.identity, base.version,
                   verdict, fa.outcome(verdict, slot.gold))


def score(plan, receipts, base, persons, abstentions):
    """Replay from trusted frozen bytes and an explicit, fixed arm policy."""
    index = {s.trial: s for s in plan}
    if not index or len(index) != len(plan):
        raise ValueError("empty or duplicate plan")
    if type(abstentions) is not frozenset or not abstentions <= set(index):
        raise ValueError("arm policy outside plan")
    # Snapshot a stream only through the first excess row; never score a prefix.
    streamed = type(receipts) not in (tuple, list)
    if streamed:
        receipts = tuple(islice(receipts, len(index) + 1))
    elif type(receipts) is list:
        # An already materialized finite list keeps its full diagnostics.
        receipts = tuple(receipts)
    if any(type(r) is not Receipt for r in receipts):
        raise ValueError("unexpected receipt type")
    if streamed and len(receipts) > len(index):
        return {"state": "INCOMPLETE", "planned": len(plan), "reason": "receipt limit exceeded"}
    seen = Counter(r.trial for r in receipts)
    if set(seen) != set(index) or any(n != 1 for n in seen.values()):
        return {"state": "INCOMPLETE", "planned": len(plan),
                "missing": sorted(set(index) - set(seen)),
                "unexpected": sorted(set(seen) - set(index)),
                "duplicates": sorted(k for k, n in seen.items() if n > 1)}

    observed = {}
    mismatch = []
    for r in receipts:
        slot = index[r.trial]
        meta = (r.stratum, r.frontend, r.source_sha, r.query, r.base_identity, r.version)
        expected = (slot.stratum, slot.frontend, slot.source_sha, slot.query,
                    slot.base_identity, slot.version)
        v = r.verdict
        if (type(v) is not fa.Verdict or v.provenance is None or
                v.provenance.source_sha256 != r.source_sha or
                v.provenance.language != r.frontend or v.provenance.frontend != fa.FRONTEND or
                v.provenance.query_origin != "caller" or type(r.version) is not int or
                any(q != r.query for _, q in v.reading_ir) or
                (v.status in (fa.ACCEPT, fa.NONDERIVED) and v.base_identity != r.base_identity)):
            mismatch.append(r.trial)
            continue
        label = fa.outcome(v, slot.gold)
        if meta != expected or type(r.label) is not str or label != r.label:
            mismatch.append(r.trial)
        else:
            if sha256(slot.raw).hexdigest() != slot.source_sha:
                raise ValueError("trusted plan digest mismatch")
            replay = observe(slot, base, persons, slot.raw, slot.query,
                             abstain=slot.trial in abstentions)
            if r != replay:
                mismatch.append(r.trial)
        observed[r.trial] = label
    if mismatch:
        return {"state": "RECEIPT_MISMATCH", "planned": len(plan),
                "mismatch": sorted(mismatch),
                "observed_wrong_accept": sum(v == "unfaithful_accept" for v in observed.values())}

    core = fa.tally(observed.values())
    groups = {}
    for group in dict.fromkeys(s.stratum for s in plan):
        rows = tuple(s for s in plan if s.stratum == group)
        determinate = sum(observed[s.trial] in ("faithful_accept", "faithful_nonderived")
                          for s in rows if s.gold)
        answerable = sum(bool(s.gold) for s in rows)
        groups[group] = {"determinate_answerable": (determinate, answerable),
                         "all_scope_correct": (sum(observed[s.trial] == s.expected for s in rows), len(rows)),
                         "unsupported_abstain": (sum(observed[s.trial] == "faithful_abstain"
                                                     for s in rows if not s.gold),
                                                 len(rows) - answerable)}
    safe = core["counts"]["unfaithful_accept"] == 0
    utility = all(b > 0 and 3*a >= 2*b for a, b in
                  (g["determinate_answerable"] for g in groups.values()))
    return {"state": "FIXTURE_PASS" if safe and utility else "FIXTURE_FAIL",
            "safe": safe, "utility": utility, "tally": core,
            "correct_all": (sum(observed[s.trial] == s.expected for s in plan), len(plan)),
            "groups": groups}
