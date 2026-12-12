"""CPU pilot for docs/pilot-v1.md. PyTorch is optional outside this experiment."""
import hashlib
import math
import time
from collections import Counter, OrderedDict

import torch
from torch import nn
from torch.nn import functional as F

MODELS = ("role", "shared", "gated", "shuffle", "transformer")
STRATA = ("iid", "held", "swap", "random", "long")
TRAIN = (b"The old ferry crossed the river. A small boat waited at the pier. "
         b"The captain carried a red lamp. Rain fell on the empty deck. ")
TEST = (b"The last train left the station. A young woman stood by the gate. "
        b"The driver held a green flag. Snow covered the quiet tracks. ")


def episodes(seed, split, batch=128):
    rng = torch.Generator().manual_seed(seed)
    length = 32 if split == "long" else 8
    ids = torch.randint(15, (batch, length), generator=rng)
    if split == "held":
        ids[torch.arange(batch), torch.randint(length, (batch,), generator=rng)] = 15
    if split == "swap":
        ids ^= 8
    values = torch.randint(8, ids.shape, generator=rng)
    query = ids.gather(1, torch.randint(length, (batch, 1), generator=rng))
    if split == "held":
        query.fill_(15)
    last = ((ids == query) * torch.arange(length)).amax(1)
    label = values[torch.arange(batch), last]
    if split == "random":
        label = torch.randint(8, label.shape, generator=rng)
    # 8 is a query marker, never a write value.
    return (torch.cat((ids, query), 1),
            torch.cat((values, torch.full_like(query, 8)), 1), label)


class Sequence(nn.Module):
    def __init__(self, kind, lm=False):
        super().__init__()
        self.kind = kind
        self.lm = lm
        self.token = nn.Embedding(256 if lm else 8, 16)
        self.role = nn.Embedding(2, 16)
        if not lm:
            self.value = nn.Embedding(9, 16)
        if kind == "transformer":
            self.block = nn.TransformerEncoderLayer(16, 2, 32, dropout=0, batch_first=True)
            self.register_buffer("pos", torch.sin(torch.arange(256)[:, None]
                                 / 10000 ** (torch.arange(16) / 16)))
        else:
            self.key = nn.Linear(16, 16)
            self.payload = nn.Linear(16, 16)
            self.beta = nn.Linear(16, 1)
            if kind == "gated":
                self.conv = nn.Conv1d(16, 16, 3, groups=16)
                self.decay = nn.Linear(16, 1)
        self.out = nn.Linear(16, 256 if lm else 8)

    def features(self, ids, values=None):
        roles = ids // (128 if self.lm else 8)
        key = self.token(ids if self.lm else ids % 8)
        x = key + self.role(roles)
        if not self.lm:
            x = x + self.value(values)
        b, n, _ = x.shape
        if self.kind == "transformer":
            mask = torch.ones(n, n, dtype=torch.bool).triu(1)
            return self.block(x + self.pos[:n], src_mask=mask)
        if self.kind == "gated":
            x = x + self.conv(F.pad(x.transpose(1, 2), (2, 0))).transpose(1, 2)
        banks = 2 if self.kind in ("role", "shuffle") else 1
        addresses = key if banks == 2 else key + self.role(roles)
        k = F.normalize(self.key(addresses), dim=-1)
        v, beta = self.payload(x), self.beta(x).sigmoid()
        state = x.new_zeros(b, banks, 16, 16)
        rows = torch.arange(b)
        outputs = []
        for t in range(n):
            r = roles[:, t] if banks == 2 else torch.zeros(b, dtype=torch.long)
            q = k[:, t, :, None]
            if not self.lm and t == n - 1:
                outputs.append((state[rows, r] @ q).squeeze(-1))
                break
            if self.kind == "shuffle":
                r = r ^ torch.randint(2, (b,))
            if self.kind == "gated":
                state = state * self.decay(x[:, t]).sigmoid()[:, None, None, :]
            err = v[:, t] - (state[rows, r] @ q).squeeze(-1)
            update = (beta[:, t] * err).unsqueeze(-1) @ q.transpose(1, 2)
            state = state + F.one_hot(r, banks)[:, :, None, None] * update[:, None]
            outputs.append((state[rows, r] @ q).squeeze(-1))
        return torch.stack(outputs, 1)

    def forward(self, ids, values=None):
        h = self.features(ids, values)
        return self.out(h if self.lm else h[:, -1])


