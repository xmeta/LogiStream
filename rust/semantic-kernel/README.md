# Candidate ground Horn kernel (Phase 1a/1b)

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
No performance or Pareto superiority claim. Portable identity, bounded memory,
transaction API, broader differential tests and project integration remain open.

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
lower-level APIs, not typed verification. Typed wire encoding and typed
revision API remain open. Limits count declared operations, not all bytes,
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
creation history. Typed wire/revisions remain open.
