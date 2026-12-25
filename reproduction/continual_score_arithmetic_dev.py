"""Exact tiny arithmetic example for a fully observed lower-triangular score table.

All rows must describe the same tasks under identical comparison conditions;
that is an input assumption, not a checked identity or evaluation claim.
No training, performance, evaluation, or model adoption decision.
"""
from fractions import Fraction as F


def summarize_scores(rows):
    """Summarize sequential task scores (all prior tasks present in each row).

    Row t contains scores for tasks 0..t. Each score is an exact nonnegative
    int or Fraction at most one. Only 1..4 tasks are supported in this toy.
    BWT over previous tasks and over all tasks (including final self-difference)
    have distinct names; the previous-task mean is undefined for one task.
    Final averages and worst score include all tasks; forgetting mean and max
    likewise include all tasks (the final task has zero forgetting).
    """
    if type(rows) not in (list,tuple) or not 1 <= len(rows) <= 4:
        raise ValueError("1..4 complete score rows required")
    data = []
    for t,row in enumerate(rows):
        if type(row) not in (list,tuple) or len(row) != t+1:
            raise ValueError("expected complete lower triangle")
        if any(type(v) not in (int,F) or not 0 <= v <= 1 for v in row):
            raise ValueError("expected exact rational score in [0,1]")
        data.append(tuple(F(v) for v in row))
    final = data[-1]
    n = len(data)
    changes = tuple(final[i]-data[i][i] for i in range(n))
    forgetting = tuple(max(data[s][i] for s in range(i,n))-final[i] for i in range(n))
    return dict(final_average=sum(final)/n, final_worst=min(final),
                bwt_previous=sum(changes[:-1])/(n-1) if n>1 else None,
                bwt_all=sum(changes)/n,
                forgetting=forgetting, mean_forgetting_all=sum(forgetting)/n,
                max_forgetting=max(forgetting))
