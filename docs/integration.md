# Bounded integration study

Run `python -m reproduction.integration_pilot reproduced/new-system`
from a clean tree with pilot dependencies (psutil 7.2.2). Full runs on Windows
at e41a66a and a9cbedf are in results/pilot-v1/integration-first.json and
integration.json. See docs/pilot-v1.md for decision rules.

The Python reference uses one finite Person sort, names a–h, parent facts
and ancestor queries, 576 ground rules. Rust LF admission is separately
tested. The integration route consumes structured records directly. No
cross-language proof substitution. User text is never interpreted as an
admission decision. A trusted local caller supplies Record controls with
original indexes. Multiple observations of a fact may coexist. Refuting
reports are retained without automatically withdrawing another source.
Expiration is explicit. Re-admission requires another control. SQLite
transactions retain the entire history until the caller deletes the study
database. A separately pinned latest digest detects replacement/truncation
on read. This is neither authentication nor an atomic update of the external
pin. On missing pins, invalid history, I/O or validation failure, discard
the result. Never infer a negative from an exception.

`Ledger.read(latest_tip, version=n)` validates the log against `latest_tip`
and replays the first `n` events. `n` counts events; it is not a SQLite
commit number or a GKR knowledge time (`known_at`). For example, appending
the same four events as batches of `2 + 2` or `2 + 1 + 1` leaves the same
event history and tip. Both allow `version=3` after the final append, but
only `2 + 1 + 1` commits the three-event state on its own. A prefix read
does not show that the state was once committed and available to a reader.
If [#87](https://github.com/xmeta/LogiStream/issues/87) uses commit time as
knowledge time, it needs a trusted mapping from the committed boundary
(event count and prefix digest) to that time. The ledger does not supply it.

|Bound|Action|
|---|---|
|64 UTF-8 bytes per atom, 128 per source, 128 events including controls|Reject batch and roll back|
|8 people, at most 64 distinct facts and 64 derived atoms|Outside domain rejected|
|5,000 unsuccessful or successful rule visits for unseen heads, depth 8, 72 intermediate checks, 128 proof nodes|UNKNOWN on incomplete search|
|One external recheck per positive answer|Accept only with matching tip, snapshot, query and proof|

No hard process bounds. Recomputed records and proofs separate inferred
candidates from verified results. No persistent proof cache. The proof
contains checked ordered dependencies, including unrelated prior nodes.
The checker validates a full prefix before adding a derived node.
NONDERIVED requires saturation. Scores affect order only. The graph oracle
uses independent reachability on the same admitted snapshot. Timing includes
record validation, reconstruction, search and final verification. Excludes
fixed rule setup, training, scenario generation, reference oracle and file
cleanup. Bytes count serialized input and query, disk counts the SQLite file.
CPU resolution is coarse, process peak is shared across routes. This cannot
establish equal peak cost.

Twenty paired chains, 1/3/5/7 edges, zero to four ignored hypotheses, seven
withdrawals, 13 positive queries. All eight routes matched all answers,
with zero observed false acceptance or UNKNOWN. Median / p95 milliseconds:

|direct|random|target first|role|shared|gated|attention|SQLite reopen|
|---|---|---|---|---|---|---|---|
|4.19 / 6.13|4.48 / 6.65|4.31 / 6.12|7.09 / 9.70|6.67 / 10.24|7.44 / 12.05|5.29 / 7.27|82.06 / 98.70|

Keep direct checked inference. Persistence buys historical inspection at
8,192 file bytes here. Do not infer a general latency ranking. A separate
Y ablation tests cyclic keys with one withdrawal per 32 writes and eight
readouts. Scalar recurrence vs batch exceeded the frozen 1e-6 absolute
tolerance on 45/60 traces, maximum 1.461e-6 rounded up. Even the no-reuse
control failed. Matching projection shapes and matrix operations and
checking projected prefix equality gave zero observed error in 60/60
retests, with reuse through position 19. This changes multiple numerical
operations together. No single rounding source established. Periods 1, 4,
33 retain 33, 9, 1 state tensors including zero. Reprojection and checkpoint
construction included. No certified finite-precision bound, automatic
semantic compression, or speedup claimed. Recompute from source by default.
