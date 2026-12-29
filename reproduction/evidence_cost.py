"""Run the arms of docs/evidence-cost-protocol.md (#74 stage 3b).

Each run of the Rust example `evidence_cost` is a process of its own. Checks
(answers and memory) may run in parallel; timed runs never do. The confirmatory
seeds need --confirm, a clean checkout and are run once.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import product
import json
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


def git(*args):
    return subprocess.run(("git", *args), capture_output=True, text=True, check=True).stdout.strip()


def processor():
    lines = Path("/proc/cpuinfo").read_text(encoding="utf8").splitlines()
    return next((x.split(":")[1].strip() for x in lines if x.startswith("model name")), "unknown")


def environment(confirm):
    dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    if confirm and dirty:
        raise SystemExit("the confirmatory run needs a clean checkout")
    rustc = subprocess.run(("rustc", "+1.85.1", "--version"), capture_output=True, text=True,
                           check=True).stdout.strip()
    return dict(commit=git("rev-parse", "HEAD"), dirty=dirty, confirm=confirm, rustc=rustc,
                system=platform.system(), machine=platform.machine(), processor=processor())


def build():
    subprocess.run((*CARGO, "build", "--release", "--locked", "--offline", "--example",
                    "evidence_cost"), cwd=CRATE, check=True)
    return CRATE / "target" / "release" / "examples" / "evidence_cost"


def run(binary, mode, condition, seed):
    """Result of one process, or its error. A failure is a result as well."""
    args = [str(binary), mode, *map(str, condition), str(seed)]
    done = subprocess.run(args, capture_output=True, text=True)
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
    env = environment(args.confirm)
    done = resume(args.output, env)
    binary = build()
    seeds = CONFIRM_SEEDS if args.confirm else DEV_SEEDS
    todo = [(c, s) for s in seeds for c in CONDITIONS if (c, s) not in done]
    work, workers = (check, 4) if args.phase == "check" else (measure, 1)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(workers) as pool, args.output.open("a", encoding="utf8",
                                                               newline="\n") as out:
        for (condition, seed), row in zip(todo, pool.map(lambda t: work(binary, *t), todo)):
            row = dict(environment=env, condition=condition, seed=seed, **row)
            out.write(json.dumps(row, sort_keys=True) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
