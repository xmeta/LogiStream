"""Continue the #505 confirmatory run on its recorded commit (#578).

The unmodified measuring code of that commit runs on an exact copy of its tree,
so a resumed cell is measured by the same code as the cells already written.
Only the environment check differs: the kernel release may have changed, every
other recorded field must match. Written cells are never measured again.

    python -m reproduction.unified_audit_resume COMMIT GRAPH OUTPUT [--memory]
"""
import argparse
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import tempfile


def git(*args):
    return subprocess.run(("git", *args), capture_output=True, text=True,
                          check=True).stdout.strip()


def environment(commit):
    """The keys and order of unified_audit.environment at a clean confirmatory run."""
    return dict(commit=commit, dirty=False, confirm=True,
                python=sys.version.split()[0], platform=platform.platform())


def cells(graph, memory):
    """The cells the runner plans for graph in this mode, in its order."""
    from reproduction.unified_audit import plan
    planned = plan(graph, True)
    if memory and graph != "synthetic":
        planned = [(k, s, b) for k, s, b in planned if k == "mixed" and s == planned[0][1]]
    return planned


def written(output, env, graph, memory):
    """Cells already in output. Drops a half-written last line, as the runner does.

    Every row must belong to this run, this graph and this mode, name a planned
    cell and appear once, or nothing is measured.
    """
    from reproduction.unified_audit_decision import same_run
    done = set()
    if not output.exists():
        return done
    text = output.read_text(encoding="utf8")
    whole = text[:text.rfind("\n") + 1]
    rows = [json.loads(line) for line in whole.splitlines()]
    planned = set(cells(graph, memory))
    for row in rows:
        if not same_run(row["environment"], env):
            raise SystemExit("output belongs to another run")
        if row["graph"] != graph:
            raise SystemExit("output belongs to another graph")
        if ("memory" in row, "configs" in row) != (memory, not memory):
            raise SystemExit("output belongs to another mode")
        cell = (row["kind"], row["seed"], row["budget"])
        if cell not in planned:
            raise SystemExit("output has an unplanned cell")
        if cell in done:
            raise SystemExit("output has a cell twice")
        done.add(cell)
    if whole != text:  # Only after every whole row has been checked.
        output.write_text(whole, encoding="utf8", newline="\n")
    return done


def drive(graph, output, memory, env):
    """The loop of unified_audit.main at that commit, without its environment check.

    The caller has already checked every written row against env.
    """
    import reproduction.unified_audit as study
    done = set()
    if output.exists():
        done = {(r["kind"], r["seed"], r["budget"])
                for r in map(json.loads, output.read_text(encoding="utf8").splitlines())}
    cells = study.plan(graph, True)
    if memory and graph != "synthetic":
        cells = [(k, s, b) for k, s, b in cells if k == "mixed" and s == cells[0][1]]
    for kind, seed, budget in cells:
        if (kind, seed, budget) in done:
            continue
        history, work = study.inputs(graph, kind, seed, True)
        row = dict(environment=env, graph=graph, kind=kind, seed=seed, budget=budget,
                   records=len(history),
                   withdrawals=sum(f is None for _, _, u, _ in work[1:] for _, f in u),
                   positives=sum(bool(a.path) for *_, claims in work for _, a in claims))
        if memory:
            row["memory"] = study.memory(history, work, budget)
        else:
            row["configs"] = study.measure(history, work, budget,
                                           f"{graph}/{kind}/{seed}/{budget}")
        with output.open("a", encoding="utf8", newline="\n") as f:
            f.write(json.dumps(row) + "\n")
        print(graph, kind, seed, budget, flush=True)


def main():
    if sys.argv[1:2] == ["--drive"]:
        # Started by main below in a copy of the recorded tree.
        sys.path[0] = os.getcwd()
        graph, output, memory, env = sys.argv[2:]
        drive(graph, Path(output), memory == "1", json.loads(env))
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("commit")
    parser.add_argument("graph")
    parser.add_argument("output", type=Path)
    parser.add_argument("--memory", action="store_true")
    args = parser.parse_args()
    from reproduction.unseen_ontologies import SOURCES
    if args.graph != "synthetic" and args.graph not in SOURCES:
        parser.error("unknown graph for this mode")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise SystemExit("resuming needs a clean checkout")
    commit = git("rev-parse", "--verify", args.commit + "^{commit}")
    env = environment(commit)
    output = args.output.resolve()
    written(output, env, args.graph, args.memory)  # Refuse before anything is measured.
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        tree = Path(directory)
        archive = subprocess.run(("git", "archive", commit), stdout=subprocess.PIPE,
                                 check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tree, filter="data")
        cache = Path("reproduced").resolve()
        cache.mkdir(exist_ok=True)
        (tree / "reproduced").symlink_to(cache)  # Pinned inputs, checked by SHA-256.
        subprocess.run((sys.executable, str(Path(__file__).resolve()), "--drive",
                        args.graph, str(output), "1" if args.memory else "0",
                        json.dumps(env)), cwd=tree, check=True)


if __name__ == "__main__":
    main()
