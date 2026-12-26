"""Exact toy forward-transfer arithmetic for 1..4 supplied tasks.

Inputs must describe the same ordered tasks, identical evaluation conditions,
and the scores immediately before each task's training and before any training.
These are unverified input assumptions; no training or evaluation is run.
"""
from fractions import Fraction as F


def forward_transfer_prior(baseline, pre_scores):
    """Return prior-task FWT differences and their mean.

    baseline includes all T tasks; pre_scores has T-1 entries for tasks 2..T.
    The first task's baseline is validated, but excluded from FWT.
    Only exact int or Fraction scores in [0,1] are accepted.
    """
    if type(baseline) not in (list, tuple) or not 1 <= len(baseline) <= 4:
        raise ValueError("1..4 baseline scores required")
    if type(pre_scores) not in (list, tuple) or len(pre_scores) != len(baseline)-1:
        raise ValueError("one pre-training score required for each task after the first")
    for values in (baseline, pre_scores):
        if any(type(v) not in (int, F) or not 0 <= v <= 1 for v in values):
            raise ValueError("expected exact rational score in [0,1]")
    differences = tuple(F(p)-F(b) for p,b in zip(pre_scores, baseline[1:]))
    return dict(differences=differences,
                fwt_prior=sum(differences)/len(differences) if differences else None)
