//! Caller-owned fixed workspace for positive ground Horn scan and verification.
//! No heap allocation, recursion, atom cloning or index construction in these APIs.
//! The immutable input snapshot and caller-owned storage are outside the scratch budget.
use super::{charge, Atom, Limits, Snapshot};
use std::collections::BTreeSet;
use std::mem::size_of;

#[derive(Clone, Copy, Debug)]
pub enum Node<'s> {
    Fact(&'s Atom),
    Rule {
        atom: &'s Atom,
        rule: usize,
        start: usize,
        len: usize,
    },
}

impl<'s> Node<'s> {
    fn atom(self) -> &'s Atom {
        match self {
            Self::Fact(atom) | Self::Rule { atom, .. } => atom,
        }
    }
}

#[derive(Debug)]
pub struct CompactProof<'s, 'w> {
    pub snapshot: &'s Snapshot,
    pub nodes: &'w [Option<Node<'s>>],
    pub references: &'w [usize],
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Exhaustion {
    Fuel,
    Nodes,
    References,
    Bytes,
}

#[derive(Debug)]
pub enum Outcome<'s, 'w> {
    Candidate(CompactProof<'s, 'w>),
    Nonderived,
    Unknown(Exhaustion),
}

/// Exact logical byte size of the two caller-provided slices on this target.
/// Excludes their owner/capacity, stack frames, snapshot and query.
pub fn workspace_bytes(nodes: usize, references: usize) -> Option<usize> {
    nodes
        .checked_mul(size_of::<Option<Node<'_>>>())?
        .checked_add(references.checked_mul(size_of::<usize>())?)
}

fn spend(fuel: &mut usize) -> Result<(), Exhaustion> {
    if charge(fuel) {
        Ok(())
    } else {
        Err(Exhaustion::Fuel)
    }
}

fn find(
    nodes: &[Option<Node<'_>>],
    atom: &Atom,
    fuel: &mut usize,
) -> Result<Option<usize>, Exhaustion> {
    for (i, node) in nodes.iter().enumerate() {
        spend(fuel)?;
        if node.is_some_and(|n| n.atom() == atom) {
            return Ok(Some(i));
        }
    }
    Ok(None)
}

fn candidate<'s, 'w>(
    snapshot: &'s Snapshot,
    nodes: &'w [Option<Node<'s>>],
    references: &'w [usize],
    n: usize,
    r: usize,
) -> Outcome<'s, 'w> {
    Outcome::Candidate(CompactProof {
        snapshot,
        nodes: &nodes[..n],
        references: &references[..r],
    })
}

/// Deterministic bounded-memory scan. Every seed, rule, premise and node
/// comparison is charged. String comparison cost is not a byte/time bound.
/// A failed evaluation may overwrite scratch, but publishes no partial proof.
/// Subsequent calls ignore scratch beyond their own committed prefix.
pub fn derive<'s, 'w>(
    snapshot: &'s Snapshot,
    query: &Atom,
    nodes: &'w mut [Option<Node<'s>>],
    references: &'w mut [usize],
    mut fuel: usize,
) -> Outcome<'s, 'w> {
    let mut n = 0;
    let mut r = 0;
    macro_rules! checked {
        ($e:expr) => {
            match $e {
                Ok(value) => value,
                Err(reason) => return Outcome::Unknown(reason),
            }
        };
    }
    for fact in &snapshot.facts {
        checked!(spend(&mut fuel));
        if n == nodes.len() {
            return Outcome::Unknown(Exhaustion::Nodes);
        }
        nodes[n] = Some(Node::Fact(fact));
        n += 1;
        if fact == query {
            return candidate(snapshot, nodes, references, n, r);
        }
    }
    loop {
        let before = n;
        for (i, rule) in snapshot.rules.iter().enumerate() {
            checked!(spend(&mut fuel));
            if checked!(find(&nodes[..n], &rule.head, &mut fuel)).is_some() {
                continue;
            }
            let mut ready = true;
            for premise in &rule.body {
                checked!(spend(&mut fuel));
                if checked!(find(&nodes[..n], premise, &mut fuel)).is_none() {
                    ready = false;
                    break;
                }
            }
            if !ready {
                continue;
            }
            if n == nodes.len() {
                return Outcome::Unknown(Exhaustion::Nodes);
            }
            if rule.body.len() > references.len() - r {
                return Outcome::Unknown(Exhaustion::References);
            }
            let start = r;
            // Re-scan instead of allocating tentative premise storage.
            for premise in &rule.body {
                checked!(spend(&mut fuel));
                let Some(index) = checked!(find(&nodes[..n], premise, &mut fuel)) else {
                    // No mutation of the prefix occurred; this is unreachable
                    // for a consistent input. Do not emit a partial proof.
                    return Outcome::Unknown(Exhaustion::Fuel);
                };
                references[r] = index;
                r += 1;
            }
            nodes[n] = Some(Node::Rule {
                atom: &rule.head,
                rule: i,
                start,
                len: r - start,
            });
            n += 1;
            if &rule.head == query {
                return candidate(snapshot, nodes, references, n, r);
            }
        }
        if n == before {
            return Outcome::Nonderived;
        }
    }
}

