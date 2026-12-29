//! In-process trust records for the ground kernel (#71) and for theorems
//! admitted by the Lean executor (#73, `lean_exec::admit_lean`). No
//! persistence, external authority, or claim about real-world truth.
//! Bootstrap before untrusted inputs; never give the capability to learners.
pub mod revalidation;
pub mod revision;

use crate::{verify, Atom, Limits, Proof, Rule, Snapshot, Step};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{Arc, Mutex, OnceLock};

/// N17: neither publicly constructible nor cloneable.
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::TrustedKernel;
/// let _ = TrustedKernel { next: std::sync::Mutex::new(0) };
/// ```
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::TrustedKernel;
/// fn copy(k: &TrustedKernel) { let _: TrustedKernel = k.clone(); }
/// ```
pub struct TrustedKernel {
    next: Mutex<u64>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct TheoryId(u64);

impl TheoryId {
    /// Display value only. Equal numbers from another kernel or process do
    /// not establish the same theory.
    pub fn value(self) -> u64 {
        self.0
    }
}

/// N19
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::CalibrationId;
/// let _: CalibrationId = "unknown".into();
/// ```
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct CalibrationId(u64);

#[derive(Debug)]
pub struct Theory {
    id: TheoryId,
    axioms: BTreeSet<Atom>,
    rules: BTreeMap<Atom, BTreeSet<Vec<Atom>>>,
}

impl Theory {
    pub fn id(&self) -> TheoryId {
        self.id
    }
    pub(crate) fn axiom_atoms(&self) -> &BTreeSet<Atom> {
        &self.axioms
    }
    /// Approved rules in a fixed order: by head, then by body.
    pub(crate) fn approved_rules(&self) -> impl Iterator<Item = (&Atom, &Vec<Atom>)> {
        self.rules
            .iter()
            .flat_map(|(head, bodies)| bodies.iter().map(move |body| (head, body)))
    }
    fn approves(&self, rule: &Rule) -> bool {
        self.rules
            .get(&rule.head)
            .is_some_and(|bodies| bodies.contains(&rule.body))
    }
}

impl TrustedKernel {
    pub fn bootstrap() -> Option<Self> {
        static STARTED: OnceLock<()> = OnceLock::new();
        STARTED.set(()).ok()?;
        Some(Self {
            next: Mutex::new(0),
        })
    }
    fn issue(&self) -> Option<u64> {
        let mut n = self.next.lock().ok()?;
        *n = n.checked_add(1)?;
        Some(*n)
    }
    pub fn register_calibration(&self) -> Option<CalibrationId> {
        self.issue().map(CalibrationId)
    }
    pub fn theory(&self, axioms: BTreeSet<Atom>, rules: Vec<Rule>) -> Option<Theory> {
        let mut t = Theory {
            id: TheoryId(self.issue()?),
            axioms,
            rules: BTreeMap::new(),
        };
        for rule in rules {
            t.rules.entry(rule.head).or_default().insert(rule.body);
        }
        Some(t)
    }
    pub fn axiom(&self, theory: &Theory, atom: &Atom) -> Option<AxiomCert> {
        theory.axioms.contains(atom).then(|| AxiomCert {
            theory: theory.id,
            atom: atom.clone(),
        })
    }
}

/// N5
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::AxiomCert;
/// use logistream_semantic_kernel::{Atom, epistemic::Theory};
/// fn forge(t: &Theory, atom: Atom) -> AxiomCert {
///     AxiomCert { theory: t.id(), atom }
/// }
/// ```
#[derive(Clone, Debug)]
pub struct AxiomCert {
    theory: TheoryId,
    atom: Atom,
}

/// N5
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::ProvenCert;
/// use logistream_semantic_kernel::{Atom, Proof, epistemic::Theory};
/// fn forge(t: &Theory, atom: Atom, proof: Proof) -> ProvenCert {
///     ProvenCert { theory: t.id(), atom, snapshot: proof.snapshot, axioms: Default::default(),
///         empirical: Default::default(), rules: vec![], unapproved: vec![], verifier: todo!() }
/// }
/// ```
///
/// N5 for the Lean path: a receipt cannot be written down either.
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::LeanReceipt;
/// let _ = LeanReceipt { envelope_sha256: String::new() };
/// ```
#[derive(Clone, Debug)]
pub struct ProvenCert {
    theory: TheoryId,
    atom: Atom,
    /// Snapshot at admission; certainty is bound to it for every verifier.
    snapshot: Arc<Snapshot>,
    axioms: BTreeSet<Atom>,
    empirical: BTreeSet<Atom>,
    rules: Vec<Rule>,
    unapproved: Vec<Rule>,
    verifier: Verifier,
}

/// Which trusted check issued a certificate, with its evidence.
#[derive(Clone, Debug)]
enum Verifier {
    Horn(Proof),
    Lean(Box<LeanReceipt>),
}

/// What the Lean executor checked for one certificate (#73): evidence to run
/// the check again, not an authority. Only `lean_exec::admit_lean` makes one.
#[derive(Clone, Debug)]
pub struct LeanReceipt {
    pub(crate) envelope_sha256: String,
    pub(crate) toolchain: String,
    pub(crate) toolchain_sha256: String,
    pub(crate) artifact_module: String,
    pub(crate) artifact_sha256: String,
    pub(crate) theorem: String,
    pub(crate) check: String,
    pub(crate) statement: String,
    pub(crate) standard_axioms: BTreeSet<String>,
    pub(crate) modules: Vec<String>,
    pub(crate) report: String,
    pub(crate) steps: Vec<crate::lean_exec::Step>,
}

impl LeanReceipt {
    /// Digest of the envelope, the allowed axioms and the limits.
    pub fn envelope_sha256(&self) -> &str {
        &self.envelope_sha256
    }
    /// Toolchain name and the SHA-256 of its pinned manifest.
    pub fn toolchain(&self) -> (&str, &str) {
        (&self.toolchain, &self.toolchain_sha256)
    }
    /// Module and SHA-256 of the artifact source.
    pub fn artifact(&self) -> (&str, &str) {
        (&self.artifact_module, &self.artifact_sha256)
    }
    /// The theorem and the check constant, both rechecked against
    /// [`Self::statement`].
    pub fn declarations(&self) -> (&str, &str) {
        (&self.theorem, &self.check)
    }
    pub fn statement(&self) -> &str {
        &self.statement
    }
    /// Standard axioms the proof uses, each allowed by the profile.
    pub fn standard_axioms(&self) -> &BTreeSet<String> {
        &self.standard_axioms
    }
    /// `<module> <path in the sandbox>` of each loaded module outside `Init`.
    pub fn modules(&self) -> &[String] {
        &self.modules
    }
    /// The audit report that was judged.
    pub fn report(&self) -> &str {
        &self.report
    }
    /// Every step, with its output, attempts and earlier crashes.
    pub fn steps(&self) -> &[crate::lean_exec::Step] {
        &self.steps
    }
}

impl ProvenCert {
    /// For `lean_exec::admit_lean` only, after every step passed. All rules
    /// come from the theory (`rule_<k>`), so none is unapproved.
    pub(crate) fn from_lean(
        theory: &Theory,
        snapshot: &Arc<Snapshot>,
        atom: &Atom,
        axioms: BTreeSet<Atom>,
        rules: Vec<Rule>,
        empirical: BTreeSet<Atom>,
        receipt: LeanReceipt,
    ) -> Self {
        Self {
            theory: theory.id,
            atom: atom.clone(),
            snapshot: Arc::clone(snapshot),
            axioms,
            empirical,
            rules,
            unapproved: Vec::new(),
            verifier: Verifier::Lean(Box::new(receipt)),
        }
    }
    pub fn verifier(&self) -> &'static str {
        match self.verifier {
            Verifier::Horn(_) => "ground::verify/v1",
            Verifier::Lean(_) => "lean_exec::admit_lean/v1",
        }
    }
    /// The checked Horn proof; `None` for a Lean certificate.
    pub fn proof(&self) -> Option<&Proof> {
        match &self.verifier {
            Verifier::Horn(p) => Some(p),
            Verifier::Lean(_) => None,
        }
    }
    /// The Lean receipt; `None` for a Horn certificate.
    pub fn lean(&self) -> Option<&LeanReceipt> {
        match &self.verifier {
            Verifier::Horn(_) => None,
            Verifier::Lean(r) => Some(r),
        }
    }
    pub fn axioms(&self) -> &BTreeSet<Atom> {
        &self.axioms
    }
    pub fn empirical(&self) -> &BTreeSet<Atom> {
        &self.empirical
    }
    pub fn rules(&self) -> impl Iterator<Item = &Rule> {
        self.rules.iter()
    }
    pub fn unapproved(&self) -> impl Iterator<Item = &Rule> {
        self.unapproved.iter()
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Reject {
    WrongSnapshot,
    Exhausted,
    Invalid,
}

/// Limits count submitted steps and premise references, not snapshot equality,
/// copying, registry lookup, allocation or wall time. Never accept a prefix.
pub fn admit(
    _: &TrustedKernel,
    theory: &Theory,
    snapshot: &Arc<Snapshot>,
    query: &Atom,
    proof: &Proof,
    limits: Limits,
) -> Result<ProvenCert, Reject> {
    if snapshot != &proof.snapshot {
        return Err(Reject::WrongSnapshot);
    }
    let n = proof.steps.len();
    if n > limits.nodes || n > limits.fuel {
        return Err(Reject::Exhausted);
    }
    let mut remaining = limits.fuel - n;
    for step in &proof.steps {
        if let Step::Rule { premises, .. } = step {
            remaining = remaining
                .checked_sub(premises.len())
                .ok_or(Reject::Exhausted)?;
        }
    }
    if !verify(snapshot, query, proof, limits) {
        return Err(Reject::Invalid);
    }
    // verify checked every step, including unused padding. Only the last
    // step's dependency cone contributes assumptions to this conclusion.
    let (mut axioms, mut empirical) = (BTreeSet::new(), BTreeSet::new());
    let mut used = BTreeSet::new();
    let mut needed = vec![false; n];
    needed[n - 1] = true;
    for (i, step) in proof.steps.iter().enumerate().rev() {
        if !needed[i] {
            continue;
        }
        match step {
            Step::Fact(a) => {
                if theory.axioms.contains(a) {
                    axioms.insert(a.clone());
                } else {
                    empirical.insert(a.clone());
                }
            }
            Step::Rule { rule, premises, .. } => {
                used.insert(*rule);
                for &p in premises {
                    needed[p] = true;
                }
            }
        }
    }
    let rules: Vec<Rule> = used.iter().map(|&i| snapshot.rules[i].clone()).collect();
    let unapproved = rules
        .iter()
        .filter(|r| !theory.approves(r))
        .cloned()
        .collect();
    Ok(ProvenCert {
        theory: theory.id,
        atom: query.clone(),
        snapshot: Arc::clone(&proof.snapshot),
        axioms,
        empirical,
        rules,
        unapproved,
        verifier: Verifier::Horn(proof.clone()),
    })
}

/// N11: an uncalibrated score does not authorize any upgrade.
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::{Interval, Score};
/// let _: Interval = Score(1.0).into();
/// ```
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::{Confidence, Score};
/// let _: Confidence = Score(1.0).into();
/// ```
pub struct Score(pub f64);

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Interval {
    lower: f64,
    upper: f64,
}

impl Interval {
    pub fn new(lower: f64, upper: f64) -> Option<Self> {
        if !lower.is_finite() || !upper.is_finite() || lower < 0.0 || upper > 1.0 || lower > upper {
            return None;
        }
        Some(Self {
            lower: lower + 0.0,
            upper: upper + 0.0,
        })
    }
    pub fn bounds(self) -> (f64, f64) {
        (self.lower, self.upper)
    }
}

#[derive(Clone, Debug)]
pub struct Belief {
    pub atom: Atom,
    pub tick: u64,
    pub calibration: CalibrationId,
    pub evidence: String,
    pub interval: Interval,
}

impl Belief {
    /// Set intersection only. This neither pools evidence nor calibrates it.
    pub fn intersection(&self, other: &Self) -> Option<Interval> {
        if self.atom != other.atom
            || self.tick != other.tick
            || self.calibration != other.calibration
        {
            return None;
        }
        Interval::new(
            self.interval.lower.max(other.interval.lower),
            self.interval.upper.min(other.interval.upper),
        )
    }
}

/// Neither external text nor a probability can become a proof.
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::ProvenCert;
/// let _: ProvenCert = "verified".into();
/// ```
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::{Belief, AxiomCert};
/// fn promote(b: Belief) -> AxiomCert { b.into() }
/// ```
#[derive(Clone, Debug)]
pub enum Confidence {
    Axiomatic(AxiomCert),
    Proven(Arc<ProvenCert>),
    Probabilistic(Belief),
    Unknown,
}

impl Confidence {
    pub fn is_certain(&self, t: &Theory, s: &Snapshot) -> bool {
        match self {
            Self::Axiomatic(a) => a.theory == t.id,
            Self::Proven(p) => {
                p.theory == t.id
                    // Usually the same object, which needs no comparison.
                    && (std::ptr::eq(p.snapshot.as_ref(), s) || p.snapshot.as_ref() == s)
                    && p.empirical.is_empty()
                    && p.unapproved.is_empty()
            }
            Self::Probabilistic(_) | Self::Unknown => false,
        }
    }
    pub fn atom(&self) -> Option<&Atom> {
        match self {
            Self::Axiomatic(a) => Some(&a.atom),
            Self::Proven(p) => Some(&p.atom),
            Self::Probabilistic(b) => Some(&b.atom),
            Self::Unknown => None,
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Status {
    Observed,
    Reported,
    Verified,
    Inferred,
    Hypothesis,
    Unknown,
    Refuted,
}

#[derive(Clone, Debug)]
pub struct Record {
    pub proposition_id: String,
    pub atom: Atom,
    pub source: String,
    pub evidence: String,
    pub dependencies: BTreeSet<Atom>,
    pub scope: String,
    pub observed_at: u64,
    pub version: u64,
    pub expiry: String,
    pub status: Status,
}

/// N13: immutable historical record, not a write capability.
/// ```compile_fail
/// use logistream_semantic_kernel::epistemic::Claim;
/// fn change(c: &mut Claim) { c.record().version = 0; }
/// ```
#[derive(Clone, Debug)]
pub struct Claim {
    record: Record,
    theory: TheoryId,
    confidence: Confidence,
}

impl Claim {
    pub fn new(t: &Theory, s: &Snapshot, record: Record, confidence: Confidence) -> Option<Self> {
        if [
            &record.proposition_id,
            &record.scope,
            &record.source,
            &record.evidence,
            &record.expiry,
        ]
        .iter()
        .any(|x| x.trim().is_empty())
            || confidence.atom().is_some_and(|a| a != &record.atom)
        {
            return None;
        }
        let certain = confidence.is_certain(t, s);
        if matches!(
            (record.status, certain),
            (Status::Verified, false) | (Status::Refuted, true)
        ) {
            return None;
        }
        let aligned = match &confidence {
            Confidence::Axiomatic(a) => {
                a.theory == t.id
                    && record.dependencies.len() == 1
                    && record.dependencies.contains(&a.atom)
            }
            Confidence::Proven(p) => {
                p.theory == t.id && p.snapshot.as_ref() == s && record.dependencies == p.axioms
            }
            Confidence::Probabilistic(b) => {
                b.tick == record.observed_at && b.evidence == record.evidence
            }
            Confidence::Unknown => true,
        };
        aligned.then_some(Self {
            record,
            theory: t.id,
            confidence,
        })
    }
    pub fn record(&self) -> &Record {
        &self.record
    }
    pub fn theory(&self) -> TheoryId {
        self.theory
    }
    pub fn original(&self) -> &Confidence {
        &self.confidence
    }
    /// Formal certainty only, within the recorded scope. This does not
    /// evaluate expiry predicates or authorize a write to a store (#74).
    pub fn current(&self, t: &Theory, s: &Snapshot) -> Confidence {
        match &self.confidence {
            c @ (Confidence::Axiomatic(_) | Confidence::Proven(_)) if !c.is_certain(t, s) => {
                Confidence::Unknown
            }
            c => c.clone(),
        }
    }
    /// Revalidate a successor without mutating this record or changing its scope.
    pub fn revise(
        &self,
        t: &Theory,
        s: &Snapshot,
        mut next: Record,
        c: Confidence,
    ) -> Option<Self> {
        if next.proposition_id != self.record.proposition_id
            || next.atom != self.record.atom
            || next.scope != self.record.scope
            || next.expiry != self.record.expiry
        {
            return None;
        }
        next.version = self.record.version.checked_add(1)?;
        Self::new(t, s, next, c)
    }
}

/// The capability shared by all unit tests of this process.
#[cfg(test)]
pub(crate) fn test_kernel() -> &'static TrustedKernel {
    static KERNEL: OnceLock<TrustedKernel> = OnceLock::new();
    KERNEL.get_or_init(|| TrustedKernel::bootstrap().expect("bootstrapped only here"))
}
