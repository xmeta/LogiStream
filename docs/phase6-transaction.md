# Phase 6: Transactional reasoning reference (#56, non-learned part)

Status: IMPLEMENTED reference code and tests only. No experiment, threshold,
model or status decision for #56. Design:
[phase6-recurrent-research.md](phase6-recurrent-research.md) §4 and §9 row
#56 (cited below as "spec L*n*"). Code: `logistream/core/transaction.py`.
Tests: `tests/test_transaction.py`. NumPy and the standard library only.

## 1. Contract as implemented

`Transaction(snapshot, tip, request_id, query, budget, memory=None)` begins
a request. It keeps a private copy of the snapshot. The copy is rebuilt,
revalidated and its identity recomputed. It also keeps the 64-hex trusted
tip, a request ID (1 to 128 UTF-8 bytes) and the query (an atom tuple or
text). The query is any valid ground Horn atom. The ledger's own
person-domain schema check is not applied.

Speculative state lives in a private workspace. Hidden states come from
`step`, candidate scores (stable legal ID = rule index) also from `step`,
temporary values from `cache_put`, and optional trusted `memory` arrays from
begin. The search's tables and the candidate proof live there too. Every
stored array is a private float64 copy marked read-only. Every accessor
returns a fresh copy. Nothing is persisted. The workspace is cleared when
the transaction is published, cancelled or aborted.

Budget: `Budget(loop_steps, rule_visits, proof_checks, depth,
workspace_bytes)`. Each counter must be an exact `int` in [0, 2^63-1].
`bool`, float, NaN and NumPy integers are rejected.

| counter | kind | charged for |
|---|---|---|
| loop_steps | cumulative | each recurrent pass reported to `step` |
| rule_visits | cumulative | each rule indexed, each agenda candidate fired, each dependent rule notified, each same-head rule retired |
| proof_checks | cumulative | each call of `semantic_core.verify` at publication |
| depth | limit | derivation depth of a new atom (facts are 0) |
| workspace_bytes | limit on bytes held at once | 8 bytes per scalar, `nbytes` for arrays, UTF-8 length for strings |

Restarts and fallbacks draw on the same counters. Fixed overhead is not
charged: input validation, snapshot copying and identity recomputation.
Wall time and RSS are not enforced (spec L177-178).

`search(fair_every=0, base_score=0.0, poll=None)` runs a budgeted forward
search on the captured snapshot. The order is the latest valid `step`
scores, fixed for the whole search. IDs without a score get `base_score`.
Ties go to the lower ID (spec L86-89, L105). If no valid scores exist, the
search falls back to fair FIFO order and `Outcome.fallback` is set. With
`fair_every=k`, every k-th firing also uses fair order. Every legal
candidate stays in the agenda.

The search returns a speculative `SearchReport`. Its status is CANDIDATE,
NONDERIVED or UNKNOWN. NONDERIVED means the agenda is empty and every
depth-truncated rule has a head derived another way. The derived set is then
closed under all rules, so it is the least model. Any exhausted counter
gives UNKNOWN with that counter as the reason. `propose(proof)` stores an
externally proposed, unchecked proof as the candidate instead.

`publish(snapshot, tip, restart=False)` takes the caller's *current* pair.
It builds a fresh copy and compares the key (version, recomputed identity,
tip) as one value, plus exact equality of facts and rules.

* Stale, no restart: UNKNOWN, reason `stale`, the transaction closes.
* Stale with restart: the whole workspace is discarded, the current pair is
  captured, and a fair-order search runs on the remaining budget. The result
  is then checked against the same pair.
* Coherent CANDIDATE: one proof check is charged, then `verify` runs against
  the current snapshot. Only a pass gives VERIFIED. A failure gives UNKNOWN,
  reason `check failed`. A missing check gives UNKNOWN, reason
  `proof_checks`.
* Coherent NONDERIVED or UNKNOWN: returned as is.

The `Outcome` carries request ID, tip, identity, version, query, proof,
usage, restart count and fallback flag. `Outcome.recheck(snapshot, tip,
query, request_id)` re-verifies against a pair the caller supplies.

Publishing returns a value. It never writes facts, records or pins. The
module imports no ledger code and has no admission path. Authoritative state
(ledger rows, tip, caller snapshot) is never written here. So exception,
cancellation, invalid input, stale version and exhausted budget all leave
it unchanged.

Failure handling:

* Invalid arguments raise ValueError before any change, and the transaction
  stays open.
* Any other exception inside an operation aborts the transaction (workspace
  discarded) and re-raises.
* `cancel()` discards the workspace. During a search it is cooperative: it
  is checked, together with a truthy `poll()`, before every firing.

Serialized use only. There is no lock or compare-and-swap. A reentrant call
from a callback raises RuntimeError and aborts the transaction. The one
exception is `cancel`, which only requests cancellation.

Stopping signals:

* `delta(h, h_prev, epsilon)`: L2 over all entries. None on the first step.
* `change(l_r, l_prev)`: total variation of softmaxes restricted to the
  common IDs. Returns `(value, common, same_set)`, with value None when the
  common set C is empty.
* `margin(l_r)`: top-1 minus top-2 score, +inf for one candidate, None when
  empty.
