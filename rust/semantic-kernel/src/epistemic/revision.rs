//! Append-only evidence with revisable conclusions, in process (#74 stage 1,
//! docs/evidence-revision-contract.md).
//!
//! Two layers keep one witness per derivable atom: the certain layer starts
//! from the axioms, the supported layer also from the active evidence. A
//! revision removes the witnesses that depended on what was lost, then looks
//! only at rules that could restore or extend the closure. Witnesses are a
//! cache, not an authority: [`EvidenceBase::ask`] admits a proof against the
//! current theory and snapshot every time.
//!
//! [`journal`] stores the commits. [`proofs`] keeps submitted Lean proofs and
//! the certificates issued for them. [`chance`] bounds probabilities. No
//! performance claim.
pub mod chance;
pub mod journal;
pub mod proofs;

use super::{admit, Confidence, ProvenCert, Reject, Theory, TrustedKernel};
use crate::{Atom, Limits, Proof, Rule, Snapshot, Step};
use chance::{Bounds, Range};
use proofs::{LeanSubmission, ProofId, Proofs};
use std::cmp::Ordering;
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::sync::Arc;

/// Identity of one base. Compared by address, never by content.
struct Owner;

/// Position of a record in its base, in order of recording. Internal only.
type Local = usize;

/// Handle of one evidence record, bound to the base that issued it. Every
/// other base refuses it, also a past view from [`EvidenceBase::at`].
#[derive(Clone)]
pub struct EvidenceId {
    owner: Arc<Owner>,
    local: Local,
}

impl EvidenceId {
    /// Position in the history of its base. For the same record in a past
    /// view, pass it to [`EvidenceBase::evidence_id`] of that view.
    pub fn value(&self) -> usize {
        self.local
    }
    /// Within one base this orders by position.
    fn key(&self) -> (Local, *const Owner) {
        (self.local, Arc::as_ptr(&self.owner))
    }
}

impl PartialEq for EvidenceId {
    fn eq(&self, other: &Self) -> bool {
        self.key() == other.key()
    }
}

impl Eq for EvidenceId {}

impl PartialOrd for EvidenceId {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for EvidenceId {
    fn cmp(&self, other: &Self) -> Ordering {
        self.key().cmp(&other.key())
    }
}

impl fmt::Debug for EvidenceId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "EvidenceId({})", self.local)
    }
}

/// One report about an atom, as recorded.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Evidence {
    /// ID of the raw record, unique in the whole history. A resent record is
    /// refused, so it neither counts twice nor revives after a withdrawal.
    pub origin: String,
    pub atom: Atom,
    /// Active while the clock is below this tick; `None` never expires.
    pub expires_at: Option<u64>,
}

/// A verifier whose certificates can carry an answer.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Verifier {
    /// `ground::verify/v1`, run for every answer.
    Horn,
    /// `lean_exec::admit_lean/v1`, run once per certificate.
    Lean,
}

/// Whether a verifier may carry answers.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Standing {
    Accepted,
    Retired,
}

/// One entry of a commit.
#[derive(Clone, Debug)]
pub enum Change {
    Support(Evidence),
    /// A report against the atom. It removes no support and proves nothing.
    Dispute(Evidence),
    /// A report that the probability of the atom lies in this range, in the
    /// probability space of the current calibration. It supports no
    /// conclusion; see [`EvidenceBase::estimate`].
    Assess(Evidence, Range),
    /// Start a new calibration. It ends the effect of every earlier
    /// [`Change::Assess`]. The records stay.
    Calibrate,
    /// Ends the effect of evidence from an earlier commit. The record stays.
    Withdraw(EvidenceId),
    Clock(u64),
    Theory(Arc<Theory>),
    /// Retiring [`Verifier::Lean`] drops its certificates. Accepting it again
    /// brings none back; the proofs have to be checked again.
    Verifier(Verifier, Standing),
    /// Keep a Lean proof for checking. It concludes nothing by itself.
    Proof(Arc<LeanSubmission>),
    /// Stop using a Lean proof from an earlier commit. The record stays.
    WithdrawProof(ProofId),
}

/// Why a commit was refused. A refused commit changes nothing.
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum ReviseError {
    /// The writer saw another revision than the current one.
    Conflict {
        current: usize,
    },
    Empty,
    BlankOrigin,
    DuplicateOrigin,
    /// Not issued by this base.
    UnknownEvidence(EvidenceId),
    AlreadyWithdrawn(EvidenceId),
    /// The clock must move forward.
    ClockNotAdvanced,
    /// Not issued by this base.
    UnknownProof(ProofId),
    ProofAlreadyWithdrawn(ProofId),
}

impl fmt::Display for ReviseError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Conflict { current } => write!(f, "the current revision is {current}"),
            Self::Empty => write!(f, "empty commit"),
            Self::BlankOrigin => write!(f, "blank origin"),
            Self::DuplicateOrigin => write!(f, "origin already recorded"),
            Self::UnknownEvidence(id) => write!(f, "evidence {} is not from this base", id.local),
            Self::AlreadyWithdrawn(id) => write!(f, "evidence {} already withdrawn", id.local),
            Self::ClockNotAdvanced => write!(f, "the clock must move forward"),
            Self::UnknownProof(id) => write!(f, "proof {} is not from this base", id.value()),
            Self::ProofAlreadyWithdrawn(id) => write!(f, "proof {} already withdrawn", id.value()),
        }
    }
}

impl std::error::Error for ReviseError {}