/// Allocation-free proof checker. This compact representation is bound to the
/// exact in-process snapshot instance; use wire v1 for portable proofs.
/// All reference slices must partition the used reference prefix in order.
pub fn verify(
    snapshot: &Snapshot,
    query: &Atom,
    proof: &CompactProof<'_, '_>,
    mut fuel: usize,
) -> bool {
    if !std::ptr::eq(snapshot, proof.snapshot) || proof.nodes.is_empty() {
        return false;
    }
    let mut cursor = 0;
    for (i, node) in proof.nodes.iter().enumerate() {
        if !charge(&mut fuel) {
            return false;
        }
        match node {
            Some(Node::Fact(atom)) => {
                if !snapshot.facts.contains(*atom) {
                    return false;
                }
            }
            Some(Node::Rule {
                atom,
                rule,
                start,
                len,
            }) => {
                let Some(expected) = snapshot.rules.get(*rule) else {
                    return false;
                };
                if *atom != &expected.head
                    || *len != expected.body.len()
                    || *start != cursor
                    || *len > proof.references.len() - cursor
                {
                    return false;
                }
                let end = cursor + len;
                for (index, premise) in proof.references[cursor..end].iter().zip(&expected.body) {
                    if !charge(&mut fuel)
                        || *index >= i
                        || proof.nodes[*index].is_none_or(|n| n.atom() != premise)
                    {
                        return false;
                    }
                }
                cursor = end;
            }
            None => return false,
        }
    }
    cursor == proof.references.len()
        && proof
            .nodes
            .last()
            .is_some_and(|node| node.is_some_and(|n| n.atom() == query))
}

/// Check a proposed set of underivable atoms against the caller-selected
/// immutable snapshot, never against a rule subset selected by the proposer.
/// The query must be in the set, no set member may be factual, and every rule
/// with a head in the set must have a premise in the set.
///
/// Ok(true) certifies only absence from this finite positive ground Horn
/// least model; Ok(false) rejects the witness, not the nonderivability claim.
/// Exhaustion establishes nothing. The node cap counts set members. Fuel
/// charges one query check, each set member, every rule header and each
/// examined premise; set lookup internals and input memory are not bounded.
pub fn verify_blocker(
    snapshot: &Snapshot,
    query: &Atom,
    blocked: &BTreeSet<Atom>,
    limits: Limits,
) -> Result<bool, Exhaustion> {
    if blocked.len() > limits.nodes {
        return Err(Exhaustion::Nodes);
    }
    let mut fuel = limits.fuel;
    spend(&mut fuel)?;
    if !blocked.contains(query) {
        return Ok(false);
    }
    for atom in blocked {
        spend(&mut fuel)?;
        if snapshot.facts.contains(atom) {
            return Ok(false);
        }
    }
    for rule in &snapshot.rules {
        spend(&mut fuel)?;
        if !blocked.contains(&rule.head) {
            continue;
        }
        let mut cut = false;
        for premise in &rule.body {
            spend(&mut fuel)?;
            if blocked.contains(premise) {
                cut = true;
                break;
            }
        }
        if !cut {
            return Ok(false);
        }
    }
    Ok(true)
}

/// Reject a caller workspace whose entire slice payload exceeds max_bytes.
/// This check occurs before any scratch write, even for an absent query.
/// This does not limit the owner allocation, snapshot, stack or process RSS.
pub fn derive_with_byte_limit<'s, 'w>(
    snapshot: &'s Snapshot,
    query: &Atom,
    nodes: &'w mut [Option<Node<'s>>],
    references: &'w mut [usize],
    fuel: usize,
    max_bytes: usize,
) -> Outcome<'s, 'w> {
    if workspace_bytes(nodes.len(), references.len()).is_none_or(|n| n > max_bytes) {
        return Outcome::Unknown(Exhaustion::Bytes);
    }
    derive(snapshot, query, nodes, references, fuel)
}

/// Limit the visible compact proof payload before independent verification.
/// This is a proof-slice limit, not the capacity of its backing allocation.
pub fn verify_with_byte_limit(
    snapshot: &Snapshot,
    query: &Atom,
    proof: &CompactProof<'_, '_>,
    fuel: usize,
    max_bytes: usize,
) -> bool {
    workspace_bytes(proof.nodes.len(), proof.references.len()).is_some_and(|n| n <= max_bytes)
        && verify(snapshot, query, proof, fuel)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Predicate, Rule};

    #[test]
    fn blocker_rejects_empty_body_even_without_a_seed_fact() {
        let query = Atom::new(Predicate::Parent, "a", "b").unwrap();
        // Rule::new refuses empty bodies; ensure the checker still treats an
        // internally supplied empty body as an unblocked producer.
        let snapshot = Snapshot::new(
            0,
            BTreeSet::new(),
            vec![Rule {
                head: query.clone(),
                body: vec![],
            }],
        );
        assert_eq!(
            verify_blocker(
                &snapshot,
                &query,
                &[query.clone()].into(),
                Limits { nodes: 1, fuel: 3 },
            ),
            Ok(false)
        );
    }
}
