"""Issue #208: inspect public development readiness, never run a benchmark."""
import hashlib
import json
from pathlib import Path

from logistream.core import gkr
from reproduction import gkr_correction_attempt_receipt_dev as attempts
from reproduction import gkr_correction_calibration as calibration
from reproduction import gkr_correction_dev as fixture
from reproduction import gkr_correction_routes_dev as routes


# Evidence boundaries, not declarations of successful benchmark coverage.
_PHASES = (
    ("initial_build", "PARTIAL", "Fresh Replay; no separate derived index build meter"),
    ("staging", "PARTIAL", "Committed copies/appends only; failed append work not metered"),
    ("invalidate_refresh", "PARTIAL", "Committed subjects and observe entries/returns only"),
    ("current_reads", "PARTIAL", "Path and observe entries/returns; no cache residency meter"),
    ("historical_reads", "PARTIAL", "Live retained log, not cold restart or persisted restore"),
    ("evict_and_reread", "MISSING", "No common eviction/reread lifecycle in this replay"),
    ("check_sources", "PARTIAL", "Sources compared; full check costs are not accounted"),
    ("retention", "MISSING", "Common raw vs route-specific retained bytes not measured"),
    ("exhaustion", "PARTIAL", "Synthetic failure/retry is not supervised resource exhaustion"),
)
_BLOCKERS = (
    "Implement common lifecycle with cold restore, forced eviction and subsequent reread.",
    "Enforce the same parent-side resource and output envelope from startup through validation; keep exhausted, invalid and failed series.",
    "Pin and authorize a separate workload, sample count, bounds and adoption criteria before independent evaluation.",
)
_MODULES = (gkr, calibration, fixture, routes, attempts)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inspect():
    """Uses only #215's already-public fixed fixture and no performance clocks."""
    if routes.ROUTES != ("direct", "full", "limited", "lazy"):
        raise ValueError("four required route selectors changed")
    reference = [row["expected"] for row in fixture.run()["ledger"]]
    baseline = None
    lanes = {}
    for route in routes.ROUTES:
        receipt = attempts.run(route)
        if receipt["route"] != route:
            raise ValueError(f"{route}: route identity differs")
        if baseline is None:
            baseline = receipt
        attempts.require_same_inputs(baseline, receipt)
        lane = receipt["committed"]
        reads = [run["detail"]["answer"] for run in lane if run["kind"] == "read"]
        if reads != reference or len(reads) != 20:
            raise ValueError(f"{route}: differs from full recomputation")
        schedule = [(row["operation"], row["kind"], row["generation"]) for row in lane]
        baseline_schedule = [(row["operation"], row["kind"], row["generation"])
                             for row in baseline["committed"]]
        if (schedule != baseline_schedule or len(schedule) != 25
                or [row["operation"] for row in lane] != list(range(25))):
            raise ValueError(f"{route}: committed operation order differs")
        tried = [(row["operation"], row["kind"], row["attempt"], row["outcome"])
                 for row in receipt["attempts"]]
        if tried != [(op, kind, 1, "committed") for op, kind, _ in schedule]:
            raise ValueError(f"{route}: unexpected fixed-stream attempt accounting")
        lanes[route] = {"requests": len(reads), "operations": len(schedule),
                        "full_answers_match": True}
    return {
        "schema": "gkr-comparison-preflight-v1",
        "source_sha256": {**{module.__name__: _sha(module.__file__) for module in _MODULES},
                          "reproduction.gkr_comparison_preflight_dev": _sha(__file__)},
        "fixed_input_sha256": baseline["input_sha256"],
        "control_sha256": baseline["fault_sha256"],
        "lanes": lanes,
        "phases": [{"phase": p, "status": s, "boundary": b} for p, s, b in _PHASES],
        "benchmark": {"admission": "NO_GO", "equal_resource_budget_established": False,
                      "timing": None, "peak_rss": None, "evaluation_rows": 0,
                      "blockers": list(_BLOCKERS)},
    }


if __name__ == "__main__":
    print(json.dumps(inspect(), indent=2, sort_keys=True))
