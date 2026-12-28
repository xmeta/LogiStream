//! Immutable full-closure cache with witness-based invalidation and rederivation.
use super::{IndexError, PreparedIndex};
use crate::{charge, Atom, Limits, Outcome, Proof, Snapshot, Step};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum CacheError {
    Index(IndexError),
    Exhausted,
}

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct UpdateStats {
    pub retained: usize,
    pub invalidated: usize,
    pub seeded: usize,
    pub derived: usize,
    pub rule_visits: usize,
}

/// Only a complete closure can be constructed. Stored witnesses form a DAG.
/// Updates are transactional: old cache remains valid on success or failure.
#[derive(Debug)]
pub struct ClosureCache {
    prepared: PreparedIndex,
    steps: Vec<Step>,
    seen: BTreeMap<Atom, usize>,
}

fn spend(fuel: &mut usize) -> Result<(), CacheError> {
    if charge(fuel) {
        Ok(())
    } else {
        Err(CacheError::Exhausted)
    }
}

struct Work {
    steps: Vec<Step>,
    seen: BTreeMap<Atom, usize>,
    pending: BTreeSet<usize>,
    fuel: usize,
    nodes: usize,
    stats: UpdateStats,
}

impl Work {
    fn new(limits: Limits) -> Self {
        Self {
            steps: Vec::new(),
            seen: BTreeMap::new(),
            pending: BTreeSet::new(),
            fuel: limits.fuel,
            nodes: limits.nodes,
            stats: UpdateStats::default(),
        }
    }

    fn push(&mut self, step: Step) -> Result<(), CacheError> {
        if self.steps.len() >= self.nodes {
            return Err(CacheError::Exhausted);
        }
        self.seen.insert(step.atom().clone(), self.steps.len());
        self.steps.push(step);
        Ok(())
    }

    fn schedule(&mut self, ids: Option<&Vec<usize>>) -> Result<(), CacheError> {
        if let Some(ids) = ids {
            for &i in ids {
                spend(&mut self.fuel)?;
                self.pending.insert(i);
            }
        }
        Ok(())
    }

    fn seed(&mut self, prepared: &PreparedIndex) -> Result<(), CacheError> {
        for fact in &prepared.snapshot.facts {
            spend(&mut self.fuel)?;
            if !self.seen.contains_key(fact) {
                self.push(Step::Fact(fact.clone()))?;
                self.stats.seeded += 1;
                self.schedule(prepared.index.waiting.get(fact))?;
            }
        }
        Ok(())
    }

    fn finish(
        mut self,
        prepared: PreparedIndex,
    ) -> Result<(ClosureCache, UpdateStats), CacheError> {
        // Rules with unmet premises can be scheduled again when a new atom
        // is derived. Every newly inserted atom is unique.
        while let Some(i) = self.pending.pop_first() {
            spend(&mut self.fuel)?;
            self.stats.rule_visits += 1;
            let rule = &prepared.snapshot.rules[i];
            if self.seen.contains_key(&rule.head) {
                continue;
            }
            let mut premises = Vec::new();
            for atom in &rule.body {
                spend(&mut self.fuel)?;
                let Some(&index) = self.seen.get(atom) else {
                    break;
                };
                premises.push(index);
            }
            if premises.len() != rule.body.len() {
                continue;
            }
            self.push(Step::Rule {
                atom: rule.head.clone(),
                rule: i,
                premises,
            })?;
            self.stats.derived += 1;
            self.schedule(prepared.index.waiting.get(&rule.head))?;
        }
        Ok((
            ClosureCache {
                prepared,
                steps: self.steps,
                seen: self.seen,
            },
            self.stats,
        ))
    }
}

