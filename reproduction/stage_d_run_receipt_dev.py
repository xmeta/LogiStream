"""Development-only linkage for one synthetic Stage D run."""
from dataclasses import dataclass
from hashlib import sha256


@dataclass(frozen=True)
class Marker:
    run: str
    sequence: int
    tick: int


@dataclass(frozen=True)
class Terminal:
    marker: Marker
    key: tuple


@dataclass(frozen=True)
class Receipt:
    marker: Marker
    output_sha256: str


def linked(expected_run, expected_keys, start, terminals, receipt, output):
    """Expected run and keys are independently fixed fixture inputs."""
    if receipt.output_sha256 != sha256(output).hexdigest():
        return False
    markers = (start, *(e.marker for e in terminals), receipt.marker)
    if any(x.run != expected_run for x in markers):
        return False
    if any(a.sequence >= b.sequence or a.tick > b.tick
           for a, b in zip(markers, markers[1:])):
        return False
    keys = tuple(e.key for e in terminals)
    return len(keys) == len(expected_keys) and set(keys) == expected_keys
