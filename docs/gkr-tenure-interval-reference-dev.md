# Explicit tenure intervals: synthetic reference (#87)

This development reference counts the union of confirmed date-only half-open
intervals for one fixed synthetic subject. The caller pre-trusts the subject,
an explicit nonempty source set, and both date cuts. All supplied rows must be
confirmed and known by the knowledge cut: a future-known row rejects the
whole input rather than being filtered. This is not a general as-of query.
The valid cut excludes its own day and clips accepted intervals.

An exact duplicate record under the same source and record ID contributes
only once. A conflict under that identity is rejected. The result lists all
contributing input keys, not a minimal proof or authenticated provenance.
Sources with the same record ID remain distinct. The fixed test unions
overlapping intervals and preserves a gap (seven days overall, three at
the earlier valid cut).

The existing GKR still evaluates a single hire/leave event sequence. It
returns UNKNOWN on the corresponding overlapping hires and its code and
behavior are unchanged. The reference is not invoked by GKR. No legal tenure,
year conversion, general calendars or time zones, authentication, or real
data are tested.

Run from the checkout root:

```sh
python3 -B -m unittest discover -s tests -p 'test_gkr_tenure_interval_reference_dev.py' -v
```
