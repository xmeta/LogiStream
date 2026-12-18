"""Fixed synthetic accounting example, not an operational reward."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Ticket:
    claim: str
    version: str
    independent: bool
    accepted: bool


def measure(expected, outcome, tickets, cost):
    if outcome == "VERIFIED" and not any(
        r.independent and r.accepted and (r.claim, r.version) == expected
        for r in tickets
    ):
        raise ValueError("unverified VERIFIED cannot enter scoring")
    old = sum(r.accepted for r in tickets)
    quality = int(outcome == "VERIFIED")
    return (old, quality, 1, cost)

