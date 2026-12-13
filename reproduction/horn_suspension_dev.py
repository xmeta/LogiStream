"""Development comparison for #69. No independent evaluation or route selection."""
from collections import Counter
import json

from logistream.core.proof_tasks import Config, generate, oracle
from reproduction.horn_budget_followup import CAPS, adapt
from reproduction.horn_budget_solver import run

CONFIG = Config(depth=6, branch=2, distractors=3, constants=24)
ROUTES = {
    "indexed": ("indexed", False),
    "slice": ("slice_resume", False),
    "restart": ("goal_cut_or_indexed", False),
    "restart_short": ("goal_cut_or_indexed", True),
    "suspend": ("suspended", False),
    "suspend_short": ("suspended", True),
}


def compare():
    stats = {cap: {name: Counter() for name in ROUTES} for cap in CAPS}
    for index in range(256):
        task = generate("dev", index, CONFIG)
        q = adapt(task)
        expected = "VERIFIED" if oracle(task.snapshot, task.query) else "NONDERIVED"
        for cap, rows in stats.items():
            decided = {}
            for name, (route, short) in ROUTES.items():
                result = run(q, route, cap, short_first=short)
                used = sum(result[k] for k in ("index", "slice", "search", "check"))
                if used != result["used"] or used > cap:
                    raise ValueError((index, cap, name, "invalid meter"))
                if result["status"] not in (expected, "UNKNOWN"):
                    raise ValueError((index, cap, name, "incorrect result"))
                decided[name] = result["status"] == expected
                row = rows[name]
                row[result["status"]] += 1
                row["work"] += used
                if result["stop"]:
                    row["stop_" + result["stop"]] += 1
            for name, answer in decided.items():
                rows[name]["gain_vs_restart"] += int(answer and not decided["restart"])
                rows[name]["loss_vs_restart"] += int(not answer and decided["restart"])
    return stats


if __name__ == "__main__":
    print(json.dumps(compare(), indent=2, sort_keys=True))
