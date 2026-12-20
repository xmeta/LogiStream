# Synthetic rolling spend before dispatch (#100)

This development helper sums caller-trusted, frozen synthetic `(tick, Usage)`
rows on `(now - window, now]` in steps, bytes and items. All supplied rows
are checked, even expired rows. Invalid types, future ticks and an
unrepresentable retained sum are rejected. Multiple charges at the same tick
are added. The helper has no charge IDs, deduplication or authenticity check.

The synthetic test passes that total to the existing dispatch preflight.
At the lower edge one charge expires and the budget reason disappears; a
changed source version still blocks dispatch. The input versions are fixed
fixture values, not read from a live ledger. The helper neither charges nor
schedules, uses no system clock, and is not a real payment, ledger, or
production authorization mechanism. Existing AMC and preflight code and CI
settings are unchanged.

Run from the checkout root:

```sh
python3 -B -m unittest discover -s tests -p 'test_amc_rolling_spend_dev.py' -v
```
