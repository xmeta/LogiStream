"""Pure routing contract for #109. Never grants authority or answers a query."""
from dataclasses import dataclass
from enum import Enum


class Kind(Enum):
    FACT = "E"
    BINDING = "R"
    OPERATION = "A"
    SEARCH = "W"


@dataclass(frozen=True)
class Version:
    snapshot: str
    schema: str
    router: str
    model: str
    context: str
    watermark: int

    def __post_init__(self):
        if (any(type(v) is not str or not v.strip() for v in
                (self.snapshot, self.schema, self.router, self.model, self.context))
                or type(self.watermark) is not int or self.watermark < 0):
            raise ValueError("incomplete trusted version")


@dataclass(frozen=True)
class Address:
    version: Version
    kind: Kind
    predicate: str
    arguments: tuple[str, ...]
    role: str

    def __post_init__(self):
        if (type(self.version) is not Version or type(self.kind) is not Kind
                or type(self.arguments) is not tuple or not self.arguments
                or any(type(v) is not str or not v.strip()
                       for v in (self.predicate, self.role, *self.arguments))):
            raise ValueError("unsupported semantic address")


def write_target(event, current, *, admitted):
    """Return a derived index key only for an already admitted current event."""
    if (admitted is True and type(event) is Address and type(current) is Version
            and event.version == current and event.kind is not Kind.SEARCH):
        return event
    return None


def read_plan(query, current, available, *, allowed, budget):
    """Caller supplies trusted scope and permission. Reserve one exact call.

    Empty plan means UNKNOWN. A candidate still requires verification. SEARCH
    uses a query-local workspace and has no persistent write target.
    """
    if (allowed is not True or type(budget) is not int or budget < 1
            or type(current) is not Version or type(query) is not Address
            or query.version != current):
        return ()
    if budget >= 2 and type(available) is Address and available == query:
        return (query.kind.value, "exact")
    return ("exact",)
