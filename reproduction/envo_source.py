"""Pinned ENVO graphs, released by the Environment Ontology project under CC0."""
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.request import urlopen

SOURCES = (
    ("2025-08-19", "156dd8a9a8962657b2645524d8da93aedb647106",
     "29eb4832d869665e52c0b61379cef4190a84b717a75127b2868fd7ddc09dd51c"),
    ("2025-10-20", "277923374a245312d14d413340abeafb1d7507ae",
     "3bbce0f0bc4a7f78a1d99807911cf7e5e44cc39ed67eddbafbe78059ddcfda47"),
    ("2026-06-26", "a2455d1a77e46bb8a664d65a157166b539269042",
     "c3c288b9d95cf1e62b0146bcb2a365bdbd294b0072bbf2efab8819e5db8fff2b"),
    ("2026-10-23", "f3979d8c3b6a468285aa7d94b57448346b893944",
     "6e3c1f8352091d3b5575c97ba8e487220a8cf62456555a7628260bced00fda9d"),
)
PREFIX = "http://purl.obolibrary.org/obo/ENVO_"


def project(graph, names, prefix=PREFIX):
    ids = {}
    for node in graph["nodes"]:
        uri = node["id"]
        if (not uri.startswith(prefix) or node.get("type") != "CLASS"
                or node.get("meta", {}).get("deprecated", False)):
            continue
        suffix = uri[len(prefix):]
        if not re.fullmatch("[0-9]+", suffix):
            raise ValueError(uri)
        key = int("1" + suffix)
        if prefix + str(key)[1:] != uri or names.setdefault(key, uri) != uri:
            raise ValueError("ambiguous identifier")
        ids[uri] = key
    edges = {(ids[e["sub"]], ids[e["obj"]]) for e in graph["edges"]
             if e["pred"] == "is_a" and e["sub"] in ids and e["obj"] in ids}
    return sorted(ids.values()), edges


def load(directory=Path("reproduced/envo")):
    directory.mkdir(parents=True, exist_ok=True)
    names = {}
    for date, commit, digest in SOURCES:
        path = directory / (date + ".json")
        if path.exists():
            data = path.read_bytes()
        else:
            url = f"https://raw.githubusercontent.com/EnvironmentOntology/envo/{commit}/envo.json"
            with urlopen(url, timeout=60) as response:
                data = response.read()
        if sha256(data).hexdigest() != digest:
            raise ValueError("unexpected graph bytes " + date)
        if not path.exists():
            with path.open("xb") as f:
                f.write(data)
        graph, = json.loads(data)["graphs"]
        if graph["meta"]["version"] != f"http://purl.obolibrary.org/obo/envo/releases/{date}/envo.json":
            raise ValueError("unexpected version")
        yield project(graph, names)
