# Ground Horn reference kernel

Phase 1 accepted at 514f9d4 within [the bounded contract](ACCEPTANCE.md).
Phase 2 adds [semantic evaluation](EVALUATION.md) and [LF admission](STREAM.md).
The following notes describe successive historical snapshots.

## Phase 1a/1b

Original project materials are subject to the root LICENSE (all rights reserved).
No external Rust crates. Initial in-process reference, not a production trust
boundary or a general Lojban parser. Four binary predicates and ASCII tokens
match Python semantic_core.py. Nonderived means saturation without the query,
never classical falsity or verified negation. Candidate must pass the verifier.

Scan remains the reference baseline. Indexed all/demand modes use occurrence
lists, remaining-premise counters and optional backwards slicing. Duplicate
premises count individually. Fuel includes index construction, slice visits,
seed scans, wait entries, queue operations and proof references; it does not
bound bytes, string comparisons, allocation costs or time. Node limit bounds
proof node count. Exact in-process snapshot equality binds the proof, not a
portable digest. The differential example is a test-only text bridge, not a
production wire protocol.

Typed IR v1 has explicit exact sorts (Entity, Person, Object), declared binary
predicate signatures, a finite constant domain, range-restricted variables,
source IDs and deterministic lexicographic substitutions. Grounding is atomic
on errors/exhaustion and returns a ground rule list plus source substitutions.
The verifier checks the resulting ground snapshot, not the validity of lowering
or source provenance; that is a separate trust boundary. Typed facts have an
explicit validation helper. No subtyping, negation, functions or quantifier
alternation. No unbounded grounding claim.

Rust graph oracle covers 512 graphs / 4608 queries. CI also runs direct
Rust/Python comparisons across scan/all/demand (13824 expected cases), checking
every positive Rust proof with the Python verifier against the same rules.
No performance or Pareto superiority claim. Later sections cover portable identity, revision transactions and expanded tests. Process-wide bounds remain outside scope.

## Phase 1c candidate: revisions and portable ground proofs

Snapshot revisions accept ordered, nonempty batches of fact additions/deletions.
A missing deletion or exhausted edit count rejects the whole batch; original
snapshot stays immutable. Rust versions are u64, overflow rejects. Successful
batches increment once, even if an add was already present. Rules are unchanged.

Portable proof v1 embeds exact canonical snapshot bytes (not a cryptographic
hash or signature). The verifier compares with a caller-selected trusted ground
snapshot and checks the final query; it never trusts knowledge from wire input.
See WIRE.md. Byte/node/reference caps and verifier fuel are explicit; allocation
capacity, snapshot cloning, input ownership, total CPU and process memory are
not covered. Typed source provenance is not bound by this ground format.

## Phase 1d candidate: checked typed admission

The independent lowering checker does not call the producer. It validates
schema, domain, range restriction, source uniqueness, substitution types and
all ground head/body positions. Completeness follows from unique admitted
(source, substitution) pairs and exact Cartesian-product cardinality, using
checked arithmetic. A complete reordered lowering is allowed and its order
is part of the ground identity. Empty-sort domains yield zero instances;
constant-only templates yield one instance. Exhaustion rejects admission.

TypedKnowledge admits a complete checked lowering and well-typed facts into
an immutable context. TypedProof binds the complete schema, domain, templates,
origins and ground snapshot by structural equality. It checks positive ground
proofs against that admitted context. The existing ground APIs remain explicit
lower-level APIs, not typed verification. Phase 1i adds typed wire encoding and revisions. Limits count declared operations, not all bytes,
comparison costs or process memory. No independent review of this candidate yet.

## Phase 1e candidate: fixed caller workspace

The bounded module provides an allocation-free ground scan and proof checker
using caller-owned slices of optional borrowed nodes and usize references.
No recursive traversal or atom copies. workspace_bytes reports exactly the
slice payload on the current target with checked arithmetic. Fuel counts seeds,
rules, premises and node comparisons; nodes and references cannot exceed the
provided slices. Exhaustion returns UNKNOWN with an explicit reason, and
publishes no partial proof. Scratch may be overwritten and is reusable.

