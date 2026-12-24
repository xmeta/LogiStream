"""Cross-check learning and integration archives. No private inputs."""
import hashlib
import json
from pathlib import Path

from logistream.core.ledger import parse
from logistream.experiments.integration import reachable, reconstruct, scenario
from reproduction.check_pilot import check
from reproduction.integration_pilot import summary

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "results" / "pilot-v1"
RUNS = {
    "integration-first.json": "5b05dca055d72d4fdeaea9fcebaf180920fa91d22452f574bae805187b038d23",
    "integration.json": "1830a1670ee9238835d6adc0a9848ebb35a5bce0ea9ad41d387ad864312c3044",
    "integration-reviewed.json": "5c4759ccc418a4fbdc5394228386febf11d88f8876116d6bb9d3fe922a74269e",
}


def audit(folder=LOGS):
    check(folder)
    for name, expected_hash in RUNS.items():
        raw = (folder / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected_hash:
            raise ValueError("unexpected archive " + name)
        data = json.loads(raw)
        for kind, weight in data["weights"].items():
            rows = [json.loads(line) for line in (folder / (kind + ".jsonl")).read_bytes().splitlines()]
            if [r["weights"] for r in rows if r["seed"] == 11 and not r["lm"]] != [weight]:
                raise ValueError(f"{name}: model mismatch")
        for row in data["rows"]:
            events, text = scenario(row["seed"])
            snap, tip = reconstruct(events)
            positive = reachable(snap, parse(text, "ancestor"))
            expected = "VERIFIED" if positive else "NONDERIVED"
            if (row["tip"] != tip or row["identity"] != snap.identity or
                    row["expected"] != expected or row["status"] != expected or
                    row["checked"] is not positive):
                raise ValueError(f"{name}: invalid answer")
        failures = sum(t["error"] > 1e-6 for t in data["replay"])
        if name == "integration-first.json":
            if failures != 45:
                raise ValueError(f"{name}: historical failure changed")
        else:
            summary(data["rows"], data["replay"])
        print(name, len(data["rows"]), "answers,", failures, "replay failures")


if __name__ == "__main__":
    audit()
