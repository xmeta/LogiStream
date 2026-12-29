"""Pinned public release pairs for the #588 confirmatory run.

Empty until the sources are pinned in a reviewed PR, from an environment that
can reach them. Candidates, in the order the protocol fixes: Gene Ontology
(go-basic), MONDO, Mammalian Phenotype, UBERON. Each entry will name the
repository, file, identifier prefix and two (commit, data-version, sha256),
as in reproduction.unseen_ontologies, and nothing else will be read.
"""
from pathlib import Path

from reproduction import unseen_ontologies

SOURCES = {}

# The #505 result that fixes L: the decision and its time rows, each with its
# SHA-256, pinned once #505 has reported. None until then.
L_SOURCE = None  # dict(decision=(path, sha256), rows=[(path, sha256), ...])


def load(name, directory=Path("reproduced/symbolic")):
    if name not in SOURCES:
        raise KeyError("not pinned: " + name)
    # Same fetch, hash check and projection as the #505 sources.
    saved = unseen_ontologies.SOURCES
    try:
        unseen_ontologies.SOURCES = SOURCES
        return list(unseen_ontologies.load(name, directory))
    finally:
        unseen_ontologies.SOURCES = saved
