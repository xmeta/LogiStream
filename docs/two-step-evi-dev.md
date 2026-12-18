# Two paid reports under one logical budget (#75 / R06)

This development fixture evaluates exact rational expected loss over a declared
finite joint model. It extends the question in [one observation](observation-value-dev.md)
and differs from [one report with selected missingness](report-loss-dev.md).
No observations are acquired and no runtime, threshold or result is changed.

The hidden label Y and key K are independent fair bits. A (cost 2) returns a clear
Y with probability 1/4, otherwise K under a distinct tag. B (cost 1) returns Y xor
K in the linked law and an independent fair bit in the broken law. Its missing
probabilities 0, 1/2, 3/4 are independent in this fixture; missing still costs 1.
D (cost 2) returns Y with accuracy 17/20, otherwise its complement, conditionally
independent of the other source innovations given Y. Wrong decision costs 20;
abstention costs 6; correct costs 0, plus all debits. At most two distinct
reports and the same hard cap (0–3) apply to both policy families. All worlds
remain in the denominator.

Pass only normalized finite fixture laws returned by the trusted local \x60law()\x60
constructor and declared policies or controls to \x60evaluate\x60. It does not validate
arbitrary or untrusted distributions: for example, an empty distribution yields
zero totals, not a valid evaluation. An omitted branch in a sparse policy holds
after the acquisition has been charged.

For a known law, the contingent policy derives the cheapest continuation from the
current observation group and remaining debit. For every feasible fixed order
(including none) the stronger fixed comparator chooses to stop or take the
prespecified next source based on observed outcomes; it cannot switch sources.
At cap 3 there are eight orders representing six observation sets. In the linked
clean case, no acquisition costs 6, best fixed without stopping costs 3,
contingent costs 11/4, and fixed with optimal stopping ties at 11/4. In linked
half-missing the contingent policy pays for B first, then takes A on receipt
or D on missing; expected loss 9/2 versus 5 for strongest fixed with stopping,
expected and maximum debit 3. The optimal-stopping comparison is supplemental:
the original finite missingness stress freezes the clean contingent policy and
does not retune it for later q or the broken law. For example, that frozen
policy costs 41/4 in broken clean and 35/4 in broken half-missing.

The unlabeled marginals of all six admissible report sets agree between the
two laws for each q; A+D is over the cap. For a deterministic admissible policy
each history's likelihood is the marginal of the actually queried sources at
that history, so the observable tree laws agree. Randomized policies independent
of the hidden law are mixtures of deterministic policies and cannot identify the
link here either. The broken-law known optimum is a loss lower bound of 5
for every policy, including any such mixture; fixed D alone attains 5 in both
declared laws. This establishes the two-law minimax value, not dominance or a
guarantee under an unknown third law, hidden label leakage or other bounds.

Local replay (stdlib only):
```
python3.12 -B -m unittest discover -s tests -p 'test_two_step_evi_dev.py'
python3.13 -B -m unittest discover -s tests -p 'test_two_step_evi_dev.py'
```
No real query, data, model, proof publication, external cost, planning overhead,
performance, operational policy, or scientific acceptance is established.
