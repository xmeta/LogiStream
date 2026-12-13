"""Shared feature banks and analytic costs for selective routing."""

from itertools import product
import numpy as np

LEVELS = (4, 4, 8, 2)
V = 8
NTRAIN = 64
NVAL = 32
T = np.array(list(product(*(range(n) for n in LEVELS))))
MODES = ("add", "schema", "other", "wide")
PAIRS = {
    "add": (),
    "schema": ((0, 1), (2, 3)),
    "other": ((0, 2),),
    "wide": tuple((a, b) for a in range(4) for b in range(a + 1, 4)),
}


def features(mode):
    blocks = [np.eye(n)[T[:, j]] for j, n in enumerate(LEVELS)]
    for a, b in PAIRS[mode]:
        blocks.append(np.eye(LEVELS[a] * LEVELS[b])[T[:, a] * LEVELS[b] + T[:, b]])
    return np.concatenate(blocks, axis=1)


X = {m: features(m) for m in MODES}
D = {m: x.shape[1] for m, x in X.items()}
# Count dense matrix product and solve work in multiply-like units; no hardware claim.
C = {
    m: NTRAIN * d * d + NTRAIN * d * V + d * d * V + d**3 / 3 + NVAL * d * V
    for m, d in D.items()
}