/// What removed a witness or a Lean certificate.
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Cause {
    Withdrawn(EvidenceId),
    Expired(EvidenceId),
    AxiomRemoved(Atom),
    RuleRemoved(Rule),
    /// Probability bounds only: a new calibration began.
    Recalibrated,
    /// Lean certificates only: another theory, which still has every axiom
    /// and rule that the proof used. Checking it again may succeed.
    TheoryReplaced,
    /// Lean certificates only.
    VerifierRetired,
    /// Lean certificates only.
    ProofWithdrawn,
}

/// Effect of one commit on the witnesses.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Report {
    pub revision: usize,
    /// IDs of the supports, disputes and assessments of this commit, in its order.
    pub recorded: Vec<EvidenceId>,
    /// Atoms whose witness in the certain layer was removed, with one cause
    /// each. The atom may have another witness by now; ask again.
    pub certain: BTreeMap<Atom, Cause>,
    /// The same for the supported layer.
    pub supported: BTreeMap<Atom, Cause>,
    /// Atoms whose lower probability bound was removed, with one cause each.
    /// The atom may have another bound by now.
    pub bounds: BTreeMap<Atom, Cause>,
    /// IDs of the proofs of this commit, in its order.
    pub filed: Vec<ProofId>,
    /// Lean proofs whose certificate was dropped, or kept but without use
    /// because a hypothesis lost its last active evidence.
    pub proofs: BTreeMap<ProofId, Cause>,
    /// Rules and premises looked at after the removal.
    pub fuel_used: usize,
    /// False if fuel ran out; continue with [`EvidenceBase::settle`].
    pub settled: bool,
}

/// Why no conclusion is given.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Hold {
    /// Rederivation is unfinished.
    Pending,
    /// `ground::verify/v1` is retired and no Lean certificate applies.
    VerifierRetired,
    /// The limits of this query do not cover the proof with its evidence and
    /// disputes.
    Exhausted,
    /// The kernel refused the proof built from the witnesses (a defect).
    Refused,
    /// A Lean certificate applies, but the finished search did not find its
    /// conclusion. One of the two verifiers has a defect.
    Disagreement,
    /// Assessments that can bear on the query contradict each other.
    Inconsistent,
}

#[derive(Clone, Debug)]
pub enum Verdict {
    /// Certain in the current theory, whatever the evidence says.
    Certain(Arc<ProvenCert>),
    /// Derivable under the empirical premises listed with all their active
    /// evidence. The number of records says nothing about independence.
    Supported {
        cert: Arc<ProvenCert>,
        evidence: BTreeMap<Atom, BTreeSet<EvidenceId>>,
    },
    /// Not derivable now. Never evidence for the negation.
    NotDerived,
    Unknown(Hold),
}

/// The state of a base that an answer belongs to.
#[derive(Clone)]
struct Stamp {
    owner: Arc<Owner>,
    revision: usize,
    generation: u64,
}

impl Stamp {
    fn is(&self, other: &Self) -> bool {
        Arc::ptr_eq(&self.owner, &other.owner)
            && self.revision == other.revision
            && self.generation == other.generation
    }
}

/// Answer for one state of one base.
#[derive(Clone)]
pub struct Answer {
    stamp: Stamp,
    query: Atom,
    verdict: Verdict,
    disputes: BTreeSet<EvidenceId>,
}

impl fmt::Debug for Answer {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Answer")
            .field("revision", &self.stamp.revision)
            .field("query", &self.query)
            .field("verdict", &self.verdict)
            .field("disputes", &self.disputes)
            .finish_non_exhaustive()
    }
}

impl Answer {
    pub fn revision(&self) -> usize {
        self.stamp.revision
    }
    pub fn query(&self) -> &Atom {
        &self.query
    }
    /// Check [`EvidenceBase::is_current`] before using a kept answer.
    pub fn verdict(&self) -> &Verdict {
        &self.verdict
    }
    /// Active disputes against the query or an atom of its proof.
    pub fn disputes(&self) -> &BTreeSet<EvidenceId> {
        &self.disputes
    }
}

/// Head and body of an approved rule, shared by the indexes.
type RuleKey = Arc<(Atom, Vec<Atom>)>;
type AtomIndex<T> = BTreeMap<Atom, BTreeSet<T>>;

fn unlink<T: Ord>(index: &mut AtomIndex<T>, atom: &Atom, value: &T) {
    if let Some(set) = index.get_mut(atom) {
        set.remove(value);
        if set.is_empty() {
            index.remove(atom);
        }
    }
}

/// Approved rules with their position in the snapshot.
struct Rules {
    position: BTreeMap<RuleKey, usize>,
    by_head: AtomIndex<RuleKey>,
    by_premise: AtomIndex<RuleKey>,
}

impl Rules {
    fn new(theory: &Theory) -> Self {
        let mut rules = Self {
            position: BTreeMap::new(),
            by_head: BTreeMap::new(),
            by_premise: BTreeMap::new(),
        };
        for (i, (head, body)) in theory.approved_rules().enumerate() {
            let key: RuleKey = Arc::new((head.clone(), body.clone()));
            rules
                .by_head
                .entry(head.clone())
                .or_default()
                .insert(Arc::clone(&key));
            for premise in body {
                rules
                    .by_premise
                    .entry(premise.clone())
                    .or_default()
                    .insert(Arc::clone(&key));
            }
            rules.position.insert(key, i);
        }
        rules
    }
}

enum Witness {
    Base,
    Rule(RuleKey),
}

/// Difference between two states, for one layer.
#[derive(Default)]
struct Delta<'a> {
    lost: Vec<(Atom, Cause)>,
    gained: Vec<Atom>,
    lost_rules: Vec<&'a RuleKey>,
    gained_rules: Vec<&'a RuleKey>,
}

