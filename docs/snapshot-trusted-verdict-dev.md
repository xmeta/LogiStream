# Trusted snapshot verdict (synthetic development only)

The trusted host constructs the request with the pinned saved version, query,
current trusted raw tip and an explicit principal. Each call consults the
native SnapshotStore again. It does not treat a supplied proof or old verdict as input.
Only the returned token may cross the host boundary: VERIFIED or UNKNOWN.
The host retains only a single internal diagnostic category, reset each call;
do not expose the adapter object, underlying Store, or diagnostic field.

This uses native recorded support and current withdrawal/ACL checks. It does
not rediscover alternate support for an old snapshot. Missing records, invalid
inputs, and ordinary backend faults collapse to UNKNOWN at this output.
Native UNKNOWN remains a native category; this is not a full fault taxonomy.

Run with normal unittest discovery. The test creates only a dedicated temporary
synthetic SQLite and derived-file store. No authentication, direct-access
non-disclosure, log confidentiality, timing-side-channel protection, #74 bridge,
or full #358 acceptance is claimed. Existing product API and CI are unchanged.

One regression uses the same synthetic ledger through the independent #56 and
#99 interfaces. The #56 proof can contain an unrelated fact that #99 now
hides from the principal, while the permitted #99 verdict remains VERIFIED.
The proof is not passed to the adapter or exported. This demonstrates why
projecting the verdict matters, not a disclosure through an existing product
endpoint. Removing and restoring visibility of the required support exercises fresh checks.
