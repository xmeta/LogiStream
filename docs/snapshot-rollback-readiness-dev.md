# Opt-in rollback target readability diagnostic (#99)

Run on a private disposable local filesystem with Python 3.12 or 3.13:
```sh
python -B -m reproduction.run_snapshot_rollback_readiness_dev --run --scratch /path/to/local/scratch
```

This exact two-version synthetic fixture keeps committed manifests and raw
history unchanged. The old body is either intact, deleted, or changed by a
trailing newline (same JSON, wrong bytes/hash). The explicit old pin is
probed read-only while the good new pointer remains selected. This is not a
concurrent or atomic readiness preflight. The existing pointer-only rollback
then appends one epoch-3 event; its COMMITTED receipt does not assert that
the old body can be read. An unavailable now-current target returns UNKNOWN.
An explicit newer pin is separately read and remains VERIFIED.

The existing rebuild restores the original byte-exact body and the old
watermark without another pointer event. The fixture checks logical raw
events, manifests, staged and policy rows, pointer history, and derived-body
bytes. It does not make a physical SQLite/WAL byte, crash durability,
synchronization, TOCTOU, production readiness, performance, or #99 acceptance
claim. The public runtime, Rust path and ordinary test runner stay unchanged.