/// One witness per derivable atom. A rule witness is added only when all its
/// premises have one, so the witnesses are acyclic.
#[derive(Default)]
struct Layer {
    witnesses: BTreeMap<Atom, Witness>,
    /// Premise to the heads whose witness uses it.
    used_by: AtomIndex<Atom>,
    pending: BTreeSet<RuleKey>,
}

impl Layer {
    fn schedule(&mut self, index: &AtomIndex<RuleKey>, atom: &Atom) {
        if let Some(keys) = index.get(atom) {
            self.pending.extend(keys.iter().cloned());
        }
    }

    fn insert(&mut self, rules: &Rules, atom: &Atom, witness: Witness) {
        if let Witness::Rule(key) = &witness {
            for premise in &key.1 {
                self.used_by
                    .entry(premise.clone())
                    .or_default()
                    .insert(atom.clone());
            }
        }
        self.witnesses.insert(atom.clone(), witness);
        self.schedule(&rules.by_premise, atom);
    }

    /// Remove every witness that rests on something lost. Always complete:
    /// no fuel limit can leave an unsupported witness behind.
    fn invalidate(&mut self, delta: &Delta<'_>) -> BTreeMap<Atom, Cause> {
        let mut queue: Vec<(Atom, Cause)> = Vec::new();
        for (atom, cause) in &delta.lost {
            if matches!(self.witnesses.get(atom), Some(Witness::Base)) {
                queue.push((atom.clone(), cause.clone()));
            }
        }
        for &key in &delta.lost_rules {
            self.pending.remove(key);
            if matches!(self.witnesses.get(&key.0), Some(Witness::Rule(k)) if k == key) {
                let rule = Rule {
                    head: key.0.clone(),
                    body: key.1.clone(),
                };
                queue.push((key.0.clone(), Cause::RuleRemoved(rule)));
            }
        }
        let mut removed = BTreeMap::new();
        while let Some((atom, cause)) = queue.pop() {
            let Some(witness) = self.witnesses.remove(&atom) else {
                continue;
            };
            if let Witness::Rule(key) = witness {
                for premise in &key.1 {
                    unlink(&mut self.used_by, premise, &atom);
                }
            }
            for head in self.used_by.get(&atom).into_iter().flatten() {
                queue.push((head.clone(), cause.clone()));
            }
            removed.insert(atom, cause);
        }
        removed
    }

    /// `is_base` describes the new state.
    fn apply(
        &mut self,
        rules: &Rules,
        delta: &Delta<'_>,
        is_base: impl Fn(&Atom) -> bool,
    ) -> BTreeMap<Atom, Cause> {
        let removed = self.invalidate(delta);
        for atom in removed.keys() {
            if is_base(atom) {
                self.insert(rules, atom, Witness::Base);
            } else {
                self.schedule(&rules.by_head, atom);
            }
        }
        for atom in &delta.gained {
            if !self.witnesses.contains_key(atom) {
                self.insert(rules, atom, Witness::Base);
            }
        }
        self.pending
            .extend(delta.gained_rules.iter().map(|&key| Arc::clone(key)));
        removed
    }

    /// Visit pending rules; true when none is left.
    fn settle(&mut self, rules: &Rules, fuel: &mut usize) -> bool {
        while let Some(key) = self.pending.first() {
            let Some(rest) = fuel.checked_sub(1 + key.1.len()) else {
                return false;
            };
            *fuel = rest;
            let key = Arc::clone(key);
            self.pending.remove(&key);
            if !self.witnesses.contains_key(&key.0)
                && key.1.iter().all(|p| self.witnesses.contains_key(p))
            {
                let head = key.0.clone();
                self.insert(rules, &head, Witness::Rule(key));
            }
        }
        true
    }

    /// Proof steps for `query`, premises first. The limits are charged as in
    /// [`admit`], before an atom is expanded, so they also bound the search:
    /// at most `nodes` atoms and `fuel` atoms plus premises.
    fn steps(&self, rules: &Rules, query: &Atom, left: &mut Limits) -> Result<Vec<Step>, Hold> {
        let mut steps = Vec::new();
        let mut index: BTreeMap<&Atom, usize> = BTreeMap::new();
        // An atom is expanded once to push its premises, then emitted.
        let mut stack = vec![(query, false)];
        while let Some((atom, expanded)) = stack.pop() {
            if index.contains_key(atom) {
                continue;
            }
            let witness = self.witnesses.get(atom).ok_or(Hold::Refused)?;
            let premises: &[Atom] = match witness {
                Witness::Base => &[],
                Witness::Rule(key) => &key.1,
            };
            if !expanded {
                visit(left, 1 + premises.len())?;
            }
            let step = match witness {
                Witness::Base => Step::Fact(atom.clone()),
                Witness::Rule(key) if expanded => {
                    let found = premises.iter().map(|p| index.get(p).copied());
                    Step::Rule {
                        atom: atom.clone(),
                        rule: *rules.position.get(key).ok_or(Hold::Refused)?,
                        premises: found.collect::<Option<_>>().ok_or(Hold::Refused)?,
                    }
                }
                Witness::Rule(_) => {
                    stack.push((atom, true));
                    stack.extend(premises.iter().map(|p| (p, false)));
                    continue;
                }
            };
            index.insert(atom, steps.len());
            steps.push(step);
        }
        Ok(steps)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Side {
    For,
    Against,
    Chance(Range),
}

struct Entry {
    side: Side,
    evidence: Evidence,
    withdrawn: bool,
    /// Assessments only: made under an earlier calibration.
    outdated: bool,
}

impl Entry {
    fn active(&self, clock: u64) -> bool {
        !self.withdrawn && !self.outdated && self.evidence.expires_at.is_none_or(|t| clock < t)
    }
}

/// What a commit took away before anything replaced it.
#[derive(Default)]
struct Ended {
    lost: Vec<(Atom, Cause)>,
    /// Atoms with other assessments than before, and why one is gone.
    reassessed: BTreeMap<Atom, Option<Cause>>,
}

/// Active assessed ranges of one atom.
fn ranges<'a>(
    entries: &'a [Entry],
    assessments: &'a AtomIndex<Local>,
    atom: &Atom,
) -> impl Iterator<Item = Range> + 'a {
    let ids = assessments.get(atom).into_iter().flatten();
    ids.filter_map(|&id| match entries[id].side {
        Side::Chance(range) => Some(range),
        Side::For | Side::Against => None,
    })
}

