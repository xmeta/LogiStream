# External replication guide / 外部追試の手引き（#47）

LogiStream asks researchers outside the development team to re-run its
experiments and report the outcome, including mismatches. CI runs and
reviews by agents of the development team do **not** count as independent
replication. Until an external report with permission to cite it exists,
the third-party criterion of #47 stays BLOCKED.

開発主体から独立した方による追試を募集する。一致・不一致を問わず報告を
歓迎する。開発側の CI やサブエージェント査読は独立した追試に数えない。

## Scope

Only the public synthetic data in this repository is used. No network
access, GPU, paid compute or trained weights are needed. The smallest
target is the role-control replay (440 cells, about a few seconds to a
minute on one CPU core):

Before running the replay, choose and record the full commit SHA to reproduce,
and after cloning confirm that the checkout's HEAD matches it and the checkout is clean.

```bash
git clone https://github.com/xmeta/LogiStream && cd LogiStream
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt      # numpy==2.3.5
export OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1   # bash / zsh
python -m reproduction.platform_replay reproduced/mine
python -m reproduction.platform_replay --verify reproduced/mine
```

On Windows PowerShell, set the variables with
`$env:OPENBLAS_NUM_THREADS='1'; $env:VECLIB_MAXIMUM_THREADS='1'` instead of
`export`. Python 3.11 or newer is required (NumPy 2.3.5).

The checkout must be clean. The run fails on purpose if NumPy is not 2.3.5
or `OPENBLAS_NUM_THREADS` is not `1`; please report that too if you cannot
meet these conditions.

## Pass criteria (fixed before any run)

See [platform-replay.md](platform-replay.md): identical data hashes, all
1,320 correct counts and 40 minimum-interference assignments, and a maximum
absolute coefficient difference of at most 1e-10. Differences in the
serialized key/route tables are recorded, not failures. Bit-identical
outputs are not claimed.

## Reporting

Open an issue with the **External reproduction report** template and attach
`reproduced/mine/manifest.json`. The template asks you to confirm
independence and whether the maintainers may cite the report. Reports
without that permission are kept as issues but not used as evidence.

Larger experiments listed in `reproduction/run_all.sh` are also welcome;
please name the exact command and commit in the report.

Developer-side CI already re-ran this replay on 18 OS × CPU × Python
combinations; see [platform-replay.md](platform-replay.md). An external
report on hardware or software outside that list (for example other Linux
distributions, conda/MKL builds, or older CPUs) is especially useful.
