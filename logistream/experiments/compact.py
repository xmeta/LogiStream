"""Inference-only projections for the frozen CPU role-recall model."""

import torch
from torch import nn
from torch.nn import functional as F


class CompactRecall(nn.Module):
    """Compile a snapshot of the fixed role model. Recompile after training.

    Keep W S or W S K^T per role. K contains all normalized token keys.
    The latter stores the pre-bias readout for every potential query.
    """

    @torch.no_grad()
    def __init__(self, model, *, gram=True):
        super().__init__()
        if model.kind != "role" or model.lm or model.training:
            raise ValueError("requires a frozen role recall model in eval mode")
        if any(p.device.type != "cpu" or p.dtype != torch.float32 or not p.isfinite().all()
               for p in model.parameters()):
            raise ValueError("requires finite CPU float32 weights")
        self.gram = gram
        keys = F.normalize(model.key(model.token.weight), dim=-1)
        address = model.token.weight.repeat(2, 1) + model.role.weight.repeat_interleave(8, 0)
        values = model.value.weight[:8]
        # Factor the projected payload into 16 address and 8 value vectors.
        # The final classification bias must be added only after reading.
        self.register_buffer("keys", keys @ keys.T if gram else keys)
        self.register_buffer("base", F.linear(model.payload(address), model.out.weight))
        self.register_buffer("value", F.linear(F.linear(values, model.payload.weight), model.out.weight))
        self.register_buffer("gate", model.beta(address[:, None] + values).sigmoid())
        self.register_buffer("bias", model.out.bias.detach().clone())
        if not all(x.isfinite().all() for x in self.buffers()):
            raise ValueError("nonfinite compiled table")

    def initial(self, batch):
        return self.keys.new_zeros(batch, 2, 8, self.keys.size(1))

    @torch.no_grad()
    def predict(self, ids, values):
        """Return labels 0..7 or -1 (unwritten or ambiguous). No correctness guarantee."""
        logits = self(ids, values)
        top, labels = logits.topk(2, dim=1)
        written = (ids[:, :-1] == ids[:, -1:]).any(dim=1)
        # A discrepancy of epsilon per logit can move a pair by 2 epsilon.
        # 1e-4 is the study tolerance, not a certified error bound.
        accept = written & (top[:, 0] - top[:, 1] > 2e-4)
        return labels[:, 0].masked_fill(~accept, -1)

    @torch.no_grad()
    def all_queries(self, ids, values):
        """Consume a single write stream once, then read all 16 addresses."""
        if not self.gram or len(ids) != len(values):
            raise ValueError("requires Gram projection and aligned writes")
        state = self.initial(1)[0]
        for addr, val in zip(ids, values):
            if type(addr) is not int or not 0 <= addr < 16 or type(val) is not int or not 0 <= val < 8:
                raise ValueError("invalid write")
            role, token = divmod(addr, 8)
            bank = state[role]
            err = self.base[addr] + self.value[val] - bank[:, token]
            bank.add_(torch.outer(self.gate[addr, val] * err, self.keys[token]))
        logits = state.transpose(1, 2).reshape(16, 8) + self.bias
        if not logits.isfinite().all():
            raise ArithmeticError("nonfinite readout")
        return logits

    @torch.no_grad()
    def forward(self, ids, values):
        if (ids.shape != values.shape or ids.ndim != 2 or min(ids.shape) < 1 or
                any(x.dtype != torch.long or x.device.type != "cpu" for x in (ids, values)) or
                not ((ids >= 0) & (ids < 16)).all() or not (values[:, -1] == 8).all() or
                not ((values[:, :-1] >= 0) & (values[:, :-1] < 8)).all()):
            raise ValueError("expected valid writes followed by one query")
        state = self.initial(len(ids))
        rows = torch.arange(len(ids))
        roles, tokens = ids // 8, ids % 8
        for t in range(ids.size(1)):
            role, token = roles[:, t], tokens[:, t]
            if self.gram:
                read = state[rows, role, :, token]
            else:
                read = (state[rows, role] @ self.keys[token, :, None]).squeeze(-1)
            if t == ids.size(1) - 1:
                logits = read + self.bias
                if not logits.isfinite().all():
                    raise ArithmeticError("nonfinite readout")
                return logits
            addr, val = ids[:, t], values[:, t]
            err = self.base[addr] + self.value[val] - read
            step = self.gate[addr, val] * err
            state[rows, role] += step[:, :, None] * self.keys[token, None, :]