/// Append-only evidence and the conclusions it currently supports.
///
/// Readers need only a shared reference. Writing needs the capability, a
/// unique reference and the revision the writer saw.
pub struct EvidenceBase<'k> {
    kernel: &'k TrustedKernel,
    owner: Arc<Owner>,
    initial: Arc<Theory>,
    commits: Vec<Vec<Change>>,
    /// Moves when answers may change within a revision: by a search step or
    /// an attached certificate. Either can also end a positive answer, if the
    /// two verifiers turn out to disagree.
    generation: u64,

    theory: Arc<Theory>,
    horn: Standing,
    proofs: Proofs,
    clock: u64,
    entries: Vec<Entry>,
    origins: BTreeSet<String>,
    /// Active evidence by atom, and evidence that will expire, by tick.
    supports: AtomIndex<Local>,
    disputes: AtomIndex<Local>,
    assessments: AtomIndex<Local>,
    expiring: BTreeMap<u64, Vec<Local>>,

    rules: Rules,
    certain: Layer,
    supported: Layer,
    bounds: Bounds,
    /// Snapshot of axioms and approved rules only.
    formal: Arc<Snapshot>,
}

/// The axioms and approved rules, without evidence.
fn formal(revision: usize, theory: &Theory) -> Arc<Snapshot> {
    let rules = theory.approved_rules().map(|(head, body)| Rule {
        head: head.clone(),
        body: body.clone(),
    });
    Snapshot::new(revision as u64, theory.axioms.clone(), rules.collect())
}

impl<'k> EvidenceBase<'k> {
    /// Revision 0: the theory without evidence, at clock 0. Its closure is
    /// still pending; call [`Self::settle`].
    pub fn new(kernel: &'k TrustedKernel, theory: Arc<Theory>) -> Self {
        let rules = Rules::new(&theory);
        let delta = Delta {
            gained: theory.axioms.iter().cloned().collect(),
            gained_rules: rules.position.keys().collect(),
            ..Delta::default()
        };
        let (mut certain, mut supported) = (Layer::default(), Layer::default());
        certain.apply(&rules, &delta, |_| false);
        supported.apply(&rules, &delta, |_| false);
        let mut bounds = Bounds::default();
        let axioms = theory.axioms.iter().map(|a| (a.clone(), None)).collect();
        bounds.update(&rules, &axioms, &[], &delta.gained_rules, |a| {
            Range::told(theory.axioms.contains(a), [])
        });
        Self {
            kernel,
            owner: Arc::new(Owner),
            initial: Arc::clone(&theory),
            commits: Vec::new(),
            generation: 0,
            formal: formal(0, &theory),
            theory,
            horn: Standing::Accepted,
            proofs: Proofs::new(),
            clock: 0,
            entries: Vec::new(),
            origins: BTreeSet::new(),
            supports: BTreeMap::new(),
            disputes: BTreeMap::new(),
            assessments: BTreeMap::new(),
            expiring: BTreeMap::new(),
            rules,
            certain,
            supported,
            bounds,
        }
    }

    /// Number of commits applied.
    pub fn revision(&self) -> usize {
        self.commits.len()
    }
    pub fn clock(&self) -> u64 {
        self.clock
    }
    pub fn theory(&self) -> &Theory {
        &self.theory
    }
    /// Every commit, oldest first.
    pub fn commits(&self) -> &[Vec<Change>] {
        &self.commits
    }
    /// Handle of the record at a position of this history.
    pub fn evidence_id(&self, position: usize) -> Option<EvidenceId> {
        (position < self.entries.len()).then(|| self.id(position))
    }
    /// The record as reported, also after its withdrawal or expiry. `None`
    /// for a handle of another base.
    pub fn evidence(&self, id: &EvidenceId) -> Option<&Evidence> {
        self.entry(id).map(|e| &e.evidence)
    }
    /// False for a handle of another base.
    pub fn is_active(&self, id: &EvidenceId) -> bool {
        self.entry(id).is_some_and(|e| e.active(self.clock))
    }

    fn id(&self, local: Local) -> EvidenceId {
        EvidenceId {
            owner: Arc::clone(&self.owner),
            local,
        }
    }

    /// The only way from a handle to a record: it checks the owner.
    fn entry(&self, id: &EvidenceId) -> Option<&Entry> {
        if !Arc::ptr_eq(&self.owner, &id.owner) {
            return None;
        }
        self.entries.get(id.local)
    }

