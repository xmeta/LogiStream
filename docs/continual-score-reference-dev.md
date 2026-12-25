# Continual-score arithmetic reference (#102)

Two separate reference functions compute exact small-table summaries. They
do not train a model or run an evaluation. Their inputs must describe the
same ordered tasks, identical evaluation conditions and complete observations.
The functions do not establish that these assumptions hold.

## After-training scores

In `reproduction.continual_score_arithmetic_dev`,
`summarize_scores(rows)` takes a complete lower triangle for 1..4 tasks.
Row t (zero-based) contains t+1 scores for tasks 0 through t after training
task t. All scores must be exact int or Fraction values in [0,1], not
bool or float; rows and the outer table must be lists or tuples.

For T tasks let A[t,i] be the score in row t, column i, here using indices
1..T. The returned fields are:

- `final_average`: mean of all T final-row scores; `final_worst`: minimum.
- `bwt_previous`: mean of A[T,i]-A[i,i] over i=1..T-1, None if T=1.
- `bwt_all`: mean of the same differences over i=1..T, including the
  final task's zero self-difference.
- `forgetting`: tuple of max(A[s,i] for s=i..T)-A[T,i] for all T tasks.
- `mean_forgetting_all`: mean over all T tasks, including the final
  task's zero forgetting; `max_forgetting`: maximum of that tuple.

## Before-training scores

In `reproduction.forward_transfer_arithmetic_dev`,
`forward_transfer_prior(baseline, pre_scores)` takes a baseline of length
T (1..4), measured before any training, and T-1 scores measured immediately
before training tasks 2..T, in order. All scores follow the same exact
type/range restrictions. Both inputs must be lists or tuples. The first
baseline score is validated, but does not contribute to forward transfer.

The result has `differences`: the tuple pre_i-baseline_i for tasks 2..T,
and `fwt_prior`: their mean, positive for above-baseline transfer, negative
for below-baseline transfer, or None if T=1. The after-training triangle
does not contain those pre-training observations and cannot determine FWT.
Both functions reject missing or invalid input shapes or scores with
ValueError; neither estimates missing data.

## Example with supplied exact scores

```python
from fractions import Fraction as F
from reproduction.continual_score_arithmetic_dev import summarize_scores
from reproduction.forward_transfer_arithmetic_dev import forward_transfer_prior

post = ((F(4,5),), (F(3,4), F(4,5)), (F(4,5), F(7,10), F(9,10)))
after = summarize_scores(post)
base = (F(1,2), F(2,5), F(3,5))
ahead_a = forward_transfer_prior(base, (F(3,5), F(7,10)))
ahead_b = forward_transfer_prior(base, (F(1,5), F(1,2)))
```

The expected exact results (from the fixed synthetic examples) are:

- after: final_average=4/5, final_worst=7/10, bwt_previous=-1/20,
  bwt_all=-1/30, forgetting=(0,1/10,0), mean_forgetting_all=1/30,
  max_forgetting=1/10.
- ahead_a: differences=(1/5,1/10), fwt_prior=3/20.
- ahead_b: differences=(-1/5,-1/10), fwt_prior=-3/20.

These are two hypothetical before-training observations with the same
after-training scores, not two observed training trajectories. The arithmetic
does not establish learning effectiveness, task identity or comparable
evaluation conditions, performance, or a production/adoption decision.
Issue #102 remains open.
