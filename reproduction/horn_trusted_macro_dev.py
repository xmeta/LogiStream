"""Development-only finite positive ground Horn declaration boundary."""
from dataclasses import dataclass
from reproduction.horn_budget_solver import Query
from reproduction.horn_original_check import check_original

@dataclass(frozen=True)
class Spec:
    version: str
    rules: tuple
    premises: frozenset
    goal: int

def _atom(value):
    return type(value) is int and value >= 0

def _valid(s):
    return (type(s) is Spec and type(s.version) is str and bool(s.version)
            and _atom(s.goal) and type(s.premises) is frozenset
            and all(_atom(x) for x in s.premises) and type(s.rules) is tuple
            and all(type(row) is tuple and len(row)==2 and _atom(row[0])
                    and type(row[1]) is tuple and all(_atom(x) for x in row[1])
                    for row in s.rules))

def verify(expected, offered, certificate, cap):
    if not _valid(expected) or type(cap) is not int or cap<0:
        return "UNKNOWN",0
    if not _valid(offered) or offered!=expected:
        return "INVALID",0
    if type(certificate) is not tuple or any(type(i) is not int for i in certificate):
        return "INVALID",0
    return check_original(Query(expected.premises, expected.rules, expected.goal),
                          True, certificate, cap)
