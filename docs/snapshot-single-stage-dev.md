# Opt-in snapshot stage body substitution reproduction (#99)

This is a Linux development reproduction, not a runtime plugin. It is separate
from the [compare-only supervisor matrix](ancestor-closure-supervised-matrix-dev.md)
and the [rollback readability probe](snapshot-rollback-readiness-dev.md).
Use a clean checkout with the six Git blobs pinned in the script, Python 3.12 or
3.13, a trusted locally installed Rust 1.85.1, and a disposable executable scratch
directory. Do not install or fetch anything to run this reproduction.

From the checkout root, build the existing frame example without network access
or a checkout-local build directory:

```sh
scratch="$(mktemp -d /path/to/local/scratch/snapshot-seam.XXXXXXXX)"
cargo +1.85.1 build --offline --locked \
  --manifest-path rust/semantic-kernel/Cargo.toml \
  --target-dir "$scratch/target" --example ancestor_closure_frame_dev
binary="$scratch/target/debug/examples/ancestor_closure_frame_dev"
digest="$(sha256sum "$binary" | cut -d ' ' -f 1)"
python3.12 -B -m reproduction.run_snapshot_single_stage_dev \
  --run --binary "$binary" --binary-sha256 "$digest" --scratch "$scratch"
python3.13 -B -m reproduction.run_snapshot_single_stage_dev \
  --run --binary "$binary" --binary-sha256 "$digest" --scratch "$scratch"
```

If Cargo is unavailable, use the already-installed compiler to build the same
source pair from an ephemeral directory: make a thin crate exporting the pinned
`ancestor_closure_v1.rs` as its only module, compile it as an rlib named
`logistream_semantic_kernel`, and link the existing pinned frame example with
`--extern logistream_semantic_kernel=/absolute/path/to/liblogistream_semantic_kernel.rlib`.
The script never builds or downloads it. The absolute executable path and digest
record caller-provided provenance; neither authenticates arbitrary executables,
proves how the binary was built, nor prevents races against a modified local path.
Only pass a trusted binary in a trusted local checkout.

The script checks source bytes and the known stage seam before creating any
fixture. It creates a scratch-only subclass with an AST-derived stage method.
The normal stage, its global closure, the original independent replay, publish,
read, rollback, rebuild, and SQLite schema are not changed. An independent
logical-cap check consumes trusted current raw-ID/edge projection and the cap
before the child starts. Child output is never a budget authorization. An
eligible, valid body may replace one candidate generation, but must pass the
existing replay. Unsupported caps, no acceptable frame, or a replay mismatch
return to the legacy generation path once. A replay mismatch therefore sees an
attempted candidate replay and the ordinary fallback replay.

There are 20 focused named cases and one lineage with 24 trace rows. Track real
direct-child launches and returns, legacy generation, existing replay, logical
body reads/writes, published snapshot IDs, immutable bodies and logical SQLite
state. The lineage changes first support from [1,5] to [3,5] to [5,8] after a
withdrawal and a new admission of the same fact with a new original raw ID.
Budget 13 abstains before child start with no staging row; budget 14 runs the real
frame. Rebuild restores the pinned bytes, not past visibility: withdrawn support
in an older pin remains UNKNOWN under current raw history. Synthetic malformed,
short, false-UNKNOWN, semantically wrong and stalled children are labelled as
controls, not as Rust output.

The existing supervisor bounds the direct child's capture and waits for exit.
This is not a physical SQLite/WAL or OS I/O test, not a benchmark, and does not
establish concurrency, atomicity with another process, crash durability,
descendant containment, full migration or acceptance of #99. Nothing runs in
normal CI or the default application path.
