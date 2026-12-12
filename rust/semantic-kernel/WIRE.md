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

## Typed proof envelope v1

The typed envelope is literal LSTP followed by 0x01, metadata byte length
(u64 big endian), metadata bytes, then a complete unchanged LSPF v1 ground
proof occupying the remaining bytes. No padding or trailing bytes. The metadata
format is fixed by the envelope tag; all integers use the ground v1 convention.

Metadata in order:

- Schema count; each entry in ascending predicate code: predicate byte, two sort
  bytes (0 Entity, 1 Person, 2 Object).
- Domain count; each entry in ascending token order: token, sort byte.
- Template count; each in original order: source ID u64, variable count, one
  sort byte per variable, head pattern, body count, ordered body patterns.
  Pattern = predicate byte followed by two terms. Term = tag 0 and token
  (constant), or tag 1 and variable index u64.
- Origin count; each in ground-rule order: source ID u64, binding count, ordered
  binding tokens.

Ground v1 carries the snapshot version, facts and ordered ground rules; the
metadata covers all other admitted typed context fields. Both sections must
match a caller-selected admitted context. Metadata is compared against its
canonical encoding, not parsed into new knowledge. A proof cannot choose its
own schema/domain. The total envelope size is capped, and ground node/reference/
fuel limits apply to the inner proof. Metadata serialization/comparison and
allocator capacity are not bounded by verifier fuel. Ground proof bytes remain
unchanged; a typed envelope cannot be accepted by the ground decoder. The
format is experimental, not an authenticated source history or a network
security boundary. It discloses the complete typed/ground context.

## Compatibility fixture

The immutable test vector pair in reproduction/fixtures/wire_v1.json records
the exact v1 encoding for the fixture specified in reproduction/rust_wire_interop.py.
The Python test codec constructs the trusted fixture independently, verifies
Rust-produced bytes, and compares Rust decoder decisions for Python-generated
valid, malformed and context-mismatched inputs. This is compatibility evidence
for the tested fixture, not exhaustive wire security or general typed admission.
