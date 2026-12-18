"""Single-handoff synthetic replay, not an execution or authorization API."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Key:
    repo: str
    pr: int
    base: str
    head: str
    phase: str
    packet_sha: str
    assignee: str


@dataclass(frozen=True)
class Event:
    kind: str
    key: Key
    actor: str
    sequence: int


@dataclass(frozen=True)
class Result:
    waiting: int
    eligible: bool
    started: int


def replay(expected, events):
    """The trusted caller fixes one handoff after synchronization.

    Sequences in the fixtures describe capture order, not arrival order.
    Actor and read/start evidence are model inputs, not authenticated here.
    """
    ack = None
    started = 0
    seen = set()
    for event in events:
        if event in seen:
            continue
        seen.add(event)
        if event.key != expected or event.actor != expected.assignee:
            continue
        if event.kind == "READ_ACK" and ack is None:
            ack = event.sequence
        elif event.kind == "START_EVIDENCE" and ack is not None and event.sequence > ack:
            started = 1
    return Result(int(ack is None), ack is not None and not started, started)