    fn validate(&self, seen: usize, changes: &[Change]) -> Result<(), ReviseError> {
        if seen != self.revision() {
            return Err(ReviseError::Conflict {
                current: self.revision(),
            });
        }
        if changes.is_empty() {
            return Err(ReviseError::Empty);
        }
        let (mut origins, mut withdrawn) = (BTreeSet::new(), BTreeSet::new());
        let mut proofs = BTreeSet::new();
        let mut clock = self.clock;
        for change in changes {
            match change {
                Change::Support(e) | Change::Dispute(e) | Change::Assess(e, _) => {
                    if e.origin.trim().is_empty() {
                        return Err(ReviseError::BlankOrigin);
                    }
                    if self.origins.contains(&e.origin) || !origins.insert(&e.origin) {
                        return Err(ReviseError::DuplicateOrigin);
                    }
                }
                Change::Withdraw(id) => {
                    let entry = self.entry(id);
                    let entry = entry.ok_or_else(|| ReviseError::UnknownEvidence(id.clone()))?;
                    if entry.withdrawn || !withdrawn.insert(id) {
                        return Err(ReviseError::AlreadyWithdrawn(id.clone()));
                    }
                }
                Change::Clock(tick) => {
                    if *tick <= clock {
                        return Err(ReviseError::ClockNotAdvanced);
                    }
                    clock = *tick;
                }
                Change::WithdrawProof(id) => {
                    let filed = self.filed(id);
                    let filed = filed.ok_or_else(|| ReviseError::UnknownProof(id.clone()))?;
                    if filed.is_withdrawn() || !proofs.insert(id) {
                        return Err(ReviseError::ProofAlreadyWithdrawn(id.clone()));
                    }
                }
                Change::Theory(_) | Change::Verifier(..) | Change::Proof(_) | Change::Calibrate => {
                }
            }
        }
        Ok(())
    }

    /// End the effect of one active record.
    fn deactivate(&mut self, id: Local, cause: Cause, ended: &mut Ended) {
        let entry = &self.entries[id];
        let atom = &entry.evidence.atom;
        match entry.side {
            Side::For => {
                unlink(&mut self.supports, atom, &id);
                if !self.supports.contains_key(atom) {
                    ended.lost.push((atom.clone(), cause));
                }
            }
            Side::Against => unlink(&mut self.disputes, atom, &id),
            Side::Chance(_) => {
                unlink(&mut self.assessments, atom, &id);
                ended.reassessed.insert(atom.clone(), Some(cause));
            }
        }
    }

    /// Append one commit and update the conclusions.
    ///
    /// `seen` is the revision the writer based the changes on. Witnesses that
    /// lost their support are removed whatever `fuel` is; `fuel` bounds the
    /// search for replacements and new conclusions.
    ///
    /// # Errors
    ///
    /// The commit is refused as a whole, and nothing changes, if `seen` is
    /// not current or any change is invalid.
    pub fn revise(
        &mut self,
        _: &TrustedKernel,
        seen: usize,
        changes: Vec<Change>,
        mut fuel: usize,
    ) -> Result<Report, ReviseError> {
        self.validate(seen, &changes)?;
        // Nothing below can fail, so the commit applies completely.
        let budget = fuel;
        let first = self.entries.len();
        let first_proof = self.proofs.len();
        let mut dropped: BTreeMap<Local, Cause> = BTreeMap::new();
        // Atoms without support before this commit.
        let mut fresh: BTreeSet<Atom> = BTreeSet::new();
        let mut ended = Ended::default();
        let mut gained: BTreeSet<Atom> = BTreeSet::new();
        let mut theory = Arc::clone(&self.theory);
        for change in &changes {
            match change {
                Change::Support(e) => {
                    if !self.supports.contains_key(&e.atom)
                        && ended.lost.iter().all(|l| l.0 != e.atom)
                    {
                        fresh.insert(e.atom.clone());
                    }
                    self.record(Side::For, e);
                }
                Change::Dispute(e) => self.record(Side::Against, e),
                Change::Assess(e, range) => {
                    self.record(Side::Chance(*range), e);
                    ended.reassessed.entry(e.atom.clone()).or_default();
                }
                Change::Calibrate => {
                    for id in std::mem::take(&mut self.assessments)
                        .into_values()
                        .flatten()
                    {
                        self.entries[id].outdated = true;
                        let atom = self.entries[id].evidence.atom.clone();
                        ended.reassessed.insert(atom, Some(Cause::Recalibrated));
                    }
                }
                Change::Withdraw(id) => {
                    let active = self.is_active(id);
                    self.entries[id.local].withdrawn = true;
                    if active {
                        self.deactivate(id.local, Cause::Withdrawn(id.clone()), &mut ended);
                    }
                }
                Change::Clock(tick) => {
                    self.clock = *tick;
                    while let Some(due) = self.expiring.first_entry() {
                        if due.key() > tick {
                            break;
                        }
                        for id in due.remove() {
                            let entry = &self.entries[id];
                            if !entry.withdrawn && !entry.outdated {
                                let cause = Cause::Expired(self.id(id));
                                self.deactivate(id, cause, &mut ended);
                            }
                        }
                    }
                }
                Change::Theory(t) => theory = Arc::clone(t),
                Change::Verifier(Verifier::Horn, standing) => self.horn = *standing,
                Change::Verifier(Verifier::Lean, standing) => {
                    dropped.extend(self.proofs.set_standing(*standing));
                }
                Change::Proof(submission) => self.proofs.file(submission, &theory),
                Change::WithdrawProof(id) => {
                    if self.proofs.withdraw(id.value()) {
                        dropped.insert(id.value(), Cause::ProofWithdrawn);
                    }
                }
            }
            if let Change::Support(e) = change {
                if self.supports.contains_key(&e.atom) {
                    gained.insert(e.atom.clone());
                }
            }
        }
        self.commits.push(changes);

        let mut certain = Delta::default();
        let Ended {
            lost,
            mut reassessed,
        } = ended;
        // A later change of the same commit can undo a loss or a gain.
        let mut supported = Delta {
            lost,
            gained: gained.into_iter().collect(),
            ..Delta::default()
        };
        let old_rules;
        if !Arc::ptr_eq(&theory, &self.theory) {
            for atom in self.theory.axioms.difference(&theory.axioms) {
                let cause = Cause::AxiomRemoved(atom.clone());
                certain.lost.push((atom.clone(), cause.clone()));
                supported.lost.push((atom.clone(), cause));
            }
            reassessed.extend(
                certain
                    .lost
                    .iter()
                    .map(|(a, c)| (a.clone(), Some(c.clone()))),
            );
            certain.gained = theory
                .axioms
                .difference(&self.theory.axioms)
                .cloned()
                .collect();
            supported.gained.extend(certain.gained.iter().cloned());
            for atom in &certain.gained {
                reassessed.entry(atom.clone()).or_default();
            }
            old_rules = std::mem::replace(&mut self.rules, Rules::new(&theory));
            for delta in [&mut certain, &mut supported] {
                let (old, new) = (&old_rules.position, &self.rules.position);
                delta.lost_rules = old.keys().filter(|k| !new.contains_key(*k)).collect();
                delta.gained_rules = new.keys().filter(|k| !old.contains_key(*k)).collect();
            }
            self.formal = formal(self.commits.len(), &theory);
            dropped.extend(self.proofs.replace_theory(&theory));
            self.theory = theory;
        }
        let (axioms, supports) = (&self.theory.axioms, &self.supports);
        let is_base = |a: &Atom| axioms.contains(a) || supports.contains_key(a);
        supported.lost.retain(|(a, _)| !is_base(a));
        supported.gained.retain(is_base);
        for (atom, cause) in &supported.lost {
            if !fresh.contains(atom) {
                for proof in self.proofs.assuming(atom) {
                    dropped.entry(proof).or_insert_with(|| cause.clone());
                }
            }
        }
        let (entries, assessments) = (&self.entries, &self.assessments);
        let bounds = self.bounds.update(
            &self.rules,
            &reassessed,
            &certain.lost_rules,
            &certain.gained_rules,
            |a| Range::told(axioms.contains(a), ranges(entries, assessments, a)),
        );
        let certain = self
            .certain
            .apply(&self.rules, &certain, |a| axioms.contains(a));
        let supported = self.supported.apply(&self.rules, &supported, is_base);
        let settled = self.settle(&mut fuel);
        Ok(Report {
            revision: self.revision(),
            recorded: (first..self.entries.len()).map(|i| self.id(i)).collect(),
            certain,
            supported,
            bounds,
            filed: (first_proof..self.proofs.len())
                .map(|i| ProofId::new(self.id(i)))
                .collect(),
            proofs: dropped
                .into_iter()
                .map(|(i, cause)| (ProofId::new(self.id(i)), cause))
                .collect(),
            fuel_used: budget - fuel,
            settled,
        })
    }

