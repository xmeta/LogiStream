# Opt-in offline supervisor matrix

This Linux POSIX development tool runs only when invoked with --run. It has no
normal test or runtime entry and never writes to a real repository or store.
Build the existing #427 example from the pinned checkout with local Rust 1.85.1:
```sh
cargo +1.85.1 build --offline --manifest-path rust/semantic-kernel/Cargo.toml --example ancestor_closure_frame_dev
python3.13 -B -m reproduction.run_ancestor_closure_supervised_matrix_dev --run \
  --binary rust/semantic-kernel/target/debug/examples/ancestor_closure_frame_dev \
  --scratch /path/to/disposable-executable-local-directory --include-hung
```
Use an existing installed toolchain; do not permit an installer or network
fetch. Adjust the binary path if a local target-dir override is in effect.
Only use a trusted binary. The fixed reproduction also supports rustc with
a minimal module-export rlib, without building or modifying the existing crate.

The real Popen call is recorded, not replaced. OFF/cap13 have no launch;
cap14 compares Rust's actual body. Separate direct-child stubs return a wrong
canonical body, a short frame, or a complete frame with EOF and exit 7. The
optional hung case marks the actual direct PID after closing stdout; the
supervisor must kill and reap it. A separate last-resort cleanup cannot turn
a failed assertion into a pass. Nothing here measures execution time.

The temporary synthetic SnapshotStore is a separate observation, not an
input to the supervisor. Canonical results, logical database contents, current
pointer and hashes of files below its directory are checked after each case.
This does not claim a fallback call, production routing, descendant cleanup,
OS sandboxing, persistence guarantees, or acceptance of #99.
