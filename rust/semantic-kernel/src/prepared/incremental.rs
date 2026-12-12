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
}