    fn record(&mut self, side: Side, evidence: &Evidence) {
        let id = self.entries.len();
        let entry = Entry {
            side,
            evidence: evidence.clone(),
            withdrawn: false,
            outdated: false,
        };
        // A late report may already have expired; it is recorded only.
        if entry.active(self.clock) {
            let index = match side {
                Side::For => &mut self.supports,
                Side::Against => &mut self.disputes,
                Side::Chance(_) => &mut self.assessments,
            };
            index.entry(evidence.atom.clone()).or_default().insert(id);
            if let Some(tick) = evidence.expires_at {
                self.expiring.entry(tick).or_default().push(id);
            }
        }
        self.origins.insert(evidence.origin.clone());
        self.entries.push(entry);
    }

    /// Continue the search, taking what it uses from `fuel` (one per rule
    /// and per premise). True when both layers and the bounds are complete.
    ///
    /// A rule is visited whole: progress needs at least one more than the
    /// longest rule body.
    pub fn settle(&mut self, fuel: &mut usize) -> bool {
        if !self.is_settled() {
            self.generation += 1;
        }
        self.certain.settle(&self.rules, fuel)
            && self.supported.settle(&self.rules, fuel)
            && self.bounds.settle(&self.rules, fuel)
    }

    pub fn is_settled(&self) -> bool {
        self.is_searched() && self.bounds.is_settled()
    }

    /// Whether the search for conclusions is complete.
    fn is_searched(&self) -> bool {
        self.certain.pending.is_empty() && self.supported.pending.is_empty()
    }

    /// Answer from the current revision.
    ///
    /// A Horn proof is checked anew. A Lean certificate is used as issued, and
    /// only if the Horn verifier gives no answer or a weaker one.
    ///
    /// `limits` holds for the whole call. A Horn proof is charged once, as in
    /// [`admit`], for building and checking it. Fuel also pays for the Lean
    /// certificates of the query with their premises, for the axioms and rules
    /// of the one used, and for every evidence ID and dispute read, one unit
    /// each. Lean certificates come first, so that a Horn proof beyond the
    /// limits leaves their answer or a disagreement found with them. If the
    /// limits do not cover the certificates, or no answer at all, the verdict
    /// is [`Hold::Exhausted`] and no dispute is listed.
    pub fn ask(&self, query: &Atom, limits: Limits) -> Answer {
        let mut left = limits;
        // A disagreement is never hidden by the limits: the disputes of the
        // query, the only ones it lists, were paid for with the certificate.
        let mut paid = limits;
        let (verdict, disputes) = match self.ask_lean(query, &mut left) {
            Err(hold) => (Verdict::Unknown(hold), BTreeSet::new()),
            Ok(None) => self.ask_horn(query, &mut left),
            Ok(Some(lean)) => {
                let horn = self.ask_horn(query, &mut left);
                match self.compare(query, &horn.0, &lean.0) {
                    Ok(Preferred::Horn) => horn,
                    Ok(Preferred::Lean) => lean,
                    Err(hold) => self.complete(query, Verdict::Unknown(hold), &mut paid),
                }
            }
        };
        Answer {
            stamp: self.stamp(),
            query: query.clone(),
            disputes,
            verdict,
        }
    }