impl ClosureCache {
    /// Build a complete closure using the existing rule-only index.
    /// Separate index fuel; closure fuel counts seed/edge/rule/body visits.
    pub fn build(
        snapshot: Arc<Snapshot>,
        index_fuel: usize,
        limits: Limits,
    ) -> Result<(Self, UpdateStats), CacheError> {
        let prepared = PreparedIndex::build(snapshot, index_fuel).map_err(CacheError::Index)?;
        let mut work = Work::new(limits);
        work.seed(&prepared)?;
        work.finish(prepared)
    }

    pub fn snapshot(&self) -> &Arc<Snapshot> {
        self.prepared.snapshot()
    }

    /// Reuse witnesses only when every backward dependency survives.
    /// Schedule alternative rules for invalidated heads and rules depending
    /// on newly seeded/derived atoms. Never retain unsupported cycles.
    /// Exact ordered rule equality is checked by PreparedIndex::rebind.
    /// This scans the previous witness DAG and new facts; it does not promise
    /// sublinear time, strict heap bounds, or a speedup over fresh derivation.
    pub fn rebind(
        &self,
        snapshot: Arc<Snapshot>,
        index_fuel: usize,
        limits: Limits,
    ) -> Result<(Self, UpdateStats), CacheError> {
        let prepared = self
            .prepared
            .rebind(snapshot, index_fuel)
            .map_err(CacheError::Index)?;
        let mut work = Work::new(limits);
        let mut remap = Vec::new();
        for step in &self.steps {
            spend(&mut work.fuel)?;
            let retained = match step {
                Step::Fact(atom) if prepared.snapshot.facts.contains(atom) => {
                    Some(Step::Fact(atom.clone()))
                }
                Step::Fact(_) => None,
                Step::Rule {
                    atom,
                    rule,
                    premises,
                } => {
                    let mut refs = Vec::new();
                    for &i in premises {
                        spend(&mut work.fuel)?;
                        let Some(mapped) = remap[i] else {
                            break;
                        };
                        refs.push(mapped);
                    }
                    if refs.len() == premises.len() {
                        Some(Step::Rule {
                            atom: atom.clone(),
                            rule: *rule,
                            premises: refs,
                        })
                    } else {
                        None
                    }
                }
            };
            if let Some(step) = retained {
                let index = work.steps.len();
                work.push(step)?;
                remap.push(Some(index));
                work.stats.retained += 1;
            } else {
                remap.push(None);
                work.stats.invalidated += 1;
                work.schedule(prepared.index.heads.get(step.atom()))?;
            }
        }
        work.seed(&prepared)?;
        work.finish(prepared)
    }

    /// Return a current-snapshot witness prefix, independently checkable by
    /// the existing verifier. Lookup and each copied node/reference cost fuel.
    /// A complete cached closure permits NONDERIVED; exhaustion is UNKNOWN.
    pub fn derive(&self, query: &Atom, limits: Limits) -> Outcome {
        let mut fuel = limits.fuel;
        if !charge(&mut fuel) {
            return Outcome::Unknown;
        }
        let Some(&i) = self.seen.get(query) else {
            return Outcome::Nonderived;
        };
        if i >= limits.nodes {
            return Outcome::Unknown;
        }
        let mut steps = Vec::new();
        for step in &self.steps[..=i] {
            if !charge(&mut fuel) {
                return Outcome::Unknown;
            }
            if let Step::Rule { premises, .. } = step {
                for _ in premises {
                    if !charge(&mut fuel) {
                        return Outcome::Unknown;
                    }
                }
            }
            steps.push(step.clone());
        }
        Outcome::Candidate(Proof {
            snapshot: Arc::clone(self.snapshot()),
            steps,
        })
    }

