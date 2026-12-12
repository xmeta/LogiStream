"""Matched routing interventions on a fixed synthetic delta recurrence."""
from hashlib import sha256
from time import perf_counter_ns

import numpy as np

SPLITS = ("train", "iid", "held", "long")
ROUTES = ("role", "entity", "balanced", "flip", "common", "circle")
KEYS = ("independent", "correlated")


def digest(*arrays):
    h = sha256()
    for arr in arrays:
        h.update(arr.astype(arr.dtype.newbyteorder("<"), copy=False).tobytes())
    return h.hexdigest()


def episodes(seed, split):
    rng = np.random.default_rng([seed, SPLITS.index(split)])
    n = 1024 if split == "train" else 512
    length = 32 if split == "long" else 8
    ids = rng.integers(15, size=(n, length), dtype=np.int64)
    values = rng.integers(8, size=ids.shape, dtype=np.int64)
    pos = rng.integers(length, size=n)
    if split == "held":
        ids[np.arange(n), pos] = 15
    query = ids[np.arange(n), pos]
    last = np.where(ids == query[:, None], np.arange(length), -1).max(axis=1)
    labels = values[np.arange(n), last]
    return ids, values, query, labels


def inputs(seed):
    splits = {s: episodes(seed, s) for s in SPLITS}
    seen = set()
    for ids, values, query, _ in splits.values():
        cases = {row.tobytes() for row in np.column_stack((ids, values, query))}
        if seen.intersection(cases) or len(cases) != len(ids):
            raise ValueError("duplicate episode")
        seen.update(cases)
    return splits


def designs(seed):
    rng = np.random.default_rng([seed, 4])
    z = rng.standard_normal((16, 8))
    correlated = z + 2 * np.tile(rng.standard_normal((8, 8)), (2, 1))
    keys = {k: a / np.linalg.norm(a, axis=1, keepdims=True)
            for k, a in zip(KEYS, (z, correlated))}
    role = np.arange(16) // 8
    flip = np.tile(rng.permutation(np.arange(8) % 2), 2)
    angle = rng.uniform(0, 2*np.pi, 16)
    routes = dict(role=np.eye(2)[role], entity=np.eye(2)[np.arange(16) % 2],
                  balanced=np.eye(2)[rng.permutation(role)], flip=np.eye(2)[role ^ flip],
                  common=np.full((16, 2), 2**-.5), circle=np.column_stack((np.cos(angle), np.sin(angle))))
    return keys, routes


def recall(keys, routes, batch):
    ids, values, query, _ = batch
    state = np.zeros((len(ids), 8, 16))
    one_hot = np.eye(8)
    for t in range(ids.shape[1]):
        addr = ids[:, t]
        key = (routes[addr, :, None] * keys[addr, None, :]).reshape(-1, 16, 1)
        err = one_hot[values[:, t]] - (state @ key)[:, :, 0]
        state += err[:, :, None] * key.transpose(0, 2, 1)
    q = (routes[query, :, None] * keys[query, None, :]).reshape(-1, 16, 1)
    return (state @ q)[:, :, 0]


def fit(keys, routes, train):
    x = recall(keys, routes, train)
    y = np.eye(8)[train[-1]]
    return np.linalg.solve(x.T @ x + .01*np.eye(8), x.T @ y)


def run_seed(seed):
    batches = inputs(seed)
    keys, routes = designs(seed)
    rows = []
    for condition, table in keys.items():
        for name, routing in routes.items():
            start = perf_counter_ns()
            weights = fit(table, routing, batches["train"])
            training = perf_counter_ns() - start
            counts = {}
            start = perf_counter_ns()
            for split in SPLITS[1:]:
                scores = recall(table, routing, batches[split]) @ weights
                if not np.isfinite(scores).all():
                    raise ArithmeticError("nonfinite output")
                counts[split] = int((scores.argmax(axis=1) == batches[split][-1]).sum())
            elapsed = perf_counter_ns() - start
            rows.append(dict(condition=condition, route=name, correct=counts,
                             weights=weights.tolist(), train_ns=training, test_ns=elapsed))
    return dict(seed=seed, data={k: digest(*v) for k, v in batches.items()},
                keys={k: digest(v) for k, v in keys.items()},
                routes={k: digest(v) for k, v in routes.items()}, rows=rows)
