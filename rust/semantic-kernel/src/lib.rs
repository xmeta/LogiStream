//! Candidate finite positive ground Horn kernel. No neural or parsing claims.
#![forbid(unsafe_code)]

use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

pub mod ancestor_closure_v1;
pub mod bounded;
pub mod compiler;
pub mod epistemic;
mod indexed;
pub mod lean;
pub mod lean_exec;
pub mod prepared;
pub mod stream;
pub mod typed;
pub mod wire;
pub use indexed::{derive_indexed, Mode};

#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub enum Predicate {
    Ancestor,
    Likes,
    Parent,
    Prami,
}

#[derive(Clone, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub struct Atom {
    predicate: Predicate,
    args: [String; 2],
}

fn valid_token(s: &str) -> bool {
    let mut bytes = s.bytes();
    matches!(bytes.next(), Some(b'a'..=b'z'))
        && bytes.all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}

impl Atom {
    pub fn as_text(&self) -> String {
        let p = match self.predicate {
            Predicate::Ancestor => "ancestor",
            Predicate::Likes => "likes",
            Predicate::Parent => "parent",
            Predicate::Prami => "prami",
        };
        format!("{}({},{})", p, self.args[0], self.args[1])
    }

    pub fn new(predicate: Predicate, x: &str, y: &str) -> Result<Self, &'static str> {
        if !valid_token(x) || !valid_token(y) {
            return Err("invalid constant");
        }
        Ok(Self {
            predicate,
            args: [x.into(), y.into()],
        })
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Rule {
    head: Atom,
    body: Vec<Atom>,
}

impl Rule {
    pub fn new(head: Atom, body: Vec<Atom>) -> Result<Self, &'static str> {
        if body.is_empty() {
            return Err("empty rule body");
        }
        Ok(Self { head, body })
    }
}

#[derive(Debug, Eq, PartialEq)]
pub struct Snapshot {
    version: u64,
    facts: BTreeSet<Atom>,
    rules: Vec<Rule>,
}

impl Snapshot {
    pub fn new(version: u64, facts: BTreeSet<Atom>, rules: Vec<Rule>) -> Arc<Self> {
        Arc::new(Self {
            version,
            facts,
            rules,
        })
    }
}

#[derive(Clone, Debug)]
pub enum Edit {
    Add(Atom),
    Delete(Atom),
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum RevisionError {
    Empty,
    Exhausted,
    MissingFact,
    VersionOverflow,
}

impl Snapshot {
    /// Apply a batch in order. No mutation of the original snapshot, even on error.
    /// A successful nonempty batch increments the version once (including no-op adds).
    /// max_edits is an operation count, not a bound on snapshot clone bytes.
    pub fn revise(&self, edits: &[Edit], max_edits: usize) -> Result<Arc<Self>, RevisionError> {
        if edits.is_empty() {
            return Err(RevisionError::Empty);
        }
        if edits.len() > max_edits {
            return Err(RevisionError::Exhausted);
        }
        let version = self
            .version
            .checked_add(1)
            .ok_or(RevisionError::VersionOverflow)?;
        let mut facts = self.facts.clone();
        for edit in edits {
            match edit {
                Edit::Add(atom) => {
                    facts.insert(atom.clone());
                }
                Edit::Delete(atom) => {
                    if !facts.remove(atom) {
                        return Err(RevisionError::MissingFact);
                    }
                }
            }
        }
        Ok(Self::new(version, facts, self.rules.clone()))
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Step {
    Fact(Atom),
    Rule {
        atom: Atom,
        rule: usize,
        premises: Vec<usize>,
    },
}

impl Step {
    fn atom(&self) -> &Atom {
        match self {
            Self::Fact(atom) | Self::Rule { atom, .. } => atom,
        }
    }
}

#[derive(Clone, Debug)]
pub struct Proof {
    pub snapshot: Arc<Snapshot>,
    pub steps: Vec<Step>,
}

#[derive(Clone, Copy, Debug)]
pub struct Limits {
    pub fuel: usize,
    pub nodes: usize,
}

#[derive(Debug)]
pub enum Outcome {
    Candidate(Proof),
    Nonderived,
    Unknown,
}

fn charge(fuel: &mut usize) -> bool {
    if *fuel == 0 {
        return false;
    }
    *fuel -= 1;
    true
}

/// Untrusted deterministic producer. Fuel counts seeds, rule visits and body
/// visits; nodes counts proof steps. This is not a byte or time bound.
pub fn derive(snapshot: &Arc<Snapshot>, query: &Atom, limits: Limits) -> Outcome {
    let mut fuel = limits.fuel;
    let mut steps = Vec::new();
    let mut seen = BTreeMap::new();
    for fact in &snapshot.facts {
        if !charge(&mut fuel) || steps.len() >= limits.nodes {
            return Outcome::Unknown;
        }
        seen.insert(fact.clone(), steps.len());
        steps.push(Step::Fact(fact.clone()));
        if fact == query {
            return Outcome::Candidate(Proof {
                snapshot: Arc::clone(snapshot),
                steps,
            });
        }
    }
    loop {
        let before = steps.len();
        for (i, rule) in snapshot.rules.iter().enumerate() {
            if !charge(&mut fuel) {
                return Outcome::Unknown;
            }
            if seen.contains_key(&rule.head) {
                continue;
            }
            let mut refs = Vec::new();
            for premise in &rule.body {
                if !charge(&mut fuel) {
                    return Outcome::Unknown;
                }
                match seen.get(premise) {
                    Some(index) => refs.push(*index),
                    None => break,
                }
            }
            if refs.len() != rule.body.len() {
                continue;
            }
            if steps.len() >= limits.nodes {
                return Outcome::Unknown;
            }
            seen.insert(rule.head.clone(), steps.len());
            steps.push(Step::Rule {
                atom: rule.head.clone(),
                rule: i,
                premises: refs,
            });
            if &rule.head == query {
                return Outcome::Candidate(Proof {
                    snapshot: Arc::clone(snapshot),
                    steps,
                });
            }
        }
        if before == steps.len() {
            return Outcome::Nonderived;
        }
    }
}

/// Check every step against immutable knowledge, without calling the producer.
/// In-process binding is exact structural equality, not a portable digest.
/// Fuel counts proof steps and references, not snapshot comparison or bytes.
pub fn verify(snapshot: &Snapshot, query: &Atom, proof: &Proof, limits: Limits) -> bool {
    // Usually the same object, which needs no comparison.
    let same = std::ptr::eq(snapshot, proof.snapshot.as_ref());
    if !(same || snapshot == proof.snapshot.as_ref())
        || proof.steps.is_empty()
        || proof.steps.len() > limits.nodes
    {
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
