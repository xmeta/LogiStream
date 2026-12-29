"""Run the arms of docs/evidence-cost-protocol.md (#74 stage 3b).

Each run of the Rust example `evidence_cost` is a process of its own. Checks
(answers and memory) may run in parallel; timed runs never do. The confirmatory
seeds need --confirm, a clean checkout and are run once.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import platform
from random import Random
import subprocess

CRATE = Path(__file__).parents[1] / "rust" / "semantic-kernel"
CARGO = ("cargo", "+1.85.1")
ARMS = ("incremental", "rebuild", "rebind", "rebind-again", "cache", "closure")
SHAPES = ("layers", "chains", "islands")
SIZES = (1024, 4096)
ASKED = (1, 8, 32)
PATTERNS = ("hot", "uniform")
CHANGES = ("evidence", "theory")
CONDITIONS = tuple(product(SHAPES, SIZES, ASKED, PATTERNS, CHANGES))
DEV_SEEDS = (911,)
CONFIRM_SEEDS = (2003, 2011, 2017)
REPEATS = 7
TURNS = 65  # The first commit and 64 more.


TIMES_OF_CHANCE = ("record_ns", "clock_ns", "theory_ns", "estimate_ns")
OUTPUTS = {"check": "results/evidence-cost/checks.jsonl",
           "time": "results/evidence-cost/times.jsonl"}
ROOT = Path(__file__).parents[1]
# These can change the program that Cargo builds.
BUILD_VARIABLES = ("RUSTFLAGS", "RUSTC", "RUSTDOC", "CARGO_ENCODED_RUSTFLAGS", "CARGO_BUILD_",
                   "CARGO_PROFILE_", "CARGO_TARGET_", "RUSTC_")


def git(*args):
    return subprocess.run(("git", *args), cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout.rstrip("\n")


def read(path):
    try:
        return Path(path).read_text(encoding="utf8").strip()
    except OSError:
        return None


def identity():
    """What tells this machine, since its last start, from any other one.

    Clones of one image share the machine ID, so the ID of the running kernel
    and the network addresses count as well.
    """
    addresses = sorted(filter(None, map(read, Path("/sys/class/net").glob("*/address"))))
    parts = dict(machine=read("/etc/machine-id"), boot=read("/proc/sys/kernel/random/boot_id"),
                 host=platform.node(), addresses=addresses)
    if not parts["boot"]:
        raise SystemExit("this machine cannot be identified")
    return parts


def digest(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def processors():
    """Everything about the processors but their momentary speed."""
    drop = ("cpu MHz", "bogomips")
    lines = [line.split(":", 1) for line in read("/proc/cpuinfo").splitlines() if ":" in line]
    facts = [(k.strip(), v.strip()) for k, v in lines if k.strip() not in drop]
    first = dict(reversed(facts))
    caches = sorted(Path("/sys/devices/system/cpu/cpu0/cache").glob("index*/size"))
    return dict(model=first.get("model name"), microcode=first.get("microcode"),
                usable=sorted(os.sched_getaffinity(0)), caches=[read(c) for c in caches],
                governor=read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"),
                all=digest(facts))


def memory():
    fields = dict(line.split(":", 1) for line in read("/proc/meminfo").splitlines())
    return dict(total=fields["MemTotal"].strip(), swap=fields["SwapTotal"].strip(),
                huge_pages=read("/sys/kernel/mm/transparent_hugepage/enabled"))


def changes():
    """Tracked changes and untracked files, except the results of this study."""
    lines = git("status", "--porcelain", "--untracked-files=all").splitlines()
    return [line for line in lines if line not in {"?? " + path for path in OUTPUTS.values()}]


def build_environment():
    return {k: v for k, v in os.environ.items() if not k.startswith(BUILD_VARIABLES)}


def build():
    subprocess.run((*CARGO, "build", "--release", "--locked", "--offline", "--example",
                    "evidence_cost"), cwd=CRATE, env=build_environment(), check=True)
    return CRATE / "target" / "release" / "examples" / "evidence_cost"


def environment(binary, confirm):
    """All that has to stay the same from the first check to the last timing."""
    changed = changes()
    if confirm and changed:
        raise SystemExit("the confirmatory run needs a clean checkout: " + ", ".join(changed))
    rustc = subprocess.run(("rustc", "+1.85.1", "-vV"), capture_output=True, text=True,
                           check=True).stdout.strip()
    return dict(commit=git("rev-parse", "HEAD"), dirty=bool(changed), confirm=confirm,
                rustc=rustc, binary=sha256(binary.read_bytes()).hexdigest(),
                host=digest(identity()), system=read("/etc/os-release"),
                kernel=[platform.system(), platform.release(), platform.version(),
                        platform.machine()],
                python=platform.python_version(), processors=processors(), memory=memory())


def run(binary, mode, condition, seed):
    """Result of one process, or its error. A failure is a result as well."""
    args = [str(binary), mode, *map(str, condition), str(seed)]
    # No variable of the caller, such as allocator settings, reaches the process.
    done = subprocess.run(args, capture_output=True, text=True, env={})
    if done.returncode:
        return dict(error=done.stderr.strip()[-500:] or f"exit {done.returncode}")
    return json.loads(done.stdout)


def check(binary, condition, seed):
    return dict(audit=run(binary, "audit", condition, seed),
                memory={a: run(binary, "memory:" + a, condition, seed) for a in ARMS})


def measure(binary, condition, seed):
    """Totals of every arm, in a new random order for every repeat."""
    rng = Random(json.dumps([condition, seed]))
    runs = {name: [] for name in (*ARMS, "chance")}
    for _ in range(REPEATS):
        for name in rng.sample(sorted(runs), len(runs)):
            row = run(binary, name, condition, seed)
            runs[name].append({k: sum(v) if isinstance(v, list) else v for k, v in row.items()})
    return dict(runs=runs)


def resume(path, env):
    """Conditions already written by the same commit on the same machine."""
    if not path.exists():
        return set()
    text = path.read_text(encoding="utf8")
    whole = text[:text.rfind("\n") + 1]
    if whole != text:  # An interrupted write. Run that condition again.
        path.write_text(whole, encoding="utf8", newline="\n")
    rows = [json.loads(line) for line in whole.splitlines()]
    if any(r["environment"] != env for r in rows):
        raise SystemExit("output belongs to another run")
    return {(tuple(r["condition"]), r["seed"]) for r in rows}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("check", "time"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if args.confirm and args.output.resolve() != ROOT / OUTPUTS[args.phase]:
        parser.error("the confirmatory output is " + OUTPUTS[args.phase])
    binary = build()
    env = environment(binary, args.confirm)
    done = resume(args.output, env)
    seeds = CONFIRM_SEEDS if args.confirm else DEV_SEEDS
    todo = [(c, s) for s in seeds for c in CONDITIONS if (c, s) not in done]
    work, workers = (check, 4) if args.phase == "check" else (measure, 1)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(workers) as pool, args.output.open("a", encoding="utf8",
                                                               newline="\n") as out:
        for (condition, seed), row in zip(todo, pool.map(lambda t: work(binary, *t), todo)):
            if environment(binary, args.confirm) != env:
                raise SystemExit("the machine or the checkout changed during the run")
            row = dict(environment=env, condition=condition, seed=seed, **row)
            out.write(json.dumps(row, sort_keys=True) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
