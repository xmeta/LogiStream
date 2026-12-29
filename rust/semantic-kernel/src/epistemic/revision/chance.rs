//! Probability bounds that follow the evidence (#74 stage 3a,
//! docs/evidence-revision-contract.md), with the propagation rules of #72.
//!
//! All assessments of one calibration speak about one probability space, and
//! nothing is assumed independent. An approved rule is a certain implication:
//! its head is at least as probable as all its premises together, which is at
//! least `1 - sum(1 - lower)`. It says nothing about the head from above.
use super::{ranges, unlink, AtomIndex, Cause, EvidenceBase, EvidenceId, Hold};
use super::{RuleKey, Rules, Stamp, Standing};
use crate::{Atom, Limits};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::sync::Arc;

/// Certainty, in the unit of [`Range`]. With one unit for every number, the
/// sums and differences here are exact.
pub const ONE: u64 = 1_000_000_000;

/// A closed probability range in billionths, not empty.
///
/// Round outward when converting to it: the lower end down, the upper end up.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Range {
    lower: u64,
    upper: u64,
}

impl Range {
    /// `None` unless `lower <= upper <= ONE`.
    pub fn new(lower: u64, upper: u64) -> Option<Self> {
        (lower <= upper && upper <= ONE).then_some(Self { lower, upper })
    }

    pub fn bounds(self) -> (u64, u64) {
        (self.lower, self.upper)
    }

    /// Both bounds of an atom from what is said about itself. The lower one is
    /// above the upper one if the reports contradict each other.
    pub(super) fn told(is_axiom: bool, reports: impl IntoIterator<Item = Self>) -> (u64, u64) {
        let start = (if is_axiom { ONE } else { 0 }, ONE);
        reports
            .into_iter()
            .fold(start, |(l, u), r| (l.max(r.lower), u.min(r.upper)))
    }
}

/// What the evidence says about the probability of an atom.
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Finding {
    /// The assessments that the bounds rest on. Neither end turns into a
    /// conclusion, not even a lower end of [`ONE`].
    Within {
        range: Range,
        evidence: BTreeSet<EvidenceId>,
    },
    Unknown(Hold),
}

/// Finding for one state of one base.
#[derive(Clone)]
pub struct Estimate {
    stamp: Stamp,
    query: Atom,
    finding: Finding,
    disputes: BTreeSet<EvidenceId>,
}

impl fmt::Debug for Estimate {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Estimate")
            .field("revision", &self.stamp.revision)
            .field("query", &self.query)
            .field("finding", &self.finding)
            .field("disputes", &self.disputes)
            .finish_non_exhaustive()
    }
}

impl Estimate {
    pub fn revision(&self) -> usize {
        self.stamp.revision
    }
    pub fn query(&self) -> &Atom {
        &self.query
    }
    /// Check [`EvidenceBase::is_current_estimate`] before using a kept one.
    pub fn finding(&self) -> &Finding {
        &self.finding
    }
    /// Active disputes against the query or an atom that its lower bound
    /// rests on. They change no bound.
    pub fn disputes(&self) -> &BTreeSet<EvidenceId> {
        &self.disputes
    }
}

/// Take one node and `fuel` from what is left for a whole estimate.
fn visit(left: &mut Limits, fuel: usize) -> Result<(), Hold> {
    left.nodes = left.nodes.checked_sub(1).ok_or(Hold::Exhausted)?;
    burn(left, fuel)
}

fn burn(left: &mut Limits, fuel: usize) -> Result<(), Hold> {
    left.fuel = left.fuel.checked_sub(fuel).ok_or(Hold::Exhausted)?;
    Ok(())
}

/// Where a lower bound comes from.
enum Source {
    /// An axiom or an assessment of the atom itself.
    Told,
    Rule(RuleKey),
}

struct Bound {
    lower: u64,
    source: Source,
}

/// `1 - sum(1 - lower)` over the distinct premises, or 0.
fn together(premises: &[Atom], lower: impl Fn(&Atom) -> u64) -> u64 {
    let distinct: BTreeSet<&Atom> = premises.iter().collect();
    distinct
        .into_iter()
        .fold(ONE, |rest, a| rest.saturating_sub(ONE - lower(a)))
}

/// The best lower bound of every atom that has a positive one.
///
/// A rule never gives its head more than the least of its premises. So a bound
/// that rises never rests on the atom itself, and visiting the highest offers
/// first finds the best bounds, as in shortest path search.
#[derive(Default)]
pub(super) struct Bounds {
    bounds: BTreeMap<Atom, Bound>,
    /// Premise to the heads whose bound uses it.
    used_by: AtomIndex<Atom>,
    /// Rules to visit, by what they offered when scheduled.
    pending: BTreeSet<(u64, RuleKey)>,
    /// Upper bounds below [`ONE`], told only.
    uppers: BTreeMap<Atom, u64>,
    /// Atoms with a lower bound above their upper one.
    conflicts: BTreeSet<Atom>,
}

