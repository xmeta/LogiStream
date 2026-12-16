# Synthetic multiple-switch age replay (#87)

A trusted caller may explicitly use the development table adapter with a
fixed named synthetic region, version, half-open UTC coverage interval,
initial integer minute offset, and two to sixteen strictly increasing UTC
switches. Each switch sets the active offset starting at its instant.
Redundant entries are allowed and bound as part of the exact table.
Offsets must be within ±14 hours. UTC at the end, unordered or repeated
switches, non-UTC instants and unsupported offsets are refused. The
adapter never looks up a clock or region on the host.

The selected offset drives the existing #382 age-wire derivation, including
the source digest, commit cut, knowledge day, age precision and cited rows.
The outer receipt binds all transitions and the input UTC, not only the
instantaneous offset or result. Only fresh exact agreement permits a match.
Repeated wall times after a backward switch are not ambiguous when starting
from an explicit UTC instant; this adapter does not ingest local wall times.

Tests cover a synthetic return to the original offset, both switch edges,
repeated wall time, an unchanged answer and evidence under different
tables, independent knowledge and commit cuts, and malformed tables. It does not
add a transport, an external authenticity or real-region DST guarantee,
sub-day knowledge, legal-age handling, #35 migration or #87 acceptance.
