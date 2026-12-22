"""Run and compare reference experiments from the repository root."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .reference import JOBS
from .verify_reproduction import REPRO, ROOT, verify


def run_job(job, folder, env):
    print(f"Running {job.name} -> {folder / job.output}", flush=True)
    with TemporaryDirectory(dir=folder) as directory:
        temp = Path(directory) / job.output
        with temp.open("wb") as output:
            subprocess.run(
                [sys.executable, "-m", job.module],
                cwd=ROOT,
                env=env,
                stdout=output,
                check=True,
            )
        temp.replace(folder / job.output)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "names", nargs="*", help="job names or 'all' (includes unit tests)"
    )
    parser.add_argument(
        "--list", action="store_true", help="show names, modules and baselines"
    )
    parser.add_argument(
        "--skip-timing",
        action="store_true",
        default=os.getenv("LOGISTREAM_SKIP_TIMING") == "1",
    )
    parser.add_argument("--run-id", help="write to a new directory under reproduced/")
    parser.add_argument(
        "--fail-fast", action="store_true", help="verify each explicitly named job before starting the next"
    )
    args = parser.parse_args(argv)
    if args.fail_fast and (args.list or args.names == ["all"]):
        parser.error("--fail-fast requires explicitly named jobs")
    if args.list:
        for job in JOBS:
            print(f"{job.name:24} {job.module}  {job.baseline or '(timing)'}")
        return

    full = args.names == ["all"]
    unknown = set(args.names) - {job.name for job in JOBS}
    if not full and (unknown or not args.names):
        parser.error("specify 'all' alone or job names from --list")
    jobs = [
        job
        for job in JOBS
        if (full or job.name in args.names) and (job.baseline or not args.skip_timing)
    ]
    if not jobs:
        parser.error("no jobs selected after excluding timing")

    folder = REPRO
    if args.run_id is not None:
        if (
            not args.run_id
            or args.run_id == ".."
            or Path(args.run_id).name != args.run_id
        ):
            parser.error("--run-id must be a single directory name")
        folder /= args.run_id
    try:
        folder.mkdir(parents=True, exist_ok=args.run_id is None)
    except FileExistsError:
        parser.error(f"output already exists: {folder}")
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", PYTHONIOENCODING="utf-8")
    for job in jobs:
        run_job(job, folder, env)
        if args.fail_fast:
            verify(job, folder)
    if full:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests",
                "-t",
                ".",
                "-v",
            ],
            cwd=ROOT,
            env=env,
            check=True,
        )
    if not args.fail_fast:
        for job in jobs:
            verify(job, folder)


if __name__ == "__main__":
    main()
