# Selected-witness label boundary (development only)

The trust side supplies a frozen, unique trial plan, the ground reading and
positive polarity, its context/version and base/reading snapshots, and a
separate table of premise annotations. An observation can fill only an
existing slot, once. Duplicate reports are rejected even if identical; two
distinct planned trials can legitimately share a witness digest. Missing
slots still count as trials without a fake observed label.

The candidate supplies only the selected proof. Only used premises in a
verified witness receive typed, independently scoped labels. An actual
supported premise does not count as a fault. Conflicting or unassessed
labels grant no eligibility, and malformed annotations stop label projection
rather than silently dropping a possibly contradictory record. Invalid
proof and no observed proof remain distinct. No result supplies a negative
label for the conclusion or says no alternate witness exists.

All identities and oracle provenance are supplied by a trusted synthetic
fixture, not authenticated. No learner, corpus, model, product change or
whole-Issue acceptance. Trial count and eligible witness count are separate.

Plan keys use domain-separated canonical JSON over schema version, ordered
slots and scope fields. An observation carries the claimed plan key and slot;
an unchanged record from a different roster/order/context cannot silently
fill a local slot. An intentionally new trusted plan has its own denominator.
This does not authenticate senders or prevent relabeling by an attacker who
can replace the observation's claimed key. It is not transport replay defense.
