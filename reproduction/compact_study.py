"""Paired CPU evaluation of fixed-model output projections."""
import json
from pathlib import Path
import platform
import sys
from time import perf_counter_ns

import numpy as np
import torch

from logistream.experiments.compact import CompactRecall
from logistream.experiments.learning import STRATA, episodes, retrieve, train
from reproduction.learning_pilot import SEEDS, git

CONDITIONS = (*STRATA, "128", "512", "overwrite")


def data(seed, name, batch=128):
    if name in STRATA:
        return episodes(seed, name, batch)
    rng = torch.Generator().manual_seed(seed)
    n = 512 if name == "overwrite" else int(name)
    ids = torch.randint(16, (batch, n), generator=rng)
    if name == "overwrite":
        ids = ids[:, :1].expand(-1, n)
    query = ids.gather(1, torch.randint(n, (batch, 1), generator=rng))
    values = torch.randint(8, ids.shape, generator=rng)
    ids = torch.cat((ids, query), dim=1)
    values = torch.cat((values, torch.full_like(query, 8)), dim=1)
    return ids, values, retrieve(ids, values, "exact")


def size(tensors):
    return sum(x.numel() * x.element_size() for x in tensors)


@torch.no_grad()
def measure(model, seed):
    models = {"original": model}
    meta = {"original": dict(state=2048, retained=size(model.parameters()))}
    for name in ("left", "gram"):
        start = perf_counter_ns()
        candidate = CompactRecall(model, gram=name == "gram")
        elapsed = perf_counter_ns() - start
        meta[name] = dict(state=size([candidate.initial(1)]),
                          retained=size(candidate.buffers()), build_ns=elapsed)
        models[name] = candidate
    scores, timings = {}, {}
    for i, condition in enumerate(CONDITIONS):
        ids, values, y = data(700000 + 10 * seed + i, condition)
        reference = model(ids, values)
        if not reference.isfinite().all():
            raise ArithmeticError("nonfinite reference")
        row = {"exact_correct": int((retrieve(ids, values, "exact") == y).sum())}
        for name, candidate in models.items():
            logits = candidate(ids, values)
            pred = logits.argmax(-1)
            row[name] = dict(correct=int((pred == y).sum()),
                             changed=int((pred != reference.argmax(-1)).sum()),
                             error=(reference - logits).abs().max().item())
        scores[condition] = row
    for batch in (1, 128):
        for condition in ("iid", "128"):
            i = CONDITIONS.index(condition)
            ids, values, _ = data(700000 + 10 * seed + i, condition, batch)
            times = {k: [] for k in models}
            order = list(models)
            for rep in range(12):
                for name in order:
                    start = perf_counter_ns()
                    models[name](ids, values)
                    elapsed = perf_counter_ns() - start
                    if rep:
                        times[name].append(elapsed)
                order = order[1:] + order[:1]
            timings[f"{batch}-{condition}"] = times
    return dict(meta=meta, scores=scores, timings=timings)


def main(path):
    if git("status", "--porcelain"):
        raise ValueError("clean checkout required")
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    archive = Path("results/pilot-v1/role.jsonl")
    hashes = {r["seed"]: r["weights"] for r in map(json.loads, archive.read_bytes().splitlines())
              if not r["lm"]}
    with path.open("x", encoding="utf-8") as f:
        for seed in SEEDS:
            model, stats = train("role", seed, False)
            if stats["weights"] != hashes[seed]:
                raise ValueError("archive weight mismatch")
            row = measure(model, seed)
            row.update(seed=seed, weights=stats["weights"], torch=torch.__version__,
                       head=git("rev-parse", "HEAD"), cpu=platform.processor(),
                       numpy=np.__version__, python=platform.python_version())
            print(json.dumps(row, allow_nan=False), file=f, flush=True)
            print(seed, {k: max(s[k]["error"] for s in row["scores"].values())
                         for k in ("left", "gram")}, flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
