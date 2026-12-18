# Synthetic Stage D run receipt (development only)

The trust side fixes one run ID and its job keys. The verifier compares the
same run ID across the opening marker, one terminal event per key, and the
closing receipt, then recomputes the receipt digest from the supplied output.
Explicit sequence resolves a tie in the synthetic ticks: the closing receipt
must come after every terminal event. No tie can be resolved by clock alone.

The existing Stage D runner and saved results are unchanged. This checks an
internally consistent synthetic trace; it does not authenticate any fields,
validate output semantics or real timestamps, repair old provenance, or
recover a historical execution. It is not a scientific verdict or a benchmark.
