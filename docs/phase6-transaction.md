# Phase 6: #56 transactional reasoning workspace

Status: implemented with tests (2026-12-14 JST); no performance claim and
no hypothesis status. Design: [phase6-recurrent-research.md](phase6-recurrent-research.md)
§4 "Transaction contract". Code: `logistream/core/reasoning_transaction.py`;
tests: `tests/test_reasoning_transaction.py`. Companion to the adaptive-depth
half of #56 ([Stage C](phase6-stage-c.md), [Stage D](phase6-stage-d.md)).
Profile: the finite parent/ancestor ledger (`logistream/core/ledger.py`).

## Contract

* **Begin** (`Coordinator.begin(text, request_id, budget)`): the query is
  parsed and the request ID validated before anything is captured; then the
  transaction captures the immutable `Snapshot` (frozen dataclass, frozenset
  facts), the trusted tip and the coordinator epoch.
* **Workspace**: the candidate answer, score markers and loop count live in a
  private dict. `workspace()` returns a detached copy; published objects are
  frozen dataclasses of tuples.
* **Budget**: `Budget(loop_steps, rule_visits, proof_checks, depth,
  workspace_bytes)` is one meter for the whole transaction. `run` passes the
  remaining rule visits, proof checks and the depth cap into the checked
  solver, then charges what it used; a run that stops at a limit raises
  `BudgetExhausted` rather than returning a silent UNKNOWN. The solver does
  not report which limit stopped it, so the exception names every counter
  that may have bound (for example `proof_checks|depth`). An exhausted
  transaction keeps no earlier answer and can only end as UNKNOWN. Depth is
  a maximum; the other counters accumulate, including `workspace_bytes`
  across restarts (a conservative charge). A restart and the publication
  recheck are charged to the same meter.
* **Publish** (`Transaction.publish(policy)`): under the coordinator's
  non-blocking lock, re-read the current trusted state (`Ledger.read` checks
  the full hash chain against the pin) and require the same tip, the same
  epoch and the same snapshot identity. If fresh, recheck the proof with the
  independent checker (`Answer.recheck`) against the current snapshot, tip
  and the original request text, and return `PUBLISHED` with the (tip,
  epoch) it is valid for. Every outcome that checked a version carries that
  (tip, epoch). If stale, `discard` returns `STALE`; `restart`
  recaptures and reruns within the remaining budget (exhaustion gives
  `UNKNOWN`). `NONDERIVED` needs a saturated, untruncated run of the checked
  solver on the current snapshot; unlike VERIFIED it is not re-verified by an
  independent checker at publication.
* **Publication is not admission.** `publish` never writes. Facts change
  only through `Coordinator.admit(records)` (one `Ledger.append` SQLite
  transaction), which then advances the pin and the epoch. There is no
  automatic pin update.
* **ABA**: a hash-chain tip names its full history, but an external restore
  can bring back an old pin. `Coordinator.restored(tip)` records such a
  restore and always advances the epoch, so a transaction that began before
  it is stale even if the tip value is equal.
* **Serialized use**: overlapping `publish`/`admit` calls on one coordinator
  raise `ConcurrentUse`; callers must serialize. `begin`, `run` and
  `current` take no lock. The guard detects reentrancy within one thread; a
  call from another thread fails earlier in SQLite (`check_same_thread`). No
  concurrent publication is offered.

## Not claimed

* No speed or memory benefit; this is a correctness contract.
* Atomicity only within one SQLite store. Nothing is claimed about the
  ledger and any external pin store together.
* The epoch is process-local: a restore done outside the coordinator is
  caught only if the caller reports it with `restored`.
* The neural route is represented only by its charges (`loops`) and an
  untrusted rule order; scores never accept.

## Tests (`tests/test_reasoning_transaction.py`)

Positive: VERIFIED publication with no ledger change; NONDERIVED by
saturation; admission as the separate path that advances the epoch.
Stale and revision: revision after begin (STALE, state unchanged); a
checked old-version answer rechecks for its own version but not the
current one; retraction then `restart` gives NONDERIVED on the current
snapshot; restart charges the same budget; restart that exhausts the
budget gives UNKNOWN; ABA: admit, then an external database restore to the
old rows and pin, is STALE by epoch; deterministic interleaving of two
transactions and one admission; every outcome reports its (tip, epoch). Failures: exhaustion of each of the five
counters (ledger rows, tip and epoch compared before and after); depth as
a maximum; invalid query, request ID, budget and pin capture nothing;
cancellation; double publish refused; an exception injected at the two
publish hook points leaves the ledger unchanged, releases the lock and
leaves the transaction open; an exhausted rerun drops the earlier answer;
the depth limit is named; a partially
invalid admission batch rolls back; overlapping publish/admit refused; a
forged proof is not published; mutation of the workspace view, snapshot
or published answer has no effect.