This is a low-memory alternative, not a replacement for indexed evaluation.
It scans prior nodes linearly and repeats premise lookup to avoid allocation.
No measured Pareto dominance yet. The bound excludes snapshot/query, caller
allocation capacity, fixed stack frames and process/runtime overhead. Compact
proofs borrow the exact in-process snapshot instance, not portable identity;
wire v1 remains the separate portable ground format. Typed provenance means
logical validation relative to an admitted context, not authentication or proof
creation history. See Phase 1i for typed wire and revisions.

## Phase 1f pilot: four-mode differential and performance

The text differential now includes bounded (same ordered rules, all 512 graphs
and nine queries). It verifies emitted compact proofs with the Python ground
checker after conversion to the test-only text bridge. Expected 18432 status
comparisons and 12288 positive certificates; not wire interoperability.

Run python3 -m reproduction.rust_kernel_benchmark on Linux with GNU time and
Rust 1.85.1. Release executable, 3 separate processes per mode/case, 20 queries
per process, deterministic randomized order. All modes receive identical facts,
ordered rules, query and ample node/fuel limits; each positive proof is checked.
Three synthetic workloads: chain only, chain with reachable distractors, absent
query with distractors. Workspace allocation is included in setup, reused by
bounded; indexed modes build their indices per query. Output separates setup,
inference, verification and proof destruction timing, and records whole-process
peak RSS (including snapshot/runtime) and CPU time. Internal query timing excludes
final snapshot/workspace destruction; process CPU/RSS includes it. Fixed workspace
payload is reported only for bounded, zero for others means not applicable, not
zero memory. Raw samples and point-estimate frontier are printed to CI logs.
No timing acceptance gate; 3 samples are a pilot, not statistical superiority.
No allocator instrumentation or hard process-memory bound. Broader workload,
repeated independent hosts, uncertainty and actual deployment selection remain open.

## Phase 1g candidate: independent general Horn oracle and allocation probe

General Horn validation uses a fixed xorshift seed 20261212, 1024 finite systems
with eight atoms across four predicates, up to 24 ordered rules of body length
1–4, including cycles and repeated premises. The independent oracle enumerates
all 256 Boolean assignments and intersects satisfying models, rather than
reimplementing forward chaining. Each of eight queries is evaluated by all
four modes under ample and randomized restricted budgets (65536 evaluations).
Every candidate must verify; no false nonderived is accepted; UNKNOWN is allowed
only for restricted budgets. This is finite synthetic validation, not a general
proof of implementation correctness.

The standalone release allocation_probe instruments the Rust global allocator
with a System-forwarding wrapper and a positive allocation/deallocation control.
Eight bounded derive/verify paths are measured after snapshot/workspace setup:
candidate, valid/invalid/exhausted verifier, nonderived, and three exhaustion
reasons. All four allocator call counters must be zero for each measured path.
Unsafe code is restricted to the test executable's allocator forwarding; the
production library retains forbid(unsafe_code). No claim about allocations
bypassing the global allocator, stack, initialization, or whole-process RSS.

## Phase 1h candidate: reusable rule indices

PreparedIndex owns a snapshot and shared rule-only head/occurrence maps.
Build charges each rule and body occurrence. Rebind checks exact ordered
rule equality, including repeated premises, under a separate fuel cap.
Facts/version may change; rule mismatch rejects reuse. Every query starts
from current facts and fresh counters, with no cached conclusions/proofs.
Demand seed lookups use only relevant atoms. Global occurrence notifications
are charged even for unselected rules. Query fuel excludes index preparation
and is not directly comparable to other modes or a byte/CPU cap.

The general Horn oracle now covers six modes (98304 evaluations) and tests
rebind after deletions/additions, old proofs, rule changes and budget failures.
The repeated-query pilot adds prepared_all and prepared_demand (54 processes
per run), including setup-amortized latency at 20 queries. This is index reuse,
not incremental truth maintenance or arbitrary rule-edit acceleration. Setup
includes index allocation; RSS includes retained index memory. No default
selection or robust dominance claim. Existing four-mode Python differential
and allocation probe remain unchanged.

## Phase 1i candidate: typed portable proofs and fact revisions

TypedKnowledge::revise validates all edited atoms against admitted schema/domain,
then applies the existing atomic ground revision. Rules, origins, schema and
finite domain are unchanged. Empty/oversized batches, invalid types, missing
deletion and version overflow reject without modifying the original. Metadata
and snapshot copies are not memory-bounded by the edit count.

