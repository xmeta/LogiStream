# A closed two-node plan before reservation (Refs #355)

The synthetic local caller may supply data naming exactly one ordered
solve-to-project dependency and one logical rule-visits reservation. The
adapter recognizes only the fixed profile, declared local read effects,
and exact node signatures. Node IDs may be renamed and listing order is
irrelevant. Unique IDs and capabilities, the edge direction, and matching
producer output / consumer input determine the only legal order. Those signatures are labels for existing
operations, not authority to register an executor. Extra inputs, mismatched
types, alternate capabilities and unsupported graphs are rejected.

The trusted serial owner separately provides local permission, tip, epoch,
and a reservation cap. The plan does not authenticate a Ledger; the
trusted caller chooses the existing local owner and its ledger. Before the existing two-node probe is started, the
adapter compares the owner pin to the real Coordinator and checks available
logical ticks. A rejected plan does not call offer, execute, receive or
project, and cannot change accounting. The existing execution and proof
checks are unchanged; a well-formed plan may still abstain.

Run `python -m unittest discover -s tests -p test_aoe_fixed_plan_preflight_dev.py`.
This is a closed synthetic input check, not a reusable DAG executor, product
authorization, dynamic operator registry, concurrency guarantee or an
estimate of time, memory or production cost. Local-read describes effects
on the ledger and visibility; an accepted run still reserves and settles
the probe's logical ticks in memory.
