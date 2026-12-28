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
//! [`journal`] stores the commits. No Lean certificates, probabilities or
//! performance claim.
pub mod journal;

use super::{admit, Confidence, ProvenCert, Reject, Theory, TrustedKernel};
use crate::{Atom, Limits, Proof, Rule, Snapshot, Step};
use std::cmp::Ordering;
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::sync::{Arc, OnceLock};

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

/// Whether the built-in verifier `ground::verify/v1` may issue answers.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Verifier {
    Accepted,
    Retired,
}

/// One entry of a commit.
#[derive(Clone, Debug)]
pub enum Change {
    Support(Evidence),
    /// A report against the atom. It removes no support and proves nothing.
    Dispute(Evidence),
    /// Ends the effect of evidence from an earlier commit. The record stays.
    Withdraw(EvidenceId),
    Clock(u64),
    Theory(Arc<Theory>),
    Verifier(Verifier),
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
        }
    }
}

impl std::error::Error for ReviseError {}

/// What removed a witness.
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Cause {
    Withdrawn(EvidenceId),
    Expired(EvidenceId),
    AxiomRemoved(Atom),
    RuleRemoved(Rule),
}

/// Effect of one commit on the witnesses.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Report {
    pub revision: usize,
    /// IDs of the supports and disputes of this commit, in its order.
    pub recorded: Vec<EvidenceId>,
    /// Atoms whose witness in the certain layer was removed, with one cause
    /// each. The atom may have another witness by now; ask again.
    pub certain: BTreeMap<Atom, Cause>,
    /// The same for the supported layer.
    pub supported: BTreeMap<Atom, Cause>,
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
    VerifierRetired,
    /// The proof exceeds the limits of this query.
    Exhausted,
    /// The kernel refused the proof built from the witnesses (a defect).
    Refused,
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

/// Answer for one revision of one base.
#[derive(Clone)]
pub struct Answer {
    owner: Arc<Owner>,
    revision: usize,
    query: Atom,
    verdict: Verdict,
    disputes: BTreeSet<EvidenceId>,
}

impl fmt::Debug for Answer {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Answer")
            .field("revision", &self.revision)
            .field("query", &self.query)
            .field("verdict", &self.verdict)
            .field("disputes", &self.disputes)
            .finish_non_exhaustive()
    }
}