    /// `verdict` with its disputes, or `Exhausted` with none.
    fn complete(
        &self,
        query: &Atom,
        verdict: Verdict,
        left: &mut Limits,
    ) -> (Verdict, BTreeSet<EvidenceId>) {
        let disputes = match verdict {
            Verdict::Unknown(Hold::Exhausted) => Err(Hold::Exhausted),
            _ => self.disputes_behind(query, &verdict, left),
        };
        match disputes {
            Ok(disputes) => (verdict, disputes),
            Err(hold) => (Verdict::Unknown(hold), BTreeSet::new()),
        }
    }

    /// Active disputes of the query and of every atom its proof mentions. The
    /// proof is already paid for, the disputes are not.
    fn disputes_behind(
        &self,
        query: &Atom,
        verdict: &Verdict,
        left: &mut Limits,
    ) -> Result<BTreeSet<EvidenceId>, Hold> {
        if self.disputes.is_empty() {
            return Ok(BTreeSet::new());
        }
        let mut atoms = BTreeSet::from([query]);
        if let Verdict::Certain(cert) | Verdict::Supported { cert, .. } = verdict {
            atoms.extend(cert.axioms().iter().chain(cert.empirical()));
            for rule in cert.rules() {
                atoms.insert(&rule.head);
                atoms.extend(&rule.body);
            }
        }
        let mut disputes = BTreeSet::new();
        for ids in atoms.into_iter().filter_map(|a| self.disputes.get(a)) {
            burn(left, ids.len())?;
            disputes.extend(ids.iter().map(|&i| self.id(i)));
        }
        Ok(disputes)
    }

    /// The answer of the Lean certificate that applies, if there is one.
    /// `Err` if the limits do not cover it.
    fn ask_lean(
        &self,
        query: &Atom,
        left: &mut Limits,
    ) -> Result<Option<(Verdict, BTreeSet<EvidenceId>)>, Hold> {
        let Some(cert) = self.proofs.applying(query, &self.supports, left)? else {
            return Ok(None);
        };
        burn(left, cert.axioms().len())?;
        for rule in cert.rules() {
            burn(left, 1 + rule.body.len())?;
        }
        let verdict = self.grade(cert, &self.formal, left);
        match self.complete(query, verdict, left) {
            (Verdict::Unknown(Hold::Exhausted), _) => Err(Hold::Exhausted),
            answer => Ok(Some(answer)),
        }
    }

    fn ask_horn(&self, query: &Atom, left: &mut Limits) -> (Verdict, BTreeSet<EvidenceId>) {
        let verdict = self.prove(query, left).unwrap_or_else(Verdict::Unknown);
        self.complete(query, verdict, left)
    }

    fn prove(&self, query: &Atom, left: &mut Limits) -> Result<Verdict, Hold> {
        if self.horn == Standing::Retired {
            return Err(Hold::VerifierRetired);
        }
        let layers = [&self.certain, &self.supported];
        let Some(layer) = layers.into_iter().find(|l| l.witnesses.contains_key(query)) else {
            return if self.is_searched() {
                Ok(Verdict::NotDerived)
            } else {
                Err(Hold::Pending)
            };
        };
        // `admit` counts the same steps again, so what covers them here
        // covers them there.
        let limits = *left;
        let mut steps = layer.steps(&self.rules, query, left)?;
        let is_formal = |s: &Step| match s {
            Step::Fact(atom) => self.theory.axioms.contains(atom),
            Step::Rule { .. } => true,
        };
        let snapshot = if steps.iter().all(is_formal) {
            Arc::clone(&self.formal)
        } else {
            self.excerpt(&mut steps)?
        };
        let proof = Proof {
            snapshot: Arc::clone(&snapshot),
            steps,
        };
        match admit(self.kernel, &self.theory, &snapshot, query, &proof, limits) {
            Ok(cert) => Ok(self.grade(Arc::new(cert), &snapshot, left)),
            Err(Reject::Exhausted) => Err(Hold::Exhausted),
            Err(Reject::Invalid | Reject::WrongSnapshot) => Err(Hold::Refused),
        }
    }

    /// A snapshot of only the facts and rules that `steps` use, which are
    /// renumbered for it. Its size is that of the proof, however much else the
    /// base holds. It vouches for nothing: `admit` compares the axioms and
    /// rules with the theory, and `grade` the other facts with the evidence.
    fn excerpt(&self, steps: &mut [Step]) -> Result<Arc<Snapshot>, Hold> {
        let mut facts = BTreeSet::new();
        let mut rules = Vec::new();
        let mut renumbered = BTreeMap::new();
        for step in steps {
            match step {
                Step::Fact(atom) => {
                    facts.insert(atom.clone());
                }
                Step::Rule { rule, .. } => {
                    let used = self.formal.rules.get(*rule).ok_or(Hold::Refused)?;
                    *rule = *renumbered.entry(*rule).or_insert_with(|| {
                        rules.push(used.clone());
                        rules.len() - 1
                    });
                }
            }
        }
        Ok(Snapshot::new(self.revision() as u64, facts, rules))
    }

