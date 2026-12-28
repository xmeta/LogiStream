"""Bounded trials of Horn reduction, with original-rule verification."""
from reproduction.horn_backbone import Shortcuts
from reproduction.horn_version_scc import Session


def prepare(rules, inputs, *, revisions, spread=True):
    """Use the supplied batch length to skip preprocessing on single queries."""
    if type(revisions) is not int or revisions < 1:
        raise ValueError("revisions must be a positive integer")
    if revisions == 1:
        return Session(rules, inputs)
    return Shortcuts(rules, inputs, adaptive=True, spread=spread)