    /// Return the same full witness prefix as `derive`, borrowing the cache
    /// rather than cloning its steps. Fuel and node decisions are identical;
    /// no partial view is returned on exhaustion. This does not verify the
    /// proof, transfer ownership or establish currentness beyond its snapshot.
    ///
    /// The cache must outlive the view:
    ///
    /// ```compile_fail
    /// use logistream_semantic_kernel::{Atom, Limits};
    /// use logistream_semantic_kernel::prepared::{BorrowedOutcome, ClosureCache};
    ///
    /// fn bad(cache: ClosureCache, query: &Atom) {
    ///     let limits = Limits { fuel: 1000, nodes: 100 };
    ///     let BorrowedOutcome::Candidate(view) = cache.derive_view(query, limits) else {
    ///         return;
    ///     };
    ///     drop(cache);
    ///     let _ = view.steps().len();
    /// }
    /// ```
    pub fn derive_view(&self, query: &Atom, limits: Limits) -> BorrowedOutcome<'_> {
        let mut fuel = limits.fuel;
        if !charge(&mut fuel) {
            return BorrowedOutcome::Unknown;
        }
        let Some(&i) = self.seen.get(query) else {
            return BorrowedOutcome::Nonderived;
        };
        if i >= limits.nodes {
            return BorrowedOutcome::Unknown;
        }
        for step in &self.steps[..=i] {
            if !charge(&mut fuel) {
                return BorrowedOutcome::Unknown;
            }
            if let Step::Rule { premises, .. } = step {
                for _ in premises {
                    if !charge(&mut fuel) {
                        return BorrowedOutcome::Unknown;
                    }
                }
            }
        }
        BorrowedOutcome::Candidate(ProofView {
            snapshot: self.snapshot().as_ref(),
            steps: &self.steps[..=i],
        })
    }
}

/// An immutable, owner-bound full witness prefix. For retained proofs,
/// serialization or transfer independent of the cache, use the owned API.
#[derive(Debug)]
pub struct ProofView<'cache> {
    snapshot: &'cache Snapshot,
    steps: &'cache [Step],
}

impl ProofView<'_> {
    pub fn snapshot(&self) -> &Snapshot {
        self.snapshot
    }

    pub fn steps(&self) -> &[Step] {
        self.steps
    }
}

#[derive(Debug)]
pub enum BorrowedOutcome<'cache> {
    Candidate(ProofView<'cache>),
    Nonderived,
    Unknown,
}

/// Independently check every visible step of a borrowed proof. This deliberately
/// retains the owned checker's structural snapshot equality, limits, original
/// ordered premises and terminal query checks; borrowing confers no authority.
pub fn verify_view(
    snapshot: &Snapshot,
    query: &Atom,
    proof: &ProofView<'_>,
    limits: Limits,
) -> bool {
    if snapshot != proof.snapshot || proof.steps.is_empty() || proof.steps.len() > limits.nodes {
        return false;
    }
    let mut fuel = limits.fuel;
    for (i, step) in proof.steps.iter().enumerate() {
        if !charge(&mut fuel) {
            return false;
        }
        match step {
            Step::Fact(atom) => {
                if !snapshot.facts.contains(atom) {
                    return false;
                }
            }
            Step::Rule {
                atom,
                rule,
                premises,
            } => {
                let Some(expected) = snapshot.rules.get(*rule) else {
                    return false;
                };
                if atom != &expected.head || premises.len() != expected.body.len() {
                    return false;
                }
                for (index, premise) in premises.iter().zip(&expected.body) {
                    if !charge(&mut fuel) || *index >= i || proof.steps[*index].atom() != premise {
                        return false;
                    }
                }
            }
        }
    }
    proof.steps.last().is_some_and(|step| step.atom() == query)
}

#[cfg(test)]
mod borrowed_view_tests {
    use super::*;
    use crate::{verify, Predicate, Rule};

    fn atom(name: &str) -> Atom {
        Atom::new(Predicate::Likes, name, "target").unwrap()
    }