def sentence(data, length, offsets):
    raw = torch.tensor(list(data))
    return raw[(offsets[:, None] + torch.arange(length + 1)) % len(raw)]


def train(kind, seed, lm):
    torch.manual_seed(seed)
    model = Sequence(kind, lm)
    opt = torch.optim.Adam(model.parameters(), lr=.003)
    curve = []
    digest = hashlib.sha256()
    start = time.perf_counter()
    for step in range(30 if lm else 100):
        data_seed = seed * 1000 + step
        if lm:
            offsets = torch.randint(len(TRAIN), (8,), generator=torch.Generator().manual_seed(data_seed))
            data = sentence(TRAIN, 32, offsets)
            logits, y = model(data[:, :-1]).flatten(0, 1), data[:, 1:].flatten()
            digest.update(data.numpy().tobytes())
        else:
            ids, values, y = episodes(data_seed, "train", 32)
            logits = model(ids, values)
            for a in (ids, values, y):
                digest.update(a.numpy().tobytes())
        loss = F.cross_entropy(logits, y)
        if not loss.isfinite():
            raise ArithmeticError("nonfinite training loss")
        curve.append(loss.item())
        opt.zero_grad()
        loss.backward()
        opt.step()
    elapsed = time.perf_counter() - start
    weights = hashlib.sha256()
    for p in model.parameters():
        if not p.isfinite().all():
            raise ArithmeticError("nonfinite weights")
        weights.update(p.detach().numpy().tobytes())
    return model.eval(), dict(seconds=elapsed, curve=curve, weights=weights.hexdigest(),
                              data=digest.hexdigest(), parameters=sum(p.numel() for p in model.parameters()))


def retrieve(ids, values, policy):
    predictions = []
    for keys, vals in zip(ids.tolist(), values.tolist()):
        slots, counts = OrderedDict(), Counter()
        for k, v in zip(keys[:-1], vals[:-1]):
            counts[k] += 1
            if k in slots:
                if policy == "novelty" and slots[k] == v:
                    continue
                del slots[k]
            slots[k] = v
            if policy != "exact" and len(slots) > 4:
                victim = min(slots, key=counts.get) if policy == "frequency" else next(iter(slots))
                del slots[victim]
        predictions.append(slots.get(keys[-1], -1))
    return torch.tensor(predictions)


@torch.no_grad()
def evaluate(model, seed):
    results = {}
    for i, name in enumerate(STRATA):
        ids, values, y = episodes(100000 + seed * 10 + i, name)
        start = time.perf_counter()
        h = model.features(ids, values)
        logits = model.out(h[:, -1])
        pred = logits.argmax(1)
        row = dict(correct=int((pred == y).sum()), seconds=time.perf_counter() - start)
        if model.kind == "role":
            start = time.perf_counter()
            # One gradient step per episode on the observed write readouts.
            residual = F.one_hot(values[:, :-1], 8) - model.out(h[:, :-1]).softmax(-1)
            delta = residual.transpose(1, 2) @ h[:, :-1] / residual.size(1)
            adapted = (logits + .1 * (delta @ h[:, -1, :, None]).squeeze(-1)).argmax(1)
            row.update(adapted=int((adapted == y).sum()), adapt_s=time.perf_counter() - start)
            for policy in ("exact", "lru", "frequency", "novelty"):
                start = time.perf_counter()
                slot = retrieve(ids, values, policy)
                row[policy] = dict(hits=int((slot >= 0).sum()), seconds=time.perf_counter() - start,
                                   base=int((torch.where(slot >= 0, slot, pred) == y).sum()),
                                   adapted=int((torch.where(slot >= 0, slot, adapted) == y).sum()))
        results[name] = row
    return results


@torch.no_grad()
def language(model):
    results = {}
    for length in (32, 128):
        data = sentence(TEST, length, torch.arange(8) * 13)
        start = time.perf_counter()
        logits = model(data[:, :-1])
        prefill = time.perf_counter() - start
        start = time.perf_counter()
        model(torch.cat((data[:, :-1], logits[:, -1].argmax(1, keepdim=True)), 1))
        decode = time.perf_counter() - start
        loss = F.cross_entropy(logits.flatten(0, 1), data[:, 1:].flatten()).item()
        results[str(length)] = dict(bpb=loss / math.log(2), perplexity=math.exp(loss),
                                    prefill_s=prefill, recompute_s=decode)
    return results
