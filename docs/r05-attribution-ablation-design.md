# R05: isolate the attribution-label intervention (#118)

Status: proposed design, not a training result, accepted criterion or authorization.
The [roadmap](https://github.com/xmeta/LogiStream/issues/123) and [research issue](https://github.com/xmeta/LogiStream/issues/118)
require a comparison at matched exposure, with independent R01 adjudication.
The [selected-witness boundary](witness-label-boundary-dev.md) validates attribution inputs;
it does not establish a learning effect. The [R01 receipt check](r01-stratified-receipt-dev.md)
covers fixed rosters and stratified scoring, not an attribution intervention.

## Comparison

| Arm | Supervision |
|---|---|
| A | Ordinary teacher: base item and verified correction, without a corrupted response. |
| B | Matched random negative from a frozen training-only pool plus the same kind of correction. |
| C0 | A targeted counterexample, its verified correction, and neutral auxiliary labels. |
| C1 | C0's exact counterexample and correction, with independently checked auxiliary labels. |

The primary comparison is C1 minus C0. Pair by seed and immutable slot, hold the source
problem, counterexample, correction and order fixed, and retain missing slots. Split
by parent semantic family and source lineage before training. Related paraphrases,
alternate proofs and corruption siblings must not cross into the independent panel.
Do not read held-out labels to choose arm eligibility, masks or hyperparameters.

The auxiliary fields separate **M** (semantic alignment with the independent reading),
**P** (the selected proof under the exact target and scope), and **T** (independently
assessed premises in that verified witness). Declare multiple known faults when
supported, and keep unknown fields unknown. If the proof is missing or invalid,
the used-premise projection is not eligible; neither that nor an unassessed premise
is a false conclusion or evidence of no alternative proof.

## Preflight before any assignment to a learner

Under one pinned tokenizer, formatter, collator and objective version, freeze a
paired manifest for C0 and C1. An independent comparison must inspect the **actual
post-tokenization, post-collation/packing, loss-aligned inputs**, not just raw text
or token totals. For every slot and minibatch, require exact agreement in:

- Paired trial ID, example order and packing boundaries, padding lengths, special
  tokens and model/objective versions. Mark the allowed auxiliary spans on a shared
  positional grid before rendering either arm.
- All non-auxiliary token IDs, in both model inputs and teacher targets, including
  template separators, non-auxiliary position IDs and the map from input to
  shifted teacher/loss positions. Check the start and end of each span and the
  complete input/teacher alignment; no silent truncation or offset drift.
- Attention masks (including cross-example boundaries), ignore masks, loss weights
  after shifting and their dtype, and source/teacher/auxiliary positions. Equal
  tensor shape, token count or slot length alone is insufficient. A tokenizer
  boundary change caused by an auxiliary token is a failure, not an allowed diff.
- Matched initialization, batches, seeds, optimization schedule and learner budgets.
  Measure labeling, selection and verification costs separately; matched learner
  exposure does not establish equal end-to-end compute.

For the **label-value contrast**, only the IDs in the declared auxiliary slots may
differ. Use a pinned neutral code in C0 and allow an explicitly typed UNKNOWN value
in C1 rather than changing attention, ignore state or weight. Check every bit and
weight outside and inside the auxiliary spans for equality unless a different
contrast was explicitly frozen. If both arms share an informative mask, describe
the result as conditional on that shared mask, not as an entirely blind control.

Unknown/compound masks can convey supervision through either visible markers or
selection of loss-bearing positions. If the treatment also changes these masks,
the claimed effect is **the joint M/P/T-label-plus-mask intervention**, not labels
alone. Keep non-auxiliary fields and unrelated masks/weights invariant even in
that design, enumerate exactly which auxiliary masks may differ, and compare
against a separately planned mask-only control (or an explicit factorial design)
before claiming a label-versus-mask decomposition. Do not treat neutral token
choice as inert: equal token counts and loss positions do not eliminate different
target distributions, token priors or optimization dynamics. Name the result
relative to the pinned C0 neutral code and learner, not a mechanism-independent
benefit of causal labels.

Record manifest versions, the complete paired roster and mismatches. Any undeclared
difference, unavailable trusted labels or broken evaluation custody blocks an
efficacy claim; no silent substitutions, matching after seeing outcomes, or
dropping discrepant pairs.

### Synthetic boundary fixture

Run `python3 -B reproduction/r05_attribution_preflight_dev.py`. Both observations
enter the same checker. Alongside comparing the two arms, this checker pins a
hand-authored, arm-independent two-slot expected roster and grid. The fixture
rejects common reordering, loss of a slot, or an ignore-bit change even when the
arms still match after masking the allowed C1 teacher-label position. It does not
consume real collation output, verify a tokenizer, packed minibatches or actual
objective dtypes, or establish custody or any training result.

## Keep the denominator fixed

Report useful independently verified repairs and inappropriate determinate outputs
over the predeclared evaluation roster, including abstentions, unscored and
unstarted slots with their actual status. Report planned-answerable coverage,
proper abstention and compound/unknown faults separately. An incomplete run can
show counts, not establish efficacy. Preserve family-level pairing and report
training, verification and evaluation costs separately.

Hand check, not observed model output: on a fixed eight-slot roster with six
answerable slots and two independently unresolved slots, C0 has three correct
repairs and two wrong determinate outputs; C1 has two correct repairs and zero
wrong determinate outputs. The rest are deferrals. Accuracy among determinate
outputs rises from 3/5 to 2/2, while useful repair over the fixed roster falls
from 3/8 to 2/8. Fewer wrong outputs is a distinct outcome, not evidence of more
useful repair. Do not select by the post-treatment determinate denominator.

Independent R01 labels, effect/retention margins, resource approval and a frozen
evaluation plan are still required before any execution. Nothing here changes
original results, research registry or product defaults.
