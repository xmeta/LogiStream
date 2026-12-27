//! Reusable rule indices; no cached facts, conclusions or proofs.
use super::{charge, Atom, Limits, Mode, Outcome, Proof, Snapshot, Step};
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::sync::Arc;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum IndexError {
    Exhausted,
    RulesChanged,
}

#[derive(Debug)]
struct RuleIndex {
    heads: BTreeMap<Atom, Vec<usize>>,
    waiting: BTreeMap<Atom, Vec<usize>>,
}

/// Owns the immutable snapshot and a shareable rule-only index. Rebinding
/// checks exact ordered rule equality, never merely a version number.
#[derive(Debug)]
pub struct PreparedIndex {
    snapshot: Arc<Snapshot>,
    index: Arc<RuleIndex>,
}

impl PreparedIndex {
    /// Charge one unit per rule and body occurrence. No partial index escapes.
    /// Fuel is a logical work limit, not a byte or allocation limit.
    pub fn build(snapshot: Arc<Snapshot>, mut fuel: usize) -> Result<Self, IndexError> {
        let mut heads: BTreeMap<Atom, Vec<usize>> = BTreeMap::new();
        let mut waiting: BTreeMap<Atom, Vec<usize>> = BTreeMap::new();
        for (i, rule) in snapshot.rules.iter().enumerate() {
            if !charge(&mut fuel) {
                return Err(IndexError::Exhausted);
            }
            heads.entry(rule.head.clone()).or_default().push(i);
            for atom in &rule.body {
                if !charge(&mut fuel) {
                    return Err(IndexError::Exhausted);
                }
                waiting.entry(atom.clone()).or_default().push(i);
            }
        }
        Ok(Self {
            snapshot,
            index: Arc::new(RuleIndex { heads, waiting }),
        })
    }

    /// Share indices with a new snapshot only after checking all ordered rules.
    /// Facts and version may differ. No mutation of either old index or snapshot.
    /// Charge one unit per compared rule and body occurrence.
    pub fn rebind(&self, snapshot: Arc<Snapshot>, mut fuel: usize) -> Result<Self, IndexError> {
        if self.snapshot.rules.len() != snapshot.rules.len() {
            return Err(IndexError::RulesChanged);
        }
        if !Arc::ptr_eq(&self.snapshot, &snapshot) {
            for (old, new) in self.snapshot.rules.iter().zip(&snapshot.rules) {
                if !charge(&mut fuel) {
                    return Err(IndexError::Exhausted);
                }
                if old.head != new.head || old.body.len() != new.body.len() {
                    return Err(IndexError::RulesChanged);
                }
                for (a, b) in old.body.iter().zip(&new.body) {
                    if !charge(&mut fuel) {
                        return Err(IndexError::Exhausted);
                    }
                    if a != b {
                        return Err(IndexError::RulesChanged);
                    }
                }
            }
        }
        Ok(Self {
            snapshot,
            index: Arc::clone(&self.index),
        })
    }

    pub fn snapshot(&self) -> &Arc<Snapshot> {
        &self.snapshot
    }

    /// Each evaluation starts from current facts and fresh counters. All mode
    /// selects every rule; Demand selects backward-reachable rules only.
    /// Query fuel excludes build/rebind (separate budgets), but charges slice
    /// visits, body edges, counter creation, seed inspections, dequeue,
    /// every global occurrence notification (even unselected), and proof refs.
    pub fn derive(&self, query: &Atom, limits: Limits, mode: Mode) -> Outcome {
        let snapshot = &self.snapshot;
        let mut fuel = limits.fuel;
        macro_rules! spend {
            () => {
                if !charge(&mut fuel) {
                    return Outcome::Unknown;
                }
            };
        }
        let mut relevant = BTreeSet::new();
        let mut remaining = BTreeMap::new();
        match mode {
            Mode::All => {
                for (i, rule) in snapshot.rules.iter().enumerate() {
                    spend!();
                    remaining.insert(i, rule.body.len());
                }
            }
            Mode::Demand => {
                relevant.insert(query);
                let mut todo = vec![query];
                while let Some(atom) = todo.pop() {
                    spend!();
                    if let Some(ids) = self.index.heads.get(atom) {
                        for &i in ids {
                            spend!();
                            let rule = &snapshot.rules[i];
                            remaining.insert(i, rule.body.len());
                            for premise in &rule.body {
                                spend!();
                                if relevant.insert(premise) {
                                    todo.push(premise);
                                }
                            }
                        }
                    }
                }
            }
        }
        // Both iteration orders are lexicographic. Demand inspects only
        // relevant atoms, including failed fact lookups.
        let mut seeds = Vec::new();
        match mode {
            Mode::All => {
                for fact in &snapshot.facts {
                    spend!();
                    seeds.push(fact);
                }
            }
            Mode::Demand => {
                for atom in relevant {
                    spend!();
                    if let Some(fact) = snapshot.facts.get(atom) {
                        seeds.push(fact);
                    }
                }
            }
        }
        let mut steps = Vec::new();
        let mut seen = BTreeMap::new();
        let mut queue = VecDeque::new();
        for fact in seeds {
            spend!();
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
            spend!();
            if let Some(ids) = self.index.waiting.get(atom) {
                for &i in ids {
                    spend!();
                    let Some(count) = remaining.get_mut(&i) else {
                        continue;
                    };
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
                        spend!();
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
}

mod incremental;
pub use incremental::{
    verify_view, BorrowedOutcome, CacheError, ClosureCache, ProofView, UpdateStats,
};