impl Answer {
    pub fn revision(&self) -> usize {
        self.revision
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
    fn steps(&self, rules: &Rules, query: &Atom, limits: Limits) -> Result<Vec<Step>, Hold> {
        let Limits {
            mut fuel,
            mut nodes,
        } = limits;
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
                nodes = nodes.checked_sub(1).ok_or(Hold::Exhausted)?;
                let rest = fuel
                    .checked_sub(1)
                    .and_then(|f| f.checked_sub(premises.len()));
                fuel = rest.ok_or(Hold::Exhausted)?;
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
}

struct Entry {
    side: Side,
    evidence: Evidence,
    withdrawn: bool,
}

impl Entry {
    fn active(&self, clock: u64) -> bool {
        !self.withdrawn && self.evidence.expires_at.is_none_or(|t| clock < t)
    }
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

    theory: Arc<Theory>,
    verifier: Verifier,
    clock: u64,
    entries: Vec<Entry>,
    origins: BTreeSet<String>,
    /// Active evidence by atom, and evidence that will expire, by tick.
    supports: AtomIndex<Local>,
    disputes: AtomIndex<Local>,
    expiring: BTreeMap<u64, Vec<Local>>,

    rules: Rules,
    certain: Layer,
    supported: Layer,
    /// Snapshot of axioms and approved rules only.
    formal: Arc<Snapshot>,
    /// The same with the active evidence, built by the first query needing it.
    world: OnceLock<Arc<Snapshot>>,
}

fn snapshot<'a>(
    revision: usize,
    theory: &'a Theory,
    evidence: impl Iterator<Item = &'a Atom>,
) -> Arc<Snapshot> {
    let facts = theory.axioms.iter().chain(evidence).cloned().collect();
    let rules = theory.approved_rules().map(|(head, body)| Rule {
        head: head.clone(),
        body: body.clone(),
    });
    Snapshot::new(revision as u64, facts, rules.collect())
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
        Self {
            kernel,
            owner: Arc::new(Owner),
            initial: Arc::clone(&theory),
            commits: Vec::new(),
            formal: snapshot(0, &theory, std::iter::empty()),
            world: OnceLock::new(),
            theory,
            verifier: Verifier::Accepted,
            clock: 0,
            entries: Vec::new(),
            origins: BTreeSet::new(),
            supports: BTreeMap::new(),
            disputes: BTreeMap::new(),
            expiring: BTreeMap::new(),
            rules,
            certain,
            supported,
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
        let mut clock = self.clock;
        for change in changes {
            match change {
                Change::Support(e) | Change::Dispute(e) => {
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
                Change::Theory(_) | Change::Verifier(_) => {}
            }
        }
        Ok(())
    }

    /// End the effect of one active record; true if its atom lost its last
    /// support.
    fn deactivate(&mut self, id: Local) -> bool {
        let entry = &self.entries[id];
        let atom = &entry.evidence.atom;
        match entry.side {
            Side::For => {
                unlink(&mut self.supports, atom, &id);
                !self.supports.contains_key(atom)
            }
            Side::Against => {
                unlink(&mut self.disputes, atom, &id);
                false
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
        let mut lost: Vec<(Atom, Cause)> = Vec::new();
        let mut gained: BTreeSet<Atom> = BTreeSet::new();
        let mut theory = Arc::clone(&self.theory);
        for change in &changes {
            match change {
                Change::Support(e) => self.record(Side::For, e),
                Change::Dispute(e) => self.record(Side::Against, e),
                Change::Withdraw(id) => {
                    let active = self.is_active(id);
                    self.entries[id.local].withdrawn = true;
                    if active && self.deactivate(id.local) {
                        let atom = self.entries[id.local].evidence.atom.clone();
                        lost.push((atom, Cause::Withdrawn(id.clone())));
                    }
                }
                Change::Clock(tick) => {
                    self.clock = *tick;
                    while let Some(due) = self.expiring.first_entry() {
                        if due.key() > tick {
                            break;
                        }
                        for id in due.remove() {
                            if !self.entries[id].withdrawn && self.deactivate(id) {
                                let atom = self.entries[id].evidence.atom.clone();
                                lost.push((atom, Cause::Expired(self.id(id))));
                            }
                        }
                    }
                }
                Change::Theory(t) => theory = Arc::clone(t),
                Change::Verifier(v) => self.verifier = *v,
            }
            if let Change::Support(e) = change {
                if self.supports.contains_key(&e.atom) {
                    gained.insert(e.atom.clone());
                }
            }
        }
        self.commits.push(changes);

        let mut certain = Delta::default();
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
            certain.gained = theory
                .axioms
                .difference(&self.theory.axioms)
                .cloned()
                .collect();
            supported.gained.extend(certain.gained.iter().cloned());
            old_rules = std::mem::replace(&mut self.rules, Rules::new(&theory));
            for delta in [&mut certain, &mut supported] {
                let (old, new) = (&old_rules.position, &self.rules.position);
                delta.lost_rules = old.keys().filter(|k| !new.contains_key(*k)).collect();
                delta.gained_rules = new.keys().filter(|k| !old.contains_key(*k)).collect();
            }
            self.formal = snapshot(self.commits.len(), &theory, std::iter::empty());
            self.theory = theory;
            self.world = OnceLock::new();
        }
        let (axioms, supports) = (&self.theory.axioms, &self.supports);
        let is_base = |a: &Atom| axioms.contains(a) || supports.contains_key(a);
        supported.lost.retain(|(a, _)| !is_base(a));
        supported.gained.retain(is_base);
        if !supported.lost.is_empty() || !supported.gained.is_empty() {
            self.world = OnceLock::new();
        }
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
        };
        // A late report may already have expired; it is recorded only.
        if entry.active(self.clock) {
            let index = match side {
                Side::For => &mut self.supports,
                Side::Against => &mut self.disputes,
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
    /// and per premise). True when both layers are complete.
    ///
    /// A rule is visited whole: progress needs at least one more than the
    /// longest rule body.
    pub fn settle(&mut self, fuel: &mut usize) -> bool {
        self.certain.settle(&self.rules, fuel) && self.supported.settle(&self.rules, fuel)
    }

    pub fn is_settled(&self) -> bool {
        self.certain.pending.is_empty() && self.supported.pending.is_empty()
    }

    /// Answer from the current revision, checking the proof anew.
    pub fn ask(&self, query: &Atom, limits: Limits) -> Answer {
        let mut atoms = BTreeSet::from([query]);
        let steps;
        let verdict = if self.verifier == Verifier::Retired {
            Verdict::Unknown(Hold::VerifierRetired)
        } else if let Some(layer) = [&self.certain, &self.supported]
            .into_iter()
            .find(|l| l.witnesses.contains_key(query))
        {
            let facts = if std::ptr::eq(layer, &self.certain) {
                &self.formal
            } else {
                self.world
                    .get_or_init(|| snapshot(self.revision(), &self.theory, self.supports.keys()))
            };
            match layer.steps(&self.rules, query, limits) {
                Err(hold) => Verdict::Unknown(hold),
                Ok(found) => {
                    let proof = Proof {
                        snapshot: Arc::clone(facts),
                        steps: found,
                    };
                    let verdict = self.verdict(query, &proof, limits);
                    steps = proof.steps;
                    atoms.extend(steps.iter().map(Step::atom));
                    verdict
                }
            }
        } else if self.is_settled() {
            Verdict::NotDerived
        } else {
            Verdict::Unknown(Hold::Pending)
        };
        let disputes = atoms.into_iter().filter_map(|a| self.disputes.get(a));
        Answer {
            owner: Arc::clone(&self.owner),
            revision: self.revision(),
            query: query.clone(),
            disputes: disputes.flatten().map(|&i| self.id(i)).collect(),
            verdict,
        }
    }

    fn verdict(&self, query: &Atom, proof: &Proof, limits: Limits) -> Verdict {
        let snapshot = &proof.snapshot;
        let cert = match admit(self.kernel, &self.theory, snapshot, query, proof, limits) {
            Ok(cert) => Arc::new(cert),
            Err(Reject::Exhausted) => return Verdict::Unknown(Hold::Exhausted),
            Err(Reject::Invalid | Reject::WrongSnapshot) => return Verdict::Unknown(Hold::Refused),
        };
        if Confidence::Proven(Arc::clone(&cert)).is_certain(&self.theory, snapshot) {
            return Verdict::Certain(cert);
        }
        let evidence: Option<BTreeMap<_, _>> = cert
            .empirical()
            .iter()
            .map(|a| {
                let ids = self.supports.get(a)?.iter().map(|&i| self.id(i));
                Some((a.clone(), ids.collect()))
            })
            .collect();
        match evidence {
            Some(evidence) if cert.unapproved().next().is_none() => {
                Verdict::Supported { cert, evidence }
            }
            _ => Verdict::Unknown(Hold::Refused),
        }
    }

    /// True only for an answer given by this base at this revision.
    pub fn is_current(&self, answer: &Answer) -> bool {
        Arc::ptr_eq(&self.owner, &answer.owner) && answer.revision == self.revision()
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
                if let Change::Withdraw(id) = change {
                    *id = past.evidence_id(id.local)?;
                }
            }
            past.revise(capability, i, changes, 0).ok()?;
        }
        Some(past)
    }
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
            let found = layer.steps(&rules, &atom(DEPTH), Limits { fuel, nodes });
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
