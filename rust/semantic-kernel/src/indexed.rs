//! Indexed forward chaining with optional backwards query slicing.
use super::{charge, Atom, Limits, Outcome, Proof, Snapshot, Step};
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::sync::Arc;

#[derive(Clone, Copy, Debug)]
pub enum Mode {
    All,
    Demand,
}

/// Fuel counts each indexed rule, slice visit/body, seed, wait-list entry,
/// dequeue, notification and proof reference. It is not a heap or time limit.
pub fn derive_indexed(
    snapshot: &Arc<Snapshot>,
    query: &Atom,
    limits: Limits,
    mode: Mode,
) -> Outcome {
    let mut fuel = limits.fuel;
    let mut selected = BTreeSet::new();
    let mut relevant = BTreeSet::new();
    match mode {
        Mode::All => {
            for i in 0..snapshot.rules.len() {
                if !charge(&mut fuel) {
                    return Outcome::Unknown;
                }
                selected.insert(i);
            }
        }
        Mode::Demand => {
            let mut heads: BTreeMap<&Atom, Vec<usize>> = BTreeMap::new();
            for (i, rule) in snapshot.rules.iter().enumerate() {
                if !charge(&mut fuel) {
                    return Outcome::Unknown;
                }
                heads.entry(&rule.head).or_default().push(i);
            }
            relevant.insert(query);
            let mut todo = vec![query];
            while let Some(atom) = todo.pop() {
                if !charge(&mut fuel) {
                    return Outcome::Unknown;
                }
                if let Some(ids) = heads.get(atom) {
                    for &i in ids {
                        if !charge(&mut fuel) {
                            return Outcome::Unknown;
                        }
                        selected.insert(i);
                        for premise in &snapshot.rules[i].body {
                            if !charge(&mut fuel) {
                                return Outcome::Unknown;
                            }
                            if relevant.insert(premise) {
                                todo.push(premise);
                            }
                        }
                    }
                }
            }
        }
    }
    let mut remaining = BTreeMap::new();
    let mut waiting: BTreeMap<&Atom, Vec<usize>> = BTreeMap::new();
    for i in selected {
        if !charge(&mut fuel) {
            return Outcome::Unknown;
        }
        let rule = &snapshot.rules[i];
        remaining.insert(i, rule.body.len());
        // Each occurrence counts, including repeated premises.
        for atom in &rule.body {
            if !charge(&mut fuel) {
                return Outcome::Unknown;
            }
            waiting.entry(atom).or_default().push(i);
        }
    }
    let mut steps = Vec::new();
    let mut seen = BTreeMap::new();
    let mut queue = VecDeque::new();
    for fact in &snapshot.facts {
        if !charge(&mut fuel) {
            return Outcome::Unknown;
        }
        if matches!(mode, Mode::Demand) && !relevant.contains(fact) {
            continue;
        }
        if steps.len() >= limits.nodes {
            return Outcome::Unknown;
        }
        seen.insert(fact, steps.len());
        steps.push(Step::Fact(fact.clone()));
        queue.push_back(fact);
        if fact == query {
            return Outcome::Candidate(Proof {
                snapshot: Arc::clone(snapshot),
                steps,
            });
        }
    }
    while let Some(atom) = queue.pop_front() {
        if !charge(&mut fuel) {
            return Outcome::Unknown;
        }
        if let Some(ids) = waiting.get(atom) {
            for &i in ids {
                if !charge(&mut fuel) {
                    return Outcome::Unknown;
                }
                let count = remaining.get_mut(&i).expect("indexed rule");
                *count -= 1;
                if *count != 0 {
                    continue;
                }
                let rule = &snapshot.rules[i];
                if seen.contains_key(&rule.head) {
                    continue;
                }
                if steps.len() >= limits.nodes {
                    return Outcome::Unknown;
                }
                let mut premises = Vec::new();
                for atom in &rule.body {
                    if !charge(&mut fuel) {
                        return Outcome::Unknown;
                    }
                    premises.push(seen[atom]);
                }
                seen.insert(&rule.head, steps.len());
                steps.push(Step::Rule {
                    atom: rule.head.clone(),
                    rule: i,
                    premises,
                });
                if &rule.head == query {
                    return Outcome::Candidate(Proof {
                        snapshot: Arc::clone(snapshot),
                        steps,
                    });
                }
                queue.push_back(&rule.head);
            }
        }
    }
    Outcome::Nonderived
}
