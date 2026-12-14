# Closed wait SCC completion: matched non-SCC control (development)

This note narrows #204 after the development checkpoint in #269. It is
not a new evaluator arm, a performance result, or an adoption decision.

## Freeze the checkpoint, not the result

At one checkpoint of the same FIFO execution, use the same original
rule IDs and the same current blocker for each waiting producer. A head
is eligible iff it is not already a fact/proven and every producer is
waiting on a currently unmet selected premise. A head with no producers
is eligible unless already proven. An unexamined, runnable, newly
resumed, or empty-body producer does not supply a blocker. A stale
blocker whose atom has become proven must not supply an edge.

Make one edge head -> selected blocker per eligible head's producer.
Include blocker vertices even if ineligible. A set of vertices is a
candidate iff every member is eligible and every outgoing edge from a
member stays within the set. If it contains the goal, independently
check it against the original full rule set with the unspent budget.
Never issue NONDERIVED solely from either graph routine.

## Strong control: peel ineligible vertices backwards

Put every ineligible vertex in the initial queue (and exclude it).
For each excluded vertex, enqueue its predecessors not yet excluded.
The unexcluded set is the greatest closed eligible set:

- An edge from an unexcluded vertex to an excluded one would have
  caused the predecessor to be excluded, so the remainder is closed.
- If a vertex reaches an ineligible vertex, every closed set containing
  it would have to include that ineligible endpoint. Thus no valid
  closed eligible set can contain an excluded vertex.

An SCC implementation can contract the graph, exclude every component
containing an ineligible vertex, then propagate that exclusion through
reverse component edges. This computes the same set: reachability of
ineligible vertices is preserved by contraction. Direct reverse peeling
has linear worst-case work in vertices plus edge occurrences without
constructing components. The methods can produce identical candidates
at every *fixed* checkpoint under these blocker semantics. Leaf-only
propagation of certified dead atoms is a useful ablation, but it can
miss self-supporting loops and is not the strong control.

## Public synthetic discriminator

Use a ring on integers 0 to k-1, each with its single blocker
(i+1) mod k, and a feeder k -> 0. Include an ineligible vertex k+1
(e.g. its empty-body rule is still pending). With the optional
additional blocked producer k-1 -> k+1, the ring reaches the ineligible
vertex. These are snapshots of a wait frontier, not whole queries.

| Ring size | Edge to pending vertex | Leaf-only dead | Reverse peeling dead | SCC contraction dead |
| ---: | :---: | ---: | ---: | ---: |
| 2 | no | 0 | 3 | 3 |
| 2 | yes | 0 | 0 | 0 |
| 8 | no | 0 | 9 | 9 |
| 8 | yes | 0 | 0 | 0 |
| 64 | no | 0 | 65 | 65 |
| 64 | yes | 0 | 0 | 0 |

An author probe also enumerated all 512 directed graphs (self-edges
allowed) on three labeled vertices and all eight ineligibility masks.
For each of 4,096 pairs it independently enumerated all eight vertex
subsets, excluded any subset intersecting the mask or having an outgoing
edge from a member to a nonmember, and took the union of remaining
subsets. Both algorithms matched that union in every case. Arbitrary
graphs with outgoing edges on ineligible vertices are safe for this
test: membership of those vertices is prohibited either way.

A reproducible operation-count illustration for k=64, no optional
edge: given the same prebuilt forward/reverse lists, peeling pops only
vertex 65 and scans 66 vertices to materialize the result (67 events).
A literal two-pass SCC implementation that (1) iterates 66 roots and
charges every visit and forward edge; (2) iterates 66 vertices in
reverse finishing order and charges every visit and reverse edge;
(3) scans 66 vertices and all 65 original edges to build the transpose
condensation; (4) pops the single excluded component; and (5) scans
all 66 vertices to materialize the result takes
(66+66+65)+(66+66+65)+(66+65)+1+66 = 592 events. This is only an
explicit stage-count example, not a lower bound on all SCC algorithms.
Common graph creation and independent checking are not represented in
either number. Any real matched-budget run must charge those costs,
blocker maintenance and invalidation, and all other work on both sides.

## Decision and reopening condition

Do not build static SCC completion as a substitute for a matched
control on this same frontier. The ring separates coinductive
completion from a leaf-only diagnostic, not SCC from linear peeling.
Keep #204 unresolved: incremental reuse may differ if many checkpoint
updates touch few cross-component edges without splitting components.
An admissible follow-up would replay identical blocker updates and FIFO
checkpoints, including deletion of the last internal edge, a new
external pending producer, and invalidation of a previously selected
blocker. Compare against incremental non-SCC peeling and charge
construction, repairs, candidate materialization, and full verification
under the same cap. Require an actual strictly lower matched total
without any wrong decisions before advancing that candidate. A version
change or edge deletion may invalidate prior components or cuts; neither
may be reused as evidence merely because its identifiers stayed stable.