impl Bounds {
    fn lower(&self, atom: &Atom) -> u64 {
        self.bounds.get(atom).map_or(0, |b| b.lower)
    }

    fn upper(&self, atom: &Atom) -> u64 {
        self.uppers.get(atom).copied().unwrap_or(ONE)
    }

    fn compare(&mut self, atom: &Atom) {
        if self.lower(atom) > self.upper(atom) {
            self.conflicts.insert(atom.clone());
        } else {
            self.conflicts.remove(atom);
        }
    }

    /// Schedule rules that offer their head more than it has. A rule that
    /// offers less now is scheduled again when a premise rises.
    fn schedule<'a>(&mut self, keys: impl IntoIterator<Item = &'a RuleKey>) {
        for key in keys {
            let offer = together(&key.1, |a| self.lower(a));
            if offer > self.lower(&key.0) {
                self.pending.insert((offer, Arc::clone(key)));
            }
        }
    }

    fn remove(&mut self, atom: &Atom) -> Option<Bound> {
        let bound = self.bounds.remove(atom)?;
        if let Source::Rule(key) = &bound.source {
            for premise in &key.1 {
                unlink(&mut self.used_by, premise, atom);
            }
        }
        Some(bound)
    }

    fn raise(&mut self, rules: &Rules, atom: &Atom, lower: u64, source: Source) {
        self.remove(atom);
        if let Source::Rule(key) = &source {
            for premise in &key.1 {
                let heads = self.used_by.entry(premise.clone()).or_default();
                heads.insert(atom.clone());
            }
        }
        self.bounds.insert(atom.clone(), Bound { lower, source });
        self.compare(atom);
        self.schedule(rules.by_premise.get(atom).into_iter().flatten());
    }

    /// Remove every bound that rests on something lost, whatever fuel is left,
    /// then note where to search. `told` describes the new state.
    pub(super) fn update(
        &mut self,
        rules: &Rules,
        reassessed: &BTreeMap<Atom, Option<Cause>>,
        lost_rules: &[&RuleKey],
        gained_rules: &[&RuleKey],
        told: impl Fn(&Atom) -> (u64, u64),
    ) -> BTreeMap<Atom, Cause> {
        let mut queue: Vec<(Atom, Cause)> = Vec::new();
        for (atom, cause) in reassessed {
            let bound = self.bounds.get(atom);
            let fell =
                bound.is_some_and(|b| matches!(b.source, Source::Told) && told(atom).0 < b.lower);
            if let (true, Some(cause)) = (fell, cause) {
                queue.push((atom.clone(), cause.clone()));
            }
        }
        for &key in lost_rules {
            let source = self.bounds.get(&key.0).map(|b| &b.source);
            if matches!(source, Some(Source::Rule(k)) if k == key) {
                let rule = crate::Rule {
                    head: key.0.clone(),
                    body: key.1.clone(),
                };
                queue.push((key.0.clone(), Cause::RuleRemoved(rule)));
            }
        }
        let mut removed = BTreeMap::new();
        while let Some((atom, cause)) = queue.pop() {
            if self.remove(&atom).is_none() {
                continue;
            }
            for head in self.used_by.get(&atom).into_iter().flatten() {
                queue.push((head.clone(), cause.clone()));
            }
            removed.insert(atom, cause);
        }
        for atom in removed.keys().chain(reassessed.keys()) {
            let (lower, upper) = told(atom);
            if upper < ONE {
                self.uppers.insert(atom.clone(), upper);
            } else {
                self.uppers.remove(atom);
            }
            if lower > self.lower(atom) {
                self.raise(rules, atom, lower, Source::Told);
            }
            self.compare(atom);
        }
        for atom in removed.keys() {
            self.schedule(rules.by_head.get(atom).into_iter().flatten());
        }
        self.schedule(gained_rules.iter().copied());
        removed
    }

    /// Visit pending rules; true when none is left.
    pub(super) fn settle(&mut self, rules: &Rules, fuel: &mut usize) -> bool {
        while let Some((_, key)) = self.pending.last() {
            let Some(rest) = fuel.checked_sub(1 + key.1.len()) else {
                return false;
            };
            *fuel = rest;
            let Some((_, key)) = self.pending.pop_last() else {
                return true;
            };
            // Scheduled before the rule or a premise was lost, or superseded.
            let offer = together(&key.1, |a| self.lower(a));
            if rules.position.contains_key(&key) && offer > self.lower(&key.0) {
                let head = key.0.clone();
                self.raise(rules, &head, offer, Source::Rule(key));
            }
        }
        true
    }

    pub(super) fn is_settled(&self) -> bool {
        self.pending.is_empty()
    }

    /// The atoms that the bound of `query` rests on, premises first, with the rule
    /// of those not told directly. Charged as the search for proofs.
    fn cone<'a>(
        &'a self,
        query: &'a Atom,
        left: &mut Limits,
    ) -> Result<Vec<(&'a Atom, Option<&'a RuleKey>)>, Hold> {
        let (mut found, mut seen) = (Vec::new(), BTreeSet::new());
        let mut stack = vec![(query, false)];
        while let Some((atom, expanded)) = stack.pop() {
            let key = match self.bounds.get(atom).map(|b| &b.source) {
                Some(Source::Rule(key)) => Some(key),
                Some(Source::Told) | None => None,
            };
            if expanded {
                found.push((atom, key));
                continue;
            }
            if !seen.insert(atom) {
                continue;
            }
            let premises = key.map_or(&[][..], |k| &k.1);
            visit(left, 1 + premises.len())?;
            stack.push((atom, true));
            stack.extend(premises.iter().map(|p| (p, false)));
        }
        Ok(found)
    }
}

