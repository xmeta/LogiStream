"""Optional local profile. Each route runs in a fresh process (requires psutil)."""
import json
from multiprocessing import get_context
import random
from time import perf_counter_ns, process_time_ns

from reproduction.horn_budget_solver import percentile, run
from reproduction.horn_suspension_dev import CAPS, CONFIG, ROUTES, adapt, generate, oracle


def profile(name):
    import psutil

    route, short = ROUTES[name]
    cases = []
    for index in range(256):
        task = generate("dev", index, CONFIG)
        expected = "VERIFIED" if oracle(task.snapshot, task.query) else "NONDERIVED"
        cases.append((adapt(task), expected))
    rows = {}
    for cap in CAPS:
        elapsed = []
        cpu = process_time_ns()
        for repeat in range(5):
            order = list(range(len(cases)))
            random.Random(repeat).shuffle(order)
            for index in order:
                q, expected = cases[index]
                start = perf_counter_ns()
                result = run(q, route, cap, short_first=short)
                elapsed.append(perf_counter_ns() - start)
                if result["status"] not in (expected, "UNKNOWN"):
                    raise ValueError((name, index, cap))
        rows[cap] = dict(cpu_ns=process_time_ns() - cpu,
                         p50_ns=percentile(elapsed, .50), p95_ns=percentile(elapsed, .95))
    process = psutil.Process()
    if hasattr(process.memory_info(), "peak_wset"):
        peak = process.memory_info().peak_wset
    else:
        import resource
        import sys
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform != "darwin":
            peak *= 1024
    return dict(times=rows, process_peak_bytes=peak)


if __name__ == "__main__":
    names = list(ROUTES)
    random.Random(69).shuffle(names)
    with get_context("spawn").Pool(1, maxtasksperchild=1) as pool:
        print(json.dumps(dict(zip(names, pool.map(profile, names, chunksize=1))), indent=2))
