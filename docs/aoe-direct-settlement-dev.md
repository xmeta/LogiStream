# Direct local reasoning settlement (development, #355)

The probe in `reproduction/aoe_direct_settlement_dev.py` uses the existing
`Coordinator.begin`, `Transaction.run`, `cancel` and `publish` operations.
It asks whether one serial local owner can use a genuine current result once
and account for a retired result without forwarding it. It does not replace
the transaction's existing independent proof check.

An in-process wait key is paired with the actual transaction before work
starts. The caller passes the same native `Outcome` object back with that key.
A field-equal reply from a different call is not interchangeable. Once a
reply is used, repeats do not produce another handoff or another settlement.
Within one parent, a request ID stays bound to its parsed query. A forwarded
request or a started attempt without a confirmed terminal outcome and charge cannot be
reissued. An unstarted retired attempt may be replaced with a separate allowance:
the old hold stays held, and the old key can no longer start or accept work.
A started attempt can be replaced only once the parent knows its terminal
outcome and exact charge, and only if the request was not forwarded.
Delivery and settlement may still be pending; the old hold is not released
until its genuine receipt. The ID is not evidence of delivery origin.
The caller loses eligibility on retirement or version change, including a
return to the same tip with a different epoch.

With an existing coordinator containing the synthetic fact `parent(a,b)`:

```python
from reproduction.aoe_direct_settlement_dev import DirectParent

parent = DirectParent(coordinator, ceiling=3)
key = parent.offer("ancestor(a,b)", "example", allowance=3)
reply = parent.call(key)
status, published = parent.receive(key, reply)  # FORWARDED
assert parent.balance() == (2, 0, 1)  # settled, held, available
assert parent.receive(key, reply) == ("DUPLICATE", None)
```

Only logical `rule_visits` are counted. The fixed solver profile checks fuel
before each attempt, starts with a fresh meter and uses one `run` with no hint
or loop charge, then `publish(policy="discard")`. A confirmed visit count can
equal the allowance. If exhaustion precedes the requested cancellation, the
native transaction remains exhausted and returns UNKNOWN; confirmed visits
still count. No final receipt means the hold cannot be reclaimed here.
The fixed positive-allowance profile retains one row per offer, including
settled rows: each costs at least one held or settled tick. The count is
therefore bounded by the supplied ceiling, not by a practical memory limit.

This is a single-process, serial, one-to-one caller control. There is no
distributed delivery or durable recovery, authorization change, ledger
write through the probe, actual CPU/RSS cost guarantee, or #355 acceptance.
The regression is picked up by the repository's normal unittest discovery.
