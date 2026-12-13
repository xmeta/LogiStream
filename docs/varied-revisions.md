# #69: varied queries over fact revisions (Rust control)

Base `bdbca96e11a0d38a445d106877c6cac2fd03f1bb`, original
`rust/semantic-kernel` tree `02b91f8b2172601ac43e5e7f290c35dfaec107ef`.
Unlike #138's Python same-query study or #17's chain/closure comparisons,
both routes here use the existing PreparedIndex with Demand. No new
algorithm, incremental closure, proof cache, neural comparison or default
change. This is a small public synthetic probe, not a sealed test.

## Replay

Linux x86-64, Rust 1.85.1 active on PATH, Python 3.12; standard libraries.
Use a clean checkout and default Cargo target directory:

```sh
(cd rust/semantic-kernel && cargo test --locked --offline && cargo build --locked --offline --release --example varied_revisions)
python3 -m reproduction.varied_revisions rust/semantic-kernel/target/release/examples/varied_revisions > local.json
```

The manifest opts the example into ordinary cargo test; only the assertions
run there, not the Linux measurement driver. The driver trusts the supplied
binary; the example SHA identifies the local source, not a binary attestation.

## Fixed workload and checks

Seeds 461, 523, 677, 821 each wire 8 base facts to 8 layers of 8 atoms
through seeded binary joins, alternate supports and lateral two-node cycles.
Stage 0 starts with all facts. Delete one fact at each of four stages,
then restore those four in order. Rules never change in timed runs.
Query one or eight distinct targets per stage (the one is also the first
of eight). Widths overlap; these are 324 paired requests, not 324
independent tasks. Stages and slots are zero-based, seed-major.

Rebuild constructs and drops the index on every request. Reuse builds on
the initial request per seed, then rebinds once per revision including the
kernel's ordered equality check. Remaining requests use the bound index
directly. Both derive from scratch, use the same caller-selected snapshot
and checker, and fail on UNKNOWN, invalid proofs or disagreement with
independent integer-graph full saturation. NONDERIVED is evaluator-only,
not a negative certificate. Logical fuel is 100,000 separately for each
build/rebind, inference and verification, 512-node limit; not a matched
total fuel experiment. This is not an external ground-truth audit of the
generator. The paired test also compares every positive proof step and
negative status directly. A separate test rejects wrong query, stale
proof after adding a fact, and same-version rule reversal (proof and
rebind); reorder is not a timed arm.

## Results and limits

Both widths passed with zero incorrect or unknown decisions: 26 checked
positives plus 10 nonderived at width 1, 209 plus 79 at width 8 per route.
Three fresh processes per cell, alternating route order, one shared host.
The table uses medians of **per-process** nearest-rank request percentiles,
not pooled percentiles. RSS is the range of Linux VmHWM observations.
Build / rebind / direct hit counts are per process.

| Width | Route | Counts | p50 / p95 µs | Peak KiB |
|---|---|---|---|---|
| 1 | rebuild | 36 / 0 / 0 | 90.4 / 246.1 | 1268–1396 |
| 1 | reuse | 4 / 32 / 0 | 52.5 / 299.5 | 1256–1324 |
| 8 | rebuild | 288 / 0 / 0 | 54.1 / 106.1 | 1308–1436 |
| 8 | reuse | 4 / 32 / 252 | 19.6 / 64.1 | 1288–1352 |

[Final run](../results/varied-revisions.json) retains ordered request
`ns` and `prepare_samples_ns`; `total_ns` and `prepare_ns` are their sums.
[Initial run](../results/varied-revisions-pilot.json) retained only process
summaries, before opting tests into the manifest, same Rust example SHA.
Width 1 p95 initially favored reuse (237.9 vs 105.1 µs, rebuild vs reuse),
then reversed: at 36 samples p95 is the second largest observation.
Width 8 favored reuse in both runs (initial p95 109.4 vs 71.0 µs).
RSS ranges overlap. Neither a tail guarantee nor a memory win follows.

Per-request elapsed time includes first-slot snapshot creation or revision
and cloning, preparation, derivation, checking positives, dropping outputs,
index disposal when applicable and final snapshot release. Preparation
includes index replacement and clock overhead, even for direct hits.
Input construction, atom conversion, oracle and audit, sample storage,
startup and output are excluded. Process VmHWM before output includes
runtime, fixture, oracle, allocator and samples; not an allocation delta.
Scheduling, process warm-up and allocator noise remain. The driver limits
each process to 15 seconds, with no per-request deadline or RSS cap.