* `converged(...)` with a `StopRule(delta_max, change_max, margin_min)`.

`step` returns LOOP or SEARCH and never an acceptance. `rule=None` never
converges, which gives the fixed full-R control. The step returns SEARCH
when loop steps run out.

`step` replaces the workspace atomically:

* Malformed input raises ValueError and is not charged.
* A nonfinite hidden state or score is untrusted model output. It is
  charged one loop step, stores nothing and returns SEARCH with reason
  `nonfinite`.
* A workspace overflow stores nothing and returns SEARCH.

## 2. Tests

The tests cover the following:

* Full ledger rows, tip and replayed snapshot are compared before and after
  every speculative failure.
* Stale proofs: a captured version revised by retraction, and an old-version
  proof proposed against the new version. Restart answers the new version
  and is limited by the remaining budget.
* Mutation through aliases: caller arrays, returned copies, cache values,
  tampering with the caller's Snapshot object, and a forged cached identity.
* Version ABA, four forms:
  * equal version and identity under a different history (tip);
  * equal counter with different facts;
  * A to B to A through retract and readmit, plus mixed pairs;
  * an exactly equal pair, which is accepted as current.
* A deterministic interleaving harness: all 140 schedules of two
  transactions and one writer, run with both a real revision and a
  rolled-back batch. A revision during a search is triggered from `poll`.
  Reentrancy is also covered.
* Each counter exhausted, including exact accounting on a hand-built
  snapshot.
* Partial writes: a rejected step, cache entries that do not fit or are
  invalid, a rolled-back ledger batch, and `verify` raising in the middle of
  publication.
* Cancellation and invalid inputs.
* Positive paths, with outcomes matching `ledger.solve` on random graphs and
  `proof_tasks.oracle` on generated Horn tasks. Truncated budgets never
  contradict the oracle.

## 3. Out of scope

* Learned or calibrated stopping. Thresholds are fixed on development data
  (spec L172), and no threshold is chosen here.
* The "unresolved subgoals" signal (spec L170).
* The #56 cost-ratio experiment (spec §9).
* Wall-time and RSS enforcement. Only logical counters are enforced.
* Concurrent publication. There is no lock or compare-and-swap, and SQLite
  and the external pin are not claimed to be atomic.
* Batch or depth scheduling.
* Persistence of the workspace. No proof or neural cache survives a
  transaction.
* Fact admission and pin updates.
* An independent negative checker for NONDERIVED.

## 4. Spec ambiguities resolved

1. **Counter kinds (spec L168).** The spec lists five names but no units.
   `depth` is read as a derivation-depth limit, matching integration.md
   L26 ("depth 8"). `workspace_bytes` is read as a cap on logical bytes held
   at once, not a cumulative count and not RSS (L177-178). The other three
   are cumulative.
2. **rule_visits unit (spec L109 "count all ... work", L177 "actual
   enforced logical fuel").** This module also charges indexing and
   dependency bookkeeping, following `witness.py`'s "fuel counts indexing
   and scanning". Its counts are therefore larger than `ledger.solve` fuel
   or `guided_search` firings and are not interchangeable with them.
3. **"Never treated as converged on change_r alone" (spec L163-165).** This
   is read conservatively: a step whose candidate set changed never
   converges, whatever the other signals show. An empty common set and a
   first step (no previous state) also never converge.
4. **Coherent version check and ABA (spec L184).** Version, recomputed
   identity and tip are compared as one key, plus exact facts and rules.
   Identity is recomputed because `cached_property` can be overwritten. An
   equal tip and identity are treated as the same state, not as ABA: the
   tip is a hash chain over the full history.
5. **Restart (spec L185).** At most one restart per `publish`, because the
   current pair is fixed for the call. A restart discards scores, hidden
   states and memory copies, since they refer to the old snapshot's IDs. It
   then runs the direct fair-order search. The loop is not re-run inside
   `publish`.
6. **"Validate the proof and request" (spec L184-185).** The proof is
   checked against the caller's current snapshot. The request (ID and
   query) is fixed at begin, is carried in the `Outcome`, and is required by
   `recheck`. NONDERIVED has no independent negative checker, as in
   `ledger.solve` and `demand_core` L59. It rests on saturation of this
   module's own search over the coherent snapshot. This module's search is
   new code, so that saturation is cross-tested against
   `proof_tasks.oracle` and `ledger.solve`.
7. **Stale status (spec L41, L186).** The existing semantics have three
   values, so a stale publication is UNKNOWN with reason `stale`. Its
   tip and identity are the captured ones, never the current ones.
8. **"Trusted arrays" (spec L182-183).** These are read as optional arrays
   derived from the snapshot, passed at begin (for example a memory state).
9. **Invalid input versus untrusted output (spec L105, L192-193).** Malformed
   caller input raises and is not charged. A nonfinite model output is
   charged, because the pass already ran, and only switches to search.
10. **File name (spec L561).** The spec suggests `reasoning_transaction.py`.
    The task brief names `transaction.py`, which is used.
11. **Fallback scores (spec L86-89).** Workspace scores stay fixed during a
    search (a frozen candidate universe). IDs that appear later get the base
    score.
