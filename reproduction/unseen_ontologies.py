"""Pinned release pairs that no earlier LogiStream experiment has used.

Files are fetched, hashed and projected, never redistributed. Sources: Human
Disease Ontology (CC0), Cell Ontology (CC BY 4.0), OBI (CC BY 4.0), and the
Human Phenotype Ontology (its own licence, https://hpo.jax.org/app/license).
"""
from hashlib import sha256
from pathlib import Path
import re
from urllib.request import urlopen

# name -> (repository, file, identifier prefix, two (commit, data-version, sha256))
SOURCES = {
    "doid": ("DiseaseOntology/HumanDiseaseOntology", "src/ontology/doid.obo", "DOID", (
        ("15b461c7805b044064c1fa436fa90c7bfb99bc00", "releases/2026-11-30/doid.obo",
         "39b07bc3d3ea0be1aa25b1032f48b025b7d7dfac35515055d7389d97bf3b703f"),
        ("7740caf3a0869ca8a178160b5d0a6a297fe93d47", "releases/2026-12-22/doid.obo",
         "10c37c09934191a3a415d7f526099a55db83b42bd48e44ccc0559e73b79e1669"))),
    "cl": ("obophenotype/cell-ontology", "cl.obo", "CL", (
        ("a0a9cb0bc0e5a9941384d30b108c101af8286151", "releases/2026-11-13",
         "f6c5911182da822693ac55e5cc3ca240301ac93e9a0b2494e87909705c852941"),
        ("a5614550edfc820dfb73c0761a495f1d57c5494b", "releases/2026-12-22",
         "0c3600dd361a99fd35b9a139a282a5ce2d4c877e4f1aeda8b5c577e4aa5600b0"))),
    "hp": ("obophenotype/human-phenotype-ontology", "hp.obo", "HP", (
        ("920d4eb3608b50a2c19ddb10290224ab35a759c5", "hp/releases/2026-09-01",
         "93dace952fcb3ec4728818857f6ba76bc2d5312f4d83266519b8694b8e798f22"),
        ("c4d36cbb9e567363432f784ae04ef71436c1d9f9", "hp/releases/2026-12-09",
         "af1b95a96840e915d9560005d736443c106d3fc6274f1e88b4536e8089ea53b4"))),
    "obi": ("obi-ontology/obi", "views/obi.obo", "OBI", (
        ("7edcdf07f769488b8b1dde2cda7029d2958866f5", "2026-07-27",
         "71c2aa99851163bb253fcba533b3f36b8dc26c0b96816280da4341996dd208b9"),
        ("954ec6ab81015db25e1bd756d18ec3fa6a8fd534", "2026-11-03",
         "d2bc5f8176c8bdc09debc77e4a10f9c19e1f08d6cec2599cb690b11615a6c2f6"))),
}


def project(text, prefix):
    """Live terms of one namespace and the is_a edges between them."""
    header, *stanzas = text.split("\n\n")
    version, = re.findall(r"^data-version: (.+)$", header, re.M)
    nodes, edges = set(), set()
    for stanza in stanzas:
        lines = stanza.strip().split("\n")
        if lines[0] != "[Term]" or "is_obsolete: true" in lines:
            continue
        name, = [x[4:] for x in lines if x.startswith("id: ")]
        found = re.fullmatch(re.escape(prefix) + ":([0-9]+)", name)
        if found is None:
            continue
        # A leading 1 keeps identifiers with leading zeros distinct.
        node = int("1" + found[1])
        nodes.add(node)
        for line in lines:
            parent = re.match("is_a: " + re.escape(prefix) + r":([0-9]+)(?:\s|$)", line)
            if parent:
                edges.add((node, int("1" + parent[1])))
    return version, sorted(nodes), {e for e in edges if e[1] in nodes}


def load(name, directory=Path("reproduced/unseen")):
    repository, file, prefix, releases = SOURCES[name]
    directory.mkdir(parents=True, exist_ok=True)
    for commit, version, digest in releases:
        path = directory / f"{name}-{commit}.obo"
        if path.exists():
            data = path.read_bytes()
        else:
            url = f"https://raw.githubusercontent.com/{repository}/{commit}/{file}"
            with urlopen(url, timeout=120) as response:
                data = response.read()
        if sha256(data).hexdigest() != digest:
            raise ValueError("unexpected bytes " + name)
        if not path.exists():
            path.write_bytes(data)
        found, nodes, edges = project(data.decode(), prefix)
        if found != version:
            raise ValueError("unexpected version " + name)
        yield nodes, edges
