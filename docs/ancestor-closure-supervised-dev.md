# Offline ancestor-closure comparison (development only)

Opt-in comparison on the one fixed two-edge projection. The default is off. The
logical budget is checked before starting a child. A candidate is compared only
after the parent receives bounded bytes, sees stdout EOF and observes exit 0.
The test checks exact framed bytes against the existing Python computation.
Nothing is adopted, staged, published or written to SQLite. POSIX direct child
only: the deadline starts after spawn, reaping has a separate bounded cleanup
wait, and neither descendants nor isolation nor execution performance are covered.

The ordinary Python tests use an injected transport result and require no Rust
toolchain. For a local real-child check, on POSIX with an existing Rust toolchain,
from rust/semantic-kernel run cargo build --offline --example ancestor_closure_frame_dev.
Then from the repository root use:
python -c 'from reproduction.ancestor_closure_supervised_dev import compare; print(compare(14, enabled=True, executable="rust/semantic-kernel/target/debug/examples/ancestor_closure_frame_dev"))'
An existing Cargo target-directory override may require a different binary path.
Use only a trusted locally built executable. The developer comparison is not an
adoption switch, benchmark, or acceptance of #99.
