# Trust-boundary diagnostic for one local age rule (Refs #88)

Trust starts from an already vetted process, before loading the diagnostic.
For one Gregorian `UTC` date query, the host fixes the actual local rule,
observed birth record, expected rule ID and version, leap-day policy, query
dates and a logical budget. It uses the real GKR pin/bind/replay path. It checks
the selected in-process evaluator and its captured callables/code identities
before and after the call, including the rule table entry and the leap helper.
A candidate is returned only with the current local snapshot and the expected
result, premise IDs and trust. Only the last receipt actually issued by this
host is eligible; a reconstructed lookalike is not that object. Valid replay returns an `Inferred` result,
not an admission.

On an ordinary date different leap policies can give 26, yet at 28 February
after a 29 February birth they can give 26 and 25. One separate test observes real calls at both stages without measuring time.
It is required when no profile hook is installed; an existing hook is never
replaced and this observation is then explicitly skipped as unverified. It rejects a replaced dispatch entry,
function or helper despite equal output, and an old receipt carried to a new
rule, changed source or calendar-policy host. Other input shapes, including a
supplied exception, and UNKNOWN or CONDITIONAL do not pass this narrow gate.

Run `python -B -m unittest tests.test_gkr_age_evaluator_binding_dev`.
The caller, its objects, the import environment and the process are trusted
and quiescent. The capture is not executable attestation, a module-content hash
check, tamper-proof identity, continuous monitoring, or a versioned wire/receipt
format. A missing or replaced captured binding causes abstention at the time it is
checked. Once restored, the same unmodified, current receipt can be checked
again: there is no ABA detection. It does not cover arbitrary graph, opcode
or global-state mutation.
No Lean/PGEM certificate, civil-age semantics, physical time, production
authorization, performance or #88-wide acceptance is claimed.
