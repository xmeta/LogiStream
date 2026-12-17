"""Single-owner synthetic bridge, no cross-store atomicity or authenticated authority."""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
import sqlite3

from logistream.core import amc
from logistream.core.snapshot_txn import OPERATOR, SnapshotStore

ATOM = ("ancestor", "a", "b")
RAW = ("parent", "a", "b")
QUERY = "ancestor(a,b)"
PROFILE = "fixed-serial-closure-bridge/1"
STAGE_LOGICAL_CHARGE = amc.Usage(1, 0, 1)
CHECK_LOGICAL_CHARGE = amc.Usage(1, 0, 0)


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _hash(data):
    return sha256(data).hexdigest()


def _candidate(manifest, facts):
    if len(facts) != 1 or tuple(facts[0][0]) != ATOM or len(facts[0][1]) != 1:
        raise ValueError("outside fixed closure")
    return amc.Candidate(manifest.digest(), (amc.DerivedItem(
        "ancestor(a,b)", amc.Tier.WORKING, tuple("rid:" + str(i) for i in facts[0][1]),
        amc.Guarantee.REGENERABLE, "fixed closure projection only"),))


@dataclass(frozen=True)
class Plan:
    job: amc.Job
    base_pointer: tuple
    tip: str
    native_cap: int
    name: str
    native_manifest: bytes
    body: bytes


@dataclass(frozen=True)
class Current:
    """Caller-owned current expectation in this trusted serial fixture."""
    manifest: amc.JobManifest
    pointer: tuple
    tip: str
    policy_watermark: int
    verifier: str
    native_cap: int


def _source(store, tip):
    if type(store) is not SnapshotStore:
        raise ValueError("expected the fixture store")
    rows, active, observed_tip = store.ledger._load(tip)
    if observed_tip != tip or not active or any(f != RAW for f in active.values()):
        raise ValueError("not the fixture profile")
    base = amc.BaseSnapshot.of(("rid:" + str(i) for i in active), len(rows))
    return rows, active, base


def expect(store, tip, budget, native_cap, *, logical_job="one"):
    """Snapshot the caller's current contract, without adopting any presented Plan."""
    if type(native_cap) is not int or native_cap < 0:
        raise ValueError("expected a closure cap")
    rows, _, base = _source(store, tip)
    policy, verifier = store._policy_seq(), store._verifier()
    if policy != 0 or verifier != "replay-v1":
        raise ValueError("not the fixed empty-policy fixture")
    manifest = amc.JobManifest(logical_job, base.snapshot_id, len(rows),
                              "policy-zero", OPERATOR, "index", "periodic-light", 0, budget)
    return Current(manifest, store.current(), tip, policy, verifier, native_cap)


def prepare(store, current):
    if type(current) is not Current or type(current.manifest) is not amc.JobManifest:
        raise ValueError("missing independent expectation")
    manifest = current.manifest
    actual = expect(store, current.tip, manifest.budget, current.native_cap,
                    logical_job=manifest.job_id)
    if actual != current:
        raise ValueError("current contract does not bind the fixture")
    rows, active, base = _source(store, current.tip)
    body_facts = [[list(ATOM), [min(active)]]]
    pointer, tip, policy, verifier, native_cap = (current.pointer, current.tip,
                 current.policy_watermark, current.verifier, current.native_cap)
    candidate = _candidate(manifest, body_facts)
    job = amc.Job(manifest).start(base).stage(candidate, STAGE_LOGICAL_CHARGE)
    if job.state is amc.State.STAGED:
        job = job.validate(CHECK_LOGICAL_CHARGE)
    body = _encode({"operator": OPERATOR, "facts": body_facts})
    native = {"base": pointer[0], "raw_tip": tip, "watermark": len(rows),
              "policy_watermark": policy, "raw_ids": sorted(active),
              "body": _hash(body), "operator": OPERATOR, "verifier": verifier,
              "checks": {"replay": True}}
    name = _hash(_encode([PROFILE, manifest.digest(), candidate.digest(),
                          list(pointer), native_cap, native]))
    native["job"] = name
    return Plan(job, pointer, tip, native_cap, name, _encode(native), body)