    #[test]
    fn borrowed_prefix_points_into_complete_cache() {
        let (a, b, c) = (atom("a"), atom("b"), atom("c"));
        let snapshot = Snapshot::new(
            1,
            BTreeSet::from([a.clone(), c]),
            vec![Rule::new(b.clone(), vec![a.clone(), a]).unwrap()],
        );
        let limits = Limits {
            fuel: 100,
            nodes: 10,
        };
        let (cache, _) = ClosureCache::build(snapshot, limits.fuel, limits).unwrap();
        let BorrowedOutcome::Candidate(view) = cache.derive_view(&b, limits) else {
            panic!("missing view");
        };
        // Includes the unrelated sorted factual seed as in the owned prefix.
        assert_eq!(view.steps().len(), 3);
        assert!(std::ptr::eq(view.steps(), &cache.steps[..3]));
        assert!(std::ptr::eq(view.snapshot(), cache.snapshot().as_ref()));
        assert!(verify_view(cache.snapshot(), &b, &view, limits));
    }

    #[test]
    fn malformed_full_prefix_is_rejected_independently() {
        let (a, b, c, x) = (atom("a"), atom("b"), atom("c"), atom("x"));
        let rules = vec![
            Rule::new(c.clone(), vec![a.clone(), b.clone()]).unwrap(),
            Rule::new(c.clone(), vec![a.clone(), a.clone()]).unwrap(),
            Rule::new(x.clone(), vec![x.clone()]).unwrap(),
        ];
        let snapshot = Snapshot::new(1, BTreeSet::from([a.clone(), b.clone()]), rules);
        let valid = vec![
            Step::Fact(a.clone()),
            Step::Fact(b.clone()),
            Step::Rule {
                atom: c.clone(),
                rule: 1,
                premises: vec![0, 0],
            },
        ];
        let view = ProofView {
            snapshot: snapshot.as_ref(),
            steps: &valid,
        };
        let owned = Proof {
            snapshot: Arc::clone(&snapshot),
            steps: valid.clone(),
        };
        let limits = Limits { fuel: 5, nodes: 3 };
        assert!(verify_view(&snapshot, &c, &view, limits));
        assert!(verify(&snapshot, &c, &owned, limits));
        assert!(!verify_view(&snapshot, &a, &view, limits));

        let malformed = [
            vec![],
            vec![
                Step::Fact(x.clone()),
                Step::Fact(a.clone()),
                Step::Rule {
                    atom: c.clone(),
                    rule: 1,
                    premises: vec![1, 1],
                },
            ],
            vec![
                Step::Fact(a.clone()),
                Step::Fact(b.clone()),
                Step::Rule {
                    atom: c.clone(),
                    rule: 99,
                    premises: vec![0, 1],
                },
            ],
            vec![
                Step::Fact(a.clone()),
                Step::Fact(b.clone()),
                Step::Rule {
                    atom: c.clone(),
                    rule: 0,
                    premises: vec![1, 0],
                },
            ],
            vec![
                Step::Fact(a.clone()),
                Step::Rule {
                    atom: c.clone(),
                    rule: 1,
                    premises: vec![0],
                },
            ],
            vec![
                Step::Fact(a.clone()),
                Step::Rule {
                    atom: c.clone(),
                    rule: 1,
                    premises: vec![0, 1],
                },
            ],
            vec![Step::Rule {
                atom: x.clone(),
                rule: 2,
                premises: vec![0],
            }],
            vec![Step::Fact(a)],
        ];
        let sufficient = Limits {
            fuel: 100,
            nodes: 100,
        };
        for steps in malformed {
            let local = ProofView {
                snapshot: snapshot.as_ref(),
                steps: &steps,
            };
            let copy = Proof {
                snapshot: Arc::clone(&snapshot),
                steps: steps.clone(),
            };
            for fuel in 0..=sufficient.fuel {
                let cap = Limits {
                    fuel,
                    nodes: sufficient.nodes,
                };
                assert_eq!(
                    verify_view(&snapshot, &c, &local, cap),
                    verify(&snapshot, &c, &copy, cap)
                );
            }
            assert!(!verify_view(&snapshot, &c, &local, sufficient));
        }
    }
}
