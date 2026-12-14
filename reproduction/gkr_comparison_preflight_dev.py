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
_FIXED_INPUT = "1c5acc14595e6ec9671803986afb4de9b74958442de01d4d7e43d509c81a1e64"
_NO_FAULT = "423b45abee5a161b5cafab20efe70009492b843f3e2b030a1a3cf29182076e74"


def _fixed_plan():
    # Derive from the fixture, not from any receipt or the receipt runner's plan.
    for generation, batch in enumerate(fixture.BATCHES, 1):
        yield generation, ("publish", (batch,))
        for when, subject, valid, known, _ in fixture.CASES:
            if when == generation:
                yield generation, ("read", (subject, valid, known))


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inspect():
    """Uses only #215's already-public fixed fixture and no performance clocks."""
    if routes.ROUTES != ("direct", "full", "limited", "lazy"):
        raise ValueError("four required route selectors changed")
    reference = [row["expected"] for row in fixture.run()["ledger"]]
    baseline = None
    plan = tuple(_fixed_plan())
    if attempts._digest([attempts._SCHEMA, tuple(command for _, command in plan)]) != _FIXED_INPUT:
        raise ValueError("reviewed fixed fixture identity changed")
    if attempts._digest([attempts._SCHEMA, None]) != _NO_FAULT:
        raise ValueError("reviewed no-fault control identity changed")
    expected_schedule = [(op, command[0], generation, 1)
                         for op, (generation, command) in enumerate(plan)]
    lanes = {}
    for route in routes.ROUTES:
        receipt = attempts.run(route)
        if receipt["route"] != route:
            raise ValueError(f"{route}: route identity differs")
        if (receipt["input_sha256"], receipt["fault_sha256"]) != (_FIXED_INPUT, _NO_FAULT):
            raise ValueError(f"{route}: fixed input or no-fault identity differs")
        if baseline is None:
            baseline = receipt
        attempts.require_same_inputs(baseline, receipt)
        lane = receipt["committed"]
        reads = [run["detail"]["answer"] for run in lane if run["kind"] == "read"]
        if reads != reference or len(reads) != 20:
            raise ValueError(f"{route}: differs from full recomputation")
        schedule = [(row["operation"], row["kind"], row["generation"], row["attempt"])
                    for row in lane]
        if schedule != expected_schedule or len(expected_schedule) != 25:
            raise ValueError(f"{route}: fixed committed schedule or attempt differs")
        tried = [(row["operation"], row["kind"], row["attempt"], row["generation_before"], row["outcome"])
                 for row in receipt["attempts"]]
        if tried != [(op, kind, attempt, generation - int(kind == "publish"), "committed")
                     for op, kind, generation, attempt in expected_schedule]:
            raise ValueError(f"{route}: unexpected fixed-stream attempt accounting")
        for operation, trial in zip(lane, receipt["attempts"]):
            detail = operation["detail"]
            if operation["kind"] == "publish":
                expected_calls = len(detail["refreshed"])
            else:
                path = detail["path"]
                if path not in ("hit", "miss", "history", "boundary", "direct"):
                    raise ValueError(f"{route}: unrecognized fixed read path")
                expected_calls = int(path != "hit")
            counts = (trial["observe_started"], trial["observe_returned"])
            if any(type(count) is not int or count != expected_calls for count in counts):
                raise ValueError(f"{route}: no-fault observe counts differ from committed path")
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
