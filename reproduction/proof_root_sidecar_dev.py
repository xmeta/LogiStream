"""#206: one layout-neutral, non-authoritative two-cut sidecar fixture."""
from collections import defaultdict
import json

from reproduction import proof_root_layouts_dev as frames
from reproduction import proof_root_manifest_dev as manifest


def canonical(layout, *, ledger, tip, query, rules, history_version,
              history_digest, historical_frame, historical_roots,
              current_frame, current_roots):
    """Derive metadata only from both successfully rechecked worksets.

    Current and historical pins and expected worksets come from the caller,
    not from the sidecar. The format is for this dev fixture, not a store.
    """
    if history_version is None or history_digest is None:
        return None
    policy = dict(ledger=ledger, tip=tip, query=query, rules=rules)
    old = frames.decode(layout, historical_frame, expected_roots=historical_roots,
                        history_version=history_version, history_digest=history_digest,
                        **policy)
    now = frames.decode(layout, current_frame, expected_roots=current_roots, **policy)
    if old.status is not manifest.Match.SAME or now.status is not manifest.Match.SAME:
        return None
    by_generation = defaultdict(list)
    for pin, workset in ((history_digest, old.roots), (tip, now.roots)):
        for root_number, root in enumerate(workset):
            for origin in root.origins:
                by_generation[origin.raw, origin.admission].append([pin, root_number])
    return json.dumps({
        "current": tip, "historical": [history_version, history_digest],
        "reverse": [[raw, generation, hits]
                    for (raw, generation), hits in sorted(by_generation.items())],
    }, sort_keys=True, separators=(",", ":")).encode("ascii")


def matches(candidate, layout, **policy):
    """Do not parse candidate metadata; reject any noncanonical byte string."""
    if type(candidate) is not bytes:
        return False
    expected = canonical(layout, **policy)
    return expected is not None and candidate == expected