    /// What a certificate for `snapshot` says under the active evidence.
    fn grade(&self, cert: Arc<ProvenCert>, snapshot: &Snapshot, left: &mut Limits) -> Verdict {
        if Confidence::Proven(Arc::clone(&cert)).is_certain(&self.theory, snapshot) {
            return Verdict::Certain(cert);
        }
        let mut evidence = BTreeMap::new();
        for atom in cert.empirical() {
            let Some(ids) = self.supports.get(atom) else {
                return Verdict::Unknown(Hold::Refused);
            };
            if let Err(hold) = burn(left, ids.len()) {
                return Verdict::Unknown(hold);
            }
            evidence.insert(atom.clone(), ids.iter().map(|&i| self.id(i)).collect());
        }
        // Without a premise it should have been certain.
        if evidence.is_empty() || cert.unapproved().next().is_some() {
            return Verdict::Unknown(Hold::Refused);
        }
        Verdict::Supported { cert, evidence }
    }

    /// Which of two answers is the stronger. The least model of the axioms,
    /// the rules and the evidence satisfies the whole prelude, so Lean proves
    /// no atom that a finished search lacks. If it seems to, neither is given.
    fn compare(&self, query: &Atom, horn: &Verdict, lean: &Verdict) -> Result<Preferred, Hold> {
        let layer = match lean {
            Verdict::Certain(_) => &self.certain,
            _ => &self.supported,
        };
        let finished = self.horn == Standing::Accepted && self.is_searched();
        if finished && !layer.witnesses.contains_key(query) {
            return Err(Hold::Disagreement);
        }
        Ok(match (horn, lean) {
            (Verdict::Unknown(Hold::Refused), _) => Preferred::Horn,
            (Verdict::Unknown(_), _) | (Verdict::Supported { .. }, Verdict::Certain(_)) => {
                Preferred::Lean
            }
            _ => Preferred::Horn,
        })
    }

    /// True only for an answer given by this base at this revision, with no
    /// search or attached certificate since.
    pub fn is_current(&self, answer: &Answer) -> bool {
        answer.stamp.is(&self.stamp())
    }

    fn stamp(&self) -> Stamp {
        Stamp {
            owner: Arc::clone(&self.owner),
            revision: self.revision(),
            generation: self.generation,
        }
    }

    /// Rebuild a past revision from the commits, as a separate base whose
    /// answers are never current here. `None` for a future revision. The
    /// result is unsettled; replay itself does no rule search.
    pub fn at(&self, capability: &TrustedKernel, revision: usize) -> Option<EvidenceBase<'k>> {
        let commits = self.commits.get(..revision)?;
        let mut past = Self::new(self.kernel, Arc::clone(&self.initial));
        for (i, changes) in commits.iter().enumerate() {
            let mut changes = changes.clone();
            for change in &mut changes {
                // The same position names the same record in the replay.
                match change {
                    Change::Withdraw(id) => *id = past.evidence_id(id.local)?,
                    Change::WithdrawProof(id) => *id = past.proof_id(id.value())?,
                    _ => {}
                }
            }
            past.revise(capability, i, changes, 0).ok()?;
        }
        Some(past)
    }
}

/// Which verifier's answer to give.
enum Preferred {
    Horn,
    Lean,
}

/// Take one node and `fuel` from what is left for a whole query.
fn visit(left: &mut Limits, fuel: usize) -> Result<(), Hold> {
    left.nodes = left.nodes.checked_sub(1).ok_or(Hold::Exhausted)?;
    burn(left, fuel)
}

fn burn(left: &mut Limits, fuel: usize) -> Result<(), Hold> {
    left.fuel = left.fuel.checked_sub(fuel).ok_or(Hold::Exhausted)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{epistemic::TheoryId, Predicate};

    fn atom(i: usize) -> Atom {
        Atom::new(Predicate::Parent, &format!("n{i}"), "x").unwrap()
    }

    /// R20. The far end of the chain has no witness, so a search that gets
    /// there reports `Refused`. One that stops at its limits never does.
    #[test]
    fn limits_stop_the_search_before_the_end_of_a_deep_chain() {
        const DEPTH: usize = 1_000;
        let theory = Theory {
            id: TheoryId(0),
            axioms: [atom(0)].into(),
            rules: (1..=DEPTH)
                .map(|i| (atom(i), [vec![atom(i - 1)]].into()))
                .collect(),
        };
        let rules = Rules::new(&theory);
        let mut layer = Layer::default();
        let delta = Delta {
            gained: vec![atom(0)],
            gained_rules: rules.position.keys().collect(),
            ..Delta::default()
        };
        layer.apply(&rules, &delta, |_| false);
        let mut enough = usize::MAX;
        assert!(layer.settle(&rules, &mut enough));
        let run = |layer: &Layer, nodes, fuel| {
            let found = layer.steps(&rules, &atom(DEPTH), &mut Limits { fuel, nodes });
            found.map(|steps| steps.len())
        };
        // DEPTH rules with one premise each, and one fact.
        let (nodes, fuel) = (DEPTH + 1, 2 * DEPTH + 1);
        assert_eq!(run(&layer, nodes, fuel), Ok(nodes));
        assert_eq!(run(&layer, nodes - 1, fuel), Err(Hold::Exhausted));
        assert_eq!(run(&layer, nodes, fuel - 1), Err(Hold::Exhausted));

        layer.witnesses.remove(&atom(0));
        assert_eq!(run(&layer, nodes, fuel), Err(Hold::Refused));
        for (nodes, fuel) in [
            (0, fuel),
            (1, fuel),
            (DEPTH - 1, fuel),
            (nodes, 0),
            (nodes, 3),
        ] {
            assert_eq!(run(&layer, nodes, fuel), Err(Hold::Exhausted));
        }
    }
}