encode_typed/decode_typed use a distinct typed envelope v1 (see WIRE.md).
Exact typed metadata plus the unchanged ground proof v1 binds the entire
admitted context. The caller must supply an already admitted trusted context;
wire input does not admit facts, schemas, templates or origins. Entire envelope
byte cap and ground node/ref/fuel caps apply. Metadata comparison and cloning
costs are not counted by ground fuel. No authentication or historical origin
claim. Ground wire v1 stays compatible. Tests cover roundtrip, stale revisions,
same-ground different typed metadata, limits, every truncation and type rejection.

## Phase 1j candidate: wire interoperability

Test-only Python codec and fixed specification-derived golden vectors check
both ground and typed proof v1 against Rust. The fixture contains all four
predicates, all three sorts, mixed variable/constant and constant-only rules,
repeated premises and distinct source IDs with identical ground rules. Tests
cover byte equality, both language directions, alternate valid certificates,
all truncated prefixes, each single-byte xor-1 mutation, budget boundaries,
wrong query, metadata-only differences (source/domain/template/origin order),
ordered ground rule changes, same-version fact changes and version changes.
Python reconstructs the known admitted fixture separately and checks proofs
with its ground verifier. This is not a general Python typed admission API or
production network decoder. Golden vector changes require explicit review.

## Phase 1k candidate: witness-based incremental closure

ClosureCache builds a complete positive ground Horn closure using PreparedIndex.
The cache stores one acyclic witness per entailed atom. Rebind to an immutable
snapshot with exactly equal ordered rules scans old witnesses in topological
order, retaining only surviving facts and rules with surviving dependencies.
Invalidated heads schedule all their alternative rules. Newly seeded/derived
atoms schedule rules containing them; a deduplicated pending set permits
re-evaluation after later premises become true. No unsupported cycle is kept.
Every new witness is sound. At quiescence, a rule with a missing head either
had an invalidated head (scheduled), a newly inserted premise (scheduled), or
was already unsatisfied in the old complete closure. Thus the new closure is
complete. No partial cache is published on budget failure. Queries produce
ordinary snapshot-bound proof prefixes, independently verifiable; absence in
a complete cache gives NONDERIVED. Separate index/query/update fuel, node cap,
not heap/byte bounds. Old DAG/facts scans and cloning remain; no speedup claim.
Two targeted tests plus 256 systems with 4096 single-fact revisions, 34816
full-budget query checks against truth-assignment intersection, and zero-fuel
query rejection. No rule edits, typed cache integration or performance adoption.

## Phase 1l candidate: revision workload performance pilot

Compare Prepared All/Demand with complete closure rebuild and incremental
rebind over identical 128-step chain plus 256 independent distractor rules.
Twelve alternating delete/add updates target a distractor (local) or chain
root (global); 1 or 16 queries per update, mixed positive/absent queries for
16. Every expected outcome and positive proof is checked. Nine randomized
blocks per case with fresh process per mode (144 processes/run), release
build. Separate setup, update (snapshot revision, rebind/rebuild, destruction
of old engine), inference, verifier, proof drop and final engine teardown.
Total is the sum of measured phases, not external elapsed wall time; excludes
CLI, printing, validation outside timers and fixed orchestration. GNU time
peak RSS includes old/new overlap, allocator/runtime, not live heap alone.
Raw records, medians, total/RSS and query/RSS descriptive frontiers and paired
median incremental/other ratios with 2000 bootstrap draws are printed. Ratio
>1 favors other; percentile intervals are exploratory, same-host blocks,
not independent hosts or multiple-comparison-adjusted claims. No default
change. This compares revision-capable modes, not all possible baselines.
Additionally 2048 arbitrary fact-set rebinds at unchanged version across
128 generated systems are compared to the existing independent oracle
(16384 queries). No production changes or new dependencies.

## Phase 1m candidate: acceptance validation

See [ACCEPTANCE.md](ACCEPTANCE.md) for the original gate evidence, bounded resource scope, mode-selection guidance and Phase 2 interface boundary. New typed finite-model oracle and overflow/empty-sort tests extend validation without changing production code or defaults.