/// Whether a conflict is at `query` or anywhere behind it, in any derivation.
/// So the answer does not depend on which derivation the search kept.
fn conflicts(
    rules: &Rules,
    conflicts: &BTreeSet<Atom>,
    query: &Atom,
    left: &mut Limits,
) -> Result<(), Hold> {
    if conflicts.is_empty() {
        return Ok(());
    }
    let mut seen = BTreeSet::from([query]);
    let mut stack = vec![query];
    while let Some(atom) = stack.pop() {
        if conflicts.contains(atom) {
            return Err(Hold::Inconsistent);
        }
        visit(left, 0)?;
        for key in rules.by_head.get(atom).into_iter().flatten() {
            burn(left, 1 + key.1.len())?;
            stack.extend(key.1.iter().filter(|p| seen.insert(p)));
        }
    }
    Ok(())
}

impl EvidenceBase<'_> {
    /// Bounds of the probability of `query` from the active assessments, the
    /// axioms and the approved rules.
    ///
    /// The bounds are computed again from the assessments along the kept
    /// derivation. They are safe, not the tightest possible.
    ///
    /// `limits` holds for the whole call. Every atom visited takes a node.
    /// Fuel pays for the atoms and premises of the derivation, for the rules
    /// and premises searched for contradictions, and for every assessment and
    /// dispute read, one unit each. Without enough, the finding is
    /// [`Hold::Exhausted`] and no dispute is listed.
    pub fn estimate(&self, query: &Atom, limits: Limits) -> Estimate {
        let mut left = limits;
        let mut atoms = BTreeSet::from([query]);
        let mut finding = if self.horn == Standing::Retired {
            Finding::Unknown(Hold::VerifierRetired)
        } else if !self.is_settled() {
            Finding::Unknown(Hold::Pending)
        } else {
            let sound = conflicts(&self.rules, &self.bounds.conflicts, query, &mut left);
            let cone = sound.and_then(|()| self.bounds.cone(query, &mut left));
            let found = cone.and_then(|cone| {
                atoms.extend(cone.iter().map(|(a, _)| *a));
                self.weigh(query, &cone, &mut left)
            });
            found.unwrap_or_else(Finding::Unknown)
        };
        let disputes = atoms.into_iter().filter_map(|a| self.disputes.get(a));
        let mut disputes: Vec<_> = disputes.collect();
        let count = disputes.iter().map(|ids| ids.len()).sum();
        if matches!(finding, Finding::Unknown(Hold::Exhausted)) || burn(&mut left, count).is_err() {
            finding = Finding::Unknown(Hold::Exhausted);
            disputes.clear();
        }
        Estimate {
            stamp: self.stamp(),
            query: query.clone(),
            finding,
            disputes: disputes
                .into_iter()
                .flatten()
                .map(|&i| self.id(i))
                .collect(),
        }
    }

    fn weigh(
        &self,
        query: &Atom,
        cone: &[(&Atom, Option<&RuleKey>)],
        left: &mut Limits,
    ) -> Result<Finding, Hold> {
        let mut lowers: BTreeMap<&Atom, u64> = BTreeMap::new();
        let mut upper = ONE;
        let mut evidence = BTreeSet::new();
        for &(atom, key) in cone {
            let ids = self.assessments.get(atom);
            burn(left, ids.map_or(0, BTreeSet::len))?;
            let told = ranges(&self.entries, &self.assessments, atom);
            let (mut lower, top) = Range::told(self.theory.axioms.contains(atom), told);
            if let Some(key) = key {
                if !self.rules.position.contains_key(key) {
                    return Err(Hold::Refused);
                }
                let offer = together(&key.1, |a| lowers.get(a).copied().unwrap_or(0));
                lower = lower.max(offer);
            }
            if lower != self.bounds.lower(atom) {
                return Err(Hold::Refused);
            }
            if atom == query {
                upper = top;
            }
            lowers.insert(atom, lower);
            evidence.extend(ids.into_iter().flatten().map(|&i| self.id(i)));
        }
        let lower = lowers.get(query).copied().unwrap_or(0);
        let range = Range::new(lower, upper).ok_or(Hold::Refused)?;
        Ok(Finding::Within { range, evidence })
    }

    /// As [`Self::is_current`].
    pub fn is_current_estimate(&self, estimate: &Estimate) -> bool {
        estimate.stamp.is(&self.stamp())
    }
}
