# R02 candidate-ledger development probe (#115)

This fixture compares two fixed orders of **exactly the same occurrence
multiset** for each of four synthetic requests. It is not a learned ranking,
performance benchmark, S3 evaluation, proof-kernel adapter, or release
feature. The current production path is unchanged.

The common scan observes at most three emissions. The raw view selects at
most two emissions; the separate shadow view selects at most two distinct
reading keys from the same bounded prefix, not from a free rescan. The
receipt-check allowance applies separately to each view. Raw and shadow
views do not establish equal physical cost. Receipt checks count attempts, not
candidate hits or verified-answer hits; the ledger reports them
separately. Both arms always use the same input, initial trusted leaf
manifest, and profile.

Reading keys include predicate, ordered arguments, polarity, valid day,
context, and revision. A raw origin (record ID and span) is separate.
Duplicate occurrences remain visible and distinct origins for the same
reading are retained; they do not multiply the answer count. Each
accepted synthetic receipt still binds the exact input/state/profile
frame, checker label, occurrence, typed reading and span. The one-leaf
proof is checked against independently listed synthetic trusted facts.
The label is not authentication or general proof verification. Missing
verification, a bound mismatch, or no candidate leaves UNKNOWN, never
NONDERIVED. No source inherits another source's verification.

From the root of a local copy containing these four files, run:

```sh
python -B -E -S -m reproduction.r02_candidate_ledger_dev
python -B -E -S -m unittest discover -s tests -p 'test_r02_candidate_ledger_dev.py' -v
```

Run with `--help` for the command scope. Use `--stdin` only with a trusted
synthetic fixture. The same caller-provided JSON supplies candidate
occurrences, synthetic trusted leaves, and labeled receipts together.
Although the ledger checks their internal bindings, it does not
authenticate the caller, inputs, leaves, or receipts and is not a trust
boundary for adversarial input. Do not submit untrusted or real evidence.
Both views keep all four requests in the denominator.
The hand-written count pairs are (candidate hits, verified answer hits):

| Arm | Raw top-2 | Distinct top-2, within the same raw scan |
| --- | --- | --- |
| A | (2, 1) / 4 | (3, 2) / 4 |
| B | (3, 2) / 4 | (3, 2) / 4 |

An apparent one-request difference disappears in the shadow view.
The suite also covers swapped and duplicate slots, dropped tails, foreign
receipts and leaves, retained origins, independently isolated day/context/
revision mismatches, and check-budget exhaustion. These are finite
fixtures with no timing or cost claim, and cannot accept #115 or #77.
