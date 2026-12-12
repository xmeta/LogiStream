"""Cross-check ENVO projection counts on original URI strings, without integer IDs."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

from reproduction.envo_source import SOURCES


def reach(edges):
    children = defaultdict(list)
    for child, parent in edges:
        children[parent].append(child)
    result = set()
    for root in list(children):
        stack = children[root].copy()
        while stack:
            v = stack.pop()
            if (v, root) not in result:
                result.add((v, root))
                stack.extend(children.get(v, ()))
    return result


def audit(folder, archive):
    previous = set()
    prefix = "http://purl.obolibrary.org/obo/ENVO_"

    def strip(uri):
        return uri.removeprefix(prefix).lstrip("0") or "0"

    for (date, _, digest), row in zip(SOURCES, archive["rows"], strict=True):
        raw = (folder / (date + ".json")).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError(date)
        graph = json.loads(raw)["graphs"][0]
        ids = {n["id"] for n in graph["nodes"] if n.get("type") == "CLASS"
               and not n.get("meta", {}).get("deprecated") and n["id"].startswith(prefix)}
        edges = {(e["sub"], e["obj"]) for e in graph["edges"] if e["pred"] == "is_a"
                 and {e["sub"], e["obj"]} <= ids}
        full = reach(edges)
        sizes = Counter(map(strip, ids))
        reduced = reach({(strip(x), strip(y)) for x, y in edges})
        extra = sum(sizes[x] * sizes[y] for x, y in reduced) - len(full)
        check = dict(nodes=len(ids), edges=len(edges), reachable=len(full), spurious=extra,
                     lost=len(previous - full), gained=len(full - previous),
                     collisions=sum(n > 1 for n in sizes.values()))
        if any(row[k] != v for k, v in check.items()):
            raise ValueError((date, check))
        snow, drought, ice = (prefix + s for s in ("01000745", "1000745", "01000746"))
        if ((snow, ice) not in full or (drought, ice) in full
                or (strip(drought), strip(ice)) not in reduced):
            raise ValueError("example mismatch")
        print(date, check)
        previous = full


if __name__ == "__main__":
    audit(Path("reproduced/envo"), json.loads(Path("results/envo-revisions-v1.json").read_bytes()))
