"""Closed-world candidate generation for a controlled two-person language."""
from dataclasses import dataclass
import re

import numpy as np


def fields(text):
    a, p, b, q, v = text.split(" ")
    return (int(a[1:]), int(b[1:]), "がをに".index(p), "がをに".index(q),
            ("支援した", "支援しなかった", "支援された", "支援されなかった").index(v))


def encode(texts):
    cols = np.array([fields(t) for t in texts])
    inputs = np.zeros((len(cols), 74))
    inputs[np.arange(len(cols))[:, None], cols + [0, 32, 64, 67, 70]] = 1
    return inputs, cols[:, :2]


def fit(rows, method, seed):
    inputs, ids = encode([row[2] for row in rows])
    index = np.arange(len(rows))
    targets = np.array([row[3] for row in rows])
    actor = (ids[:, 1] == targets[:, 0]).astype(int)
    if method == "scramble":
        actor ^= np.random.default_rng(11502).integers(2, size=len(rows))
    columns = np.broadcast_to([0, 1], ids.shape) if method == "position" else ids
    rng = np.random.default_rng(seed)
    weights = [rng.standard_normal((74, 64)) / np.sqrt(74), np.zeros(64),
               rng.standard_normal((64, 34)) / 8, np.zeros(34)]
    m, v = [[np.zeros_like(w) for w in weights] for _ in range(2)]
    w, b, u, c = weights
    for step in range(1, 161):
        hidden = np.tanh(inputs @ w + b)
        scores = hidden @ u + c
        grad = np.zeros_like(scores)
        for cols, label in ((columns, actor), (np.broadcast_to([32, 33], ids.shape), targets[:, 2])):
            logits = scores[index[:, None], cols]
            probs = np.exp(logits - logits.max(axis=1, keepdims=True))
            probs /= probs.sum(axis=1, keepdims=True)
            probs[index, label] -= 1
            grad[index[:, None], cols] = probs / len(rows)
        dh = (grad @ u.T) * (1 - hidden ** 2)
        for j, g in enumerate((inputs.T @ dh, dh.sum(0), hidden.T @ grad, grad.sum(0))):
            m[j] = 0.9 * m[j] + 0.1 * g
            v[j] = 0.999 * v[j] + 0.001 * g ** 2
            weights[j] -= 0.01 * (m[j] / (1 - 0.9 ** step)) / (
                np.sqrt(v[j] / (1 - 0.999 ** step)) + 1e-8)
    if not all(np.isfinite(x).all() for x in weights):
        raise ArithmeticError("non-finite model")
    return weights


def predict(text, method, weights):
    if method == "rule":
        return parse(text)
    inputs, ids = encode([text])
    w, b, u, c = weights
    scores = (np.tanh(inputs @ w + b) @ u + c)[0]
    x, y = map(int, ids[0])
    a, d = (0, 1) if method == "position" else (x, y)
    if scores[d] > scores[a]:
        x, y = y, x
    return x, y, int(scores[33] > scores[32])


# Independent of the generator and learned feature extractor.
_FRAME = re.compile(r"u(0|[1-9][0-9]?) ([がにを]) u(0|[1-9][0-9]?) ([がにを]) 支援(し|され)(た|なかった)")


def parse(text):
    match = _FRAME.fullmatch(text)
    if not match:
        return None
    a, p, b, q, voice, ending = match.groups()
    x, y = int(a), int(b)
    if max(x, y) >= 32 or x == y:
        return None
    subject, other = ("が", "を") if voice == "し" else ("に", "が")
    if (p, q) == (other, subject):
        x, y = y, x
    elif (p, q) != (subject, other):
        return None
    return x, y, int(ending != "た")


@dataclass(frozen=True)
class Receipt:
    text: str
    version: int
    fact: tuple
    source: int


def check(live, version, text, receipt):
    # The caller supplies the trusted current dictionary and version.
    return (type(receipt) is Receipt and receipt.text == text
            and type(receipt.version) is int and receipt.version == version
            and type(receipt.source) is int and type(receipt.fact) is tuple
            and all(type(i) is int for i in receipt.fact)
            and parse(text) == receipt.fact and live.get(receipt.fact) == receipt.source)


def answer(live, version, text, method, weights):
    candidate = predict(text, method, weights)
    source = live.get(candidate)
    if source is None:
        return candidate, None
    receipt = Receipt(text, version, candidate, source)
    return candidate, receipt if check(live, version, text, receipt) else None
