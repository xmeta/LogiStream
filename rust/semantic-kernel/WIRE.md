# Ground snapshot and proof wire v1

Original materials: root LICENSE. This is an experimental versioned format.
All integers are unsigned 64-bit big endian, including counts, lengths, rule
and premise indices. Consumers must reject lengths outside native index range.
No padding, trailing bytes, or alternative integer encodings are allowed.

Atom = one predicate byte (0 ancestor, 1 likes, 2 parent, 3 prami), followed by
two tokens. Token = byte length then ASCII bytes matching [a-z][a-z0-9_]*.

Snapshot identity = literal bytes LSGS followed by 0x01, version u64, fact count,
facts in ascending predicate-code/argument lexicographic order, rule count,
then each rule in original order as head atom, body count, ordered body atoms.
Duplicate premises and rule order are significant. Facts are a set.
The tag fixes the four binary predicate schema. This is an exact content
encoding; it is not the Python ground-horn-v1 SHA-256 representation and it
does not include typed templates, domain or source IDs.

Proof = literal bytes LSPF followed by 0x01, snapshot identity length, snapshot
identity bytes, node count, nodes. Node = tag byte 0 (fact) or 1 (rule), atom;
rule nodes additionally contain rule index, reference count, ordered prior
node indices. The final node must be the externally requested query. Empty
proofs are invalid. The externally supplied trusted snapshot is authoritative;
the embedded identity is compared byte-for-byte, not imported as knowledge.

Verification checks entire proof, backward indices, ordered premise equality,
membership of facts and rule identity. Any trailing data, invalid token,
unknown tag, overflow, budget excess or inconsistent snapshot is rejected.
An invalid/exhausted proof is not evidence of falsity. No authentication,
signature, confidentiality or total allocation/RSS guarantee is implied.
Encoding discloses all ground snapshot contents; use only in an authorized
trust domain. Wire limits bound serialized bytes and node/reference counts;
verifier fuel counts steps and references. Canonicalization and snapshot
cloning have separate costs. Do not use this prototype as a production
untrusted-network service without further resource/security review.