def _matches(store, plan, row):
    if row is None:
        return False
    manifest, snap = row
    if (manifest != plan.native_manifest.decode() or snap != _hash(plan.native_manifest)):
        return False
    actual = store._body(json.loads(manifest)["body"])
    if actual != plan.body:
        return False
    independently_rebuilt = _candidate(plan.job.manifest, json.loads(actual)["facts"])
    return independently_rebuilt.digest() == plan.job.candidate.digest()


def _contract_matches(current, plan):
    return (type(current) is Current and type(plan) is Plan
            and (plan.job.manifest, plan.base_pointer, plan.tip, plan.native_cap)
                == (current.manifest, current.pointer, current.tip, current.native_cap)
            and (json.loads(plan.native_manifest)['policy_watermark'],
                 json.loads(plan.native_manifest)['verifier'])
                == (current.policy_watermark, current.verifier))


def finish(store, current, plan):
    """Match the caller-owned current contract before interpreting any old stage."""
    if not _contract_matches(current, plan):
        return "UNBOUND", None
    if plan.job.state is not amc.State.VALIDATED:
        return "BLOCKED", None
    with closing(sqlite3.connect(store.path.resolve().as_uri() + "?mode=ro", uri=True)) as ro:
        prior = ro.execute("SELECT manifest,id FROM snapshots WHERE id=?",
                           (_hash(plan.native_manifest),)).fetchone()
        if prior is not None:
            return ("HISTORICAL", None) if _matches(store, plan, prior) else ("UNBOUND", None)
        staged = ro.execute("SELECT manifest,snapshot FROM staged WHERE job=?", (plan.name,)).fetchone()
    try:
        rebuilt = prepare(store, current)
    except ValueError:
        return "UNBOUND", None
    if rebuilt != plan:
        return "UNBOUND", None
    if not _matches(store, plan, staged):
        return "UNBOUND", None
    published = store.publish(plan.name, plan.tip)
    if published.status != "COMMITTED" or published.detail or published.snapshot != staged[1]:
        return "UNBOUND", None
    # No SQL writes here. In this deliberately serial scope the source and
    # pointer cannot move between this committed read and visible answer check.
    with closing(sqlite3.connect(store.path.resolve().as_uri() + "?mode=ro", uri=True)) as ro:
        ro.execute("BEGIN")
        pointer = ro.execute("SELECT current,epoch FROM pointer").fetchone()
        epoch = plan.base_pointer[1] + 1
        committed = ro.execute("SELECT manifest,id,epoch FROM snapshots WHERE id=?",
                               (published.snapshot,)).fetchone()
        if (pointer != (published.snapshot, epoch) or committed is None
                or committed[2] != epoch or not _matches(store, plan, committed[:2])):
            return "UNBOUND", None
        observed_body = store._body(json.loads(committed[0])["body"])
        reconstructed = _candidate(plan.job.manifest, json.loads(observed_body)["facts"])
    answer = store.answer(published.snapshot, QUERY, plan.tip, principal="public")
    if ((answer.status, answer.detail, answer.snapshot) !=
            ("VERIFIED", str(json.loads(observed_body)["facts"][0][1][0]), published.snapshot)):
        return "UNBOUND", None
    reviewed = plan.job.commit(plan.job.base.snapshot_id, reconstructed.digest())
    if reviewed.state is not amc.State.COMMITTED:
        return "UNBOUND", None
    return "COMMITTED", reviewed


def execute(store, current, plan):
    if not _contract_matches(current, plan):
        return "UNBOUND", None
    if plan.job.state is not amc.State.VALIDATED:
        return "BLOCKED", None
    try:
        latest = prepare(store, current)
    except ValueError:
        return "UNBOUND", None
    if latest != plan:
        return "UNBOUND", None
    staged = store.stage(plan.name, plan.tip, plan.native_cap)
    if staged.status != "STAGED":
        return staged.status, None
    if staged.snapshot != _hash(plan.native_manifest):
        return "UNBOUND", None
    return finish(store, current, plan)
