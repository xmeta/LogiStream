//! Lean proofs kept for checking, and the certificates issued for them (#74
//! stage 2b, docs/evidence-revision-contract.md).
//!
//! A submission is a record: it holds all that a check needs and concludes
//! nothing. Only a run of [`admit_lean`] against the current theory gives it a
//! certificate, which lives in memory and is dropped with that theory.
use super::{burn, unlink, AtomIndex, Cause, EvidenceBase, EvidenceId, Hold, Local, Standing};
use crate::epistemic::{ProvenCert, Theory, TrustedKernel};
use crate::lean::{
    check_numbered, generate, generate_numbered, sha256_hex, Generated, LeanEnvelope, LeanProfile,
    LeanReject, Limits,
};
use crate::lean_exec::{admit_lean, LeanTools};
use crate::{Atom, Limits as Search, Rule, Snapshot};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::io;
use std::sync::Arc;

/// Handle of one submitted proof, bound to the base that issued it, as
/// [`EvidenceId`] is for evidence. Neither kind converts into the other.
/// ```compile_fail,E0277
/// use logistream_semantic_kernel::epistemic::revision::{proofs::ProofId, EvidenceId};
/// fn confuse(id: EvidenceId) -> ProofId { id.into() }
/// ```
/// ```compile_fail,E0624
/// use logistream_semantic_kernel::epistemic::revision::{proofs::ProofId, EvidenceId};
/// fn confuse(id: EvidenceId) -> ProofId { ProofId::new(id) }
/// ```
#[derive(Clone, Eq, Ord, PartialEq, PartialOrd)]
pub struct ProofId(EvidenceId);

impl ProofId {
    /// `id` holds a position among the proofs, not among the evidence.
    pub(super) fn new(id: EvidenceId) -> Self {
        Self(id)
    }
    /// Position among the proofs of its base.
    pub fn value(&self) -> usize {
        self.0.value()
    }
}

impl fmt::Debug for ProofId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "ProofId({})", self.value())
    }
}

/// A Lean proof as submitted, with the policy to check it under. The policy
/// takes the toolchain and the dependencies from the envelope.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct LeanSubmission {
    pub query: Atom,
    pub hypotheses: Vec<Atom>,
    pub envelope: LeanEnvelope,
    /// Source of the artifact module.
    pub artifact: String,
    /// Standard axioms that the proof may use.
    pub standard_axioms: BTreeSet<String>,
    pub limits: Limits,
}

impl LeanSubmission {
    fn profile(&self, kernel: &TrustedKernel, theory: &Theory) -> Result<LeanProfile, LeanReject> {
        let allowed: Vec<&str> = self.standard_axioms.iter().map(String::as_str).collect();
        LeanProfile::new(
            kernel,
            theory,
            &self.envelope.toolchain,
            &self.envelope.toolchain_sha256,
            self.envelope.dependencies.clone(),
            &allowed,
            self.limits.clone(),
        )
        .ok_or(LeanReject::Mismatch)
    }
}

/// Why a proof cannot be checked or a checked proof cannot be used.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ProofError {
    /// Not issued by this base.
    Unknown,
    Withdrawn,
    VerifierRetired,
    /// The record does not pass the checks before a run, under the theory and
    /// number that it was submitted for.
    Rejected(LeanReject),
    /// The source names an axiom or rule that the current theory lacks.
    MissingPremise,
    /// The theory changed, or the verifier was retired, after the check began.
    Stale,
}

impl fmt::Display for ProofError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Unknown => write!(f, "the proof is not from this base"),
            Self::Withdrawn => write!(f, "the proof is withdrawn"),
            Self::VerifierRetired => write!(f, "the Lean verifier is retired"),
            Self::Rejected(e) => write!(f, "the submission is refused: {e:?}"),
            Self::MissingPremise => write!(f, "the theory lacks an axiom or rule of the proof"),
            Self::Stale => write!(f, "the check is out of date"),
        }
    }
}

impl std::error::Error for ProofError {}

pub(super) struct Filed {
    submission: Arc<LeanSubmission>,
    /// The theory in force where it was submitted: what its names refer to.
    theory: Arc<Theory>,
    withdrawn: bool,
    cert: Option<Arc<ProvenCert>>,
}

impl Filed {
    pub(super) fn is_withdrawn(&self) -> bool {
        self.withdrawn
    }
}

/// All submitted proofs. The indexes hold those with a certificate.
pub(super) struct Proofs {
    standing: Standing,
    /// Counts the times that all certificates were dropped.
    epoch: u64,
    filed: Vec<Filed>,
    by_query: AtomIndex<Local>,
    by_premise: AtomIndex<Local>,
}

impl Proofs {
    pub(super) fn new() -> Self {
        Self {
            standing: Standing::Accepted,
            epoch: 0,
            filed: Vec::new(),
            by_query: BTreeMap::new(),
            by_premise: BTreeMap::new(),
        }
    }

    pub(super) fn len(&self) -> usize {
        self.filed.len()
    }

    pub(super) fn file(&mut self, submission: &Arc<LeanSubmission>, theory: &Arc<Theory>) {
        self.filed.push(Filed {
            submission: Arc::clone(submission),
            theory: Arc::clone(theory),
            withdrawn: false,
            cert: None,
        });
    }

    fn detach(&mut self, id: Local) -> Option<Arc<ProvenCert>> {
        let filed = &mut self.filed[id];
        let cert = filed.cert.take()?;
        unlink(&mut self.by_query, &filed.submission.query, &id);
        for atom in cert.empirical() {
            unlink(&mut self.by_premise, atom, &id);
        }
        Some(cert)
    }

    /// True if it had a certificate.
    pub(super) fn withdraw(&mut self, id: Local) -> bool {
        self.filed[id].withdrawn = true;
        self.detach(id).is_some()
    }

    fn drop_all(&mut self, cause: impl Fn(&ProvenCert) -> Cause) -> BTreeMap<Local, Cause> {
        // Also ends the checks under way.
        self.epoch += 1;
        (0..self.filed.len())
            .filter_map(|id| Some((id, cause(&*self.detach(id)?))))
            .collect()
    }

    pub(super) fn set_standing(&mut self, standing: Standing) -> BTreeMap<Local, Cause> {
        self.standing = standing;
        match standing {
            Standing::Accepted => BTreeMap::new(),
            Standing::Retired => self.drop_all(|_| Cause::VerifierRetired),
        }
    }

    pub(super) fn replace_theory(&mut self, theory: &Theory) -> BTreeMap<Local, Cause> {
        self.drop_all(|cert| {
            let axiom = cert.axioms().difference(&theory.axioms).next();
            let rule = cert.rules().find(|r| !theory.approves(r));
            match (axiom, rule) {
                (Some(atom), _) => Cause::AxiomRemoved(atom.clone()),
                (None, Some(rule)) => Cause::RuleRemoved(Rule::clone(rule)),
                (None, None) => Cause::TheoryReplaced,
            }
        })
    }

    /// Proofs with a certificate that assumes `atom`.
    pub(super) fn assuming(&self, atom: &Atom) -> impl Iterator<Item = Local> + '_ {
        self.by_premise.get(atom).into_iter().flatten().copied()
    }

    /// A certificate for `query` whose premises all have active evidence, one
    /// without premises if possible. Every certificate for `query` takes one
    /// unit of fuel, and one more for each of its premises.
    pub(super) fn applying(
        &self,
        query: &Atom,
        supports: &AtomIndex<Local>,
        left: &mut Search,
    ) -> Result<Option<Arc<ProvenCert>>, Hold> {
        let mut best: Option<&Arc<ProvenCert>> = None;
        for &id in self.by_query.get(query).into_iter().flatten() {
            let Some(cert) = &self.filed[id].cert else {
                continue;
            };
            let premises = cert.empirical();
            burn(left, 1 + premises.len())?;
            if premises.iter().all(|a| supports.contains_key(a))
                && best.is_none_or(|b| premises.len() < b.empirical().len())
            {
                best = Some(cert);
            }
        }
        Ok(best.cloned())
    }
}

/// `source` for another prelude: the module gets its new name, and its axioms
/// and rules the names of the same axioms and rules. `None` if one is gone.
///
/// Text only. What the result proves is for Lean to say.
fn translate(source: &str, from: &Generated, to: &Generated) -> Option<String> {
    let mut out = String::with_capacity(source.len());
    let mut rest = source;
    while let Some(at) = rest.find(from.module()) {
        out.push_str(&rest[..at]);
        out.push_str(to.module());
        rest = &rest[at + from.module().len()..];
        let Some(member) = rest.strip_prefix('.') else {
            continue;
        };
        let end = member.find(|c: char| !c.is_alphanumeric() && c != '_');
        let (name, tail) = member.split_at(end.unwrap_or(member.len()));
        if let Some(origin) = from.axioms().get(&format!("{}.{name}", from.module())) {
            let (new, _) = to.axioms().iter().find(|(_, o)| *o == origin)?;
            out.push_str(&new[to.module().len()..]);
            rest = tail;
        }
    }
    out.push_str(rest);
    Some(out)
}

/// One proof prepared for the theory that was current. It holds no borrow of
/// the base, so commits can go on while Lean runs.
#[derive(Clone, Debug)]
pub struct Recheck {
    id: ProofId,
    epoch: u64,
    theory: Arc<Theory>,
    formal: Arc<Snapshot>,
    submission: LeanSubmission,
}

/// A proof that Lean accepted, for [`EvidenceBase::attach`].
#[derive(Clone, Debug)]
pub struct CheckedProof {
    id: ProofId,
    epoch: u64,
    cert: Arc<ProvenCert>,
}

impl CheckedProof {
    pub fn certificate(&self) -> &Arc<ProvenCert> {
        &self.cert
    }
}

impl Recheck {
    /// The submission as it will be checked: envelope and source name the
    /// current theory.
    pub fn submission(&self) -> &LeanSubmission {
        &self.submission
    }

    /// Run every step of [`admit_lean`].
    ///
    /// # Errors
    ///
    /// The outer error is an I/O failure of the executor, the inner one the
    /// refusal of the proof. Neither changes the base.
    pub fn run(
        &self,
        kernel: &TrustedKernel,
        tools: &LeanTools,
    ) -> io::Result<Result<CheckedProof, LeanReject>> {
        let LeanSubmission {
            query,
            hypotheses,
            envelope,
            artifact,
            ..
        } = &self.submission;
        let (theory, artifact) = (&self.theory, artifact.as_bytes());
        let profile = match self.submission.profile(kernel, theory) {
            Ok(profile) => profile,
            Err(e) => return Ok(Err(e)),
        };
        let cert = admit_lean(
            kernel,
            theory,
            &profile,
            &self.formal,
            query,
            hypotheses,
            envelope,
            artifact,
            tools,
        )?;
        Ok(cert.map(|cert| CheckedProof {
            id: self.id.clone(),
            epoch: self.epoch,
            cert: Arc::new(cert),
        }))
    }
}

impl EvidenceBase<'_> {
    /// Handle of the proof at a position of this history.
    pub fn proof_id(&self, position: usize) -> Option<ProofId> {
        (position < self.proofs.len()).then(|| ProofId::new(self.id(position)))
    }

    /// The only way from a handle to a proof: it checks the owner.
    pub(super) fn filed(&self, id: &ProofId) -> Option<&Filed> {
        if !Arc::ptr_eq(&self.owner, &id.0.owner) {
            return None;
        }
        self.proofs.filed.get(id.value())
    }

    /// The proof as submitted, also after its withdrawal.
    pub fn proof(&self, id: &ProofId) -> Option<&LeanSubmission> {
        self.filed(id).map(|f| &*f.submission)
    }

    /// The certificate for the current theory, if the proof has one. Its
    /// hypotheses need not have active evidence.
    pub fn certificate(&self, id: &ProofId) -> Option<&Arc<ProvenCert>> {
        self.filed(id)?.cert.as_ref()
    }

    /// Proofs in use that have no certificate.
    pub fn unchecked(&self) -> impl Iterator<Item = ProofId> + '_ {
        let filed = self.proofs.filed.iter().enumerate();
        filed
            .filter(|(_, f)| !f.withdrawn && f.cert.is_none())
            .map(|(i, _)| ProofId::new(self.id(i)))
    }

    /// Prepare a proof for checking against the current theory. The record
    /// must fit the theory and number it was submitted for; then its envelope
    /// and source are rewritten for the current ones.
    ///
    /// # Errors
    ///
    /// Any [`ProofError`] except [`ProofError::Stale`].
    pub fn recheck(&self, id: &ProofId) -> Result<Recheck, ProofError> {
        let filed = self.filed(id).ok_or(ProofError::Unknown)?;
        if filed.withdrawn {
            return Err(ProofError::Withdrawn);
        }
        if self.proofs.standing == Standing::Retired {
            return Err(ProofError::VerifierRetired);
        }
        let mut submission = LeanSubmission::clone(&filed.submission);
        let LeanSubmission {
            query,
            hypotheses,
            envelope,
            artifact,
            ..
        } = &mut submission;
        let old = &filed.theory;
        filed
            .submission
            .profile(self.kernel, old)
            .and_then(|profile| {
                let artifact = artifact.as_bytes();
                check_numbered(old, &profile, query, hypotheses, envelope, artifact).map(|_| ())
            })
            .map_err(ProofError::Rejected)?;
        let from = generate_numbered(old, envelope.theory, query, hypotheses);
        let to = generate(&self.theory, query, hypotheses);
        *artifact = translate(artifact, &from, &to).ok_or(ProofError::MissingPremise)?;
        envelope.theory = self.theory.id().value();
        envelope.prelude_sha256 = sha256_hex(to.prelude().as_bytes());
        envelope.statement = to.statement().into();
        envelope.statement_sha256 = sha256_hex(to.statement().as_bytes());
        envelope.artifact_sha256 = sha256_hex(artifact.as_bytes());
        Ok(Recheck {
            id: id.clone(),
            epoch: self.proofs.epoch,
            theory: Arc::clone(&self.theory),
            formal: Arc::clone(&self.formal),
            submission,
        })
    }

    /// Use the certificate of a checked proof from now on. The revision stays
    /// as it is, because nothing new was told, but earlier answers are no
    /// longer current.
    ///
    /// # Errors
    ///
    /// [`ProofError::Unknown`], [`ProofError::Withdrawn`] or
    /// [`ProofError::Stale`]; nothing changes.
    pub fn attach(&mut self, checked: CheckedProof) -> Result<(), ProofError> {
        let filed = self.filed(&checked.id).ok_or(ProofError::Unknown)?;
        if filed.withdrawn {
            return Err(ProofError::Withdrawn);
        }
        // Retiring the verifier or replacing the theory moves the epoch.
        if checked.epoch != self.proofs.epoch {
            return Err(ProofError::Stale);
        }
        let id = checked.id.value();
        let query = filed.submission.query.clone();
        self.generation += 1;
        let proofs = &mut self.proofs;
        proofs.detach(id);
        proofs.by_query.entry(query).or_default().insert(id);
        for atom in checked.cert.empirical() {
            let ids = proofs.by_premise.entry(atom.clone()).or_default();
            ids.insert(id);
        }
        proofs.filed[id].cert = Some(checked.cert);
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::epistemic::revision::{Change, Evidence, Hold, Report, ReviseError, Verdict};
    use crate::epistemic::{revision::Verifier, test_kernel, LeanReceipt};
    use crate::{Limits as Search, Predicate};

    const SEARCH: Search = Search {
        fuel: 1_000,
        nodes: 1_000,
    };
    const TOOLCHAIN: &str = "leanprover/lean4:v4.36.0";

    fn atom(x: &str) -> Atom {
        Atom::new(Predicate::Parent, x, "x").unwrap()
    }

    fn rule(head: &str, body: &[&str]) -> Rule {
        Rule::new(atom(head), body.iter().map(|b| atom(b)).collect()).unwrap()
    }

    fn theory(axioms: &[&str], rules: Vec<Rule>) -> Arc<Theory> {
        let axioms = axioms.iter().map(|a| atom(a)).collect();
        Arc::new(test_kernel().theory(axioms, rules).unwrap())
    }

    /// A base whose Horn verifier is retired, so only Lean can answer.
    fn lean_only(theory: Arc<Theory>) -> EvidenceBase<'static> {
        let mut base = EvidenceBase::new(test_kernel(), theory);
        revise(&mut base, vec![horn(Standing::Retired)]);
        base
    }

    fn horn(standing: Standing) -> Change {
        Change::Verifier(Verifier::Horn, standing)
    }

    fn lean(standing: Standing) -> Change {
        Change::Verifier(Verifier::Lean, standing)
    }

    fn revise(base: &mut EvidenceBase<'_>, changes: Vec<Change>) -> Report {
        let seen = base.revision();
        base.revise(test_kernel(), seen, changes, 1_000).unwrap()
    }

    fn support(origin: &str, x: &str, expires_at: Option<u64>) -> Change {
        Change::Support(Evidence {
            origin: origin.into(),
            atom: atom(x),
            expires_at,
        })
    }

    /// `@M` in the body stands for the prelude module.
    fn submission(theory: &Theory, query: &str, hypotheses: &[&str], body: &str) -> LeanSubmission {
        let query = atom(query);
        let hypotheses: Vec<Atom> = hypotheses.iter().map(|h| atom(h)).collect();
        let g = generate(theory, &query, &hypotheses);
        let m = g.module();
        let artifact = format!("import {m}\n\n{}\n", body.replace("@M", m));
        let envelope = LeanEnvelope {
            theory: theory.id().value(),
            toolchain: TOOLCHAIN.into(),
            toolchain_sha256: "0".repeat(64),
            dependencies: BTreeMap::new(),
            prelude_sha256: sha256_hex(g.prelude().as_bytes()),
            statement: g.statement().into(),
            statement_sha256: sha256_hex(g.statement().as_bytes()),
            artifact_module: "Proofs.Q".into(),
            artifact_sha256: sha256_hex(artifact.as_bytes()),
            theorem: "Proofs.q".into(),
            check: "LogiStreamCheck.check".into(),
        };
        LeanSubmission {
            query,
            hypotheses,
            envelope,
            artifact,
            standard_axioms: BTreeSet::new(),
            limits: Limits {
                wall_ms: 60_000,
                memory_bytes: 1 << 30,
                heartbeats: 200_000,
                output_bytes: 1 << 20,
            },
        }
    }

    fn file(base: &mut EvidenceBase<'_>, query: &str, hypotheses: &[&str]) -> ProofId {
        let submission = submission(base.theory(), query, hypotheses, "");
        let report = revise(base, vec![Change::Proof(Arc::new(submission))]);
        assert!(report.proofs.is_empty());
        report.filed[0].clone()
    }

    /// What a successful run returns, without running Lean. `tests/lean_exec.rs`
    /// has the real runs.
    fn pretend(recheck: &Recheck, axioms: &[&str], rules: Vec<Rule>) -> CheckedProof {
        let theory = &recheck.theory;
        let LeanSubmission {
            query, hypotheses, ..
        } = &recheck.submission;
        let given = |a: &&Atom| theory.axioms.contains(*a);
        let mut used: BTreeSet<Atom> = axioms.iter().map(|a| atom(a)).collect();
        used.extend(hypotheses.iter().filter(given).cloned());
        let empirical = hypotheses.iter().filter(|h| !given(h)).cloned().collect();
        let receipt = LeanReceipt {
            envelope_sha256: String::new(),
            toolchain: String::new(),
            toolchain_sha256: String::new(),
            artifact_module: String::new(),
            artifact_sha256: String::new(),
            theorem: String::new(),
            check: String::new(),
            statement: String::new(),
            standard_axioms: BTreeSet::new(),
            modules: Vec::new(),
            report: String::new(),
            steps: Vec::new(),
        };
        let formal = &recheck.formal;
        let cert = ProvenCert::from_lean(theory, formal, query, used, rules, empirical, receipt);
        CheckedProof {
            id: recheck.id.clone(),
            epoch: recheck.epoch,
            cert: Arc::new(cert),
        }
    }

    fn attach(base: &mut EvidenceBase<'_>, id: &ProofId, axioms: &[&str], rules: Vec<Rule>) {
        let checked = pretend(&base.recheck(id).unwrap(), axioms, rules);
        base.attach(checked).unwrap();
    }

    fn kind(base: &EvidenceBase<'_>, x: &str) -> char {
        match base.ask(&atom(x), SEARCH).verdict() {
            Verdict::Certain(_) => 'C',
            Verdict::Supported { .. } => 'S',
            Verdict::NotDerived => 'N',
            Verdict::Unknown(_) => 'U',
        }
    }

    fn q_from_a() -> Vec<Rule> {
        vec![rule("q", &["a"])]
    }

    #[test]
    fn r32_r33_only_an_attached_certificate_concludes_and_evidence_leaves_it() {
        let mut base = lean_only(theory(&["a"], q_from_a()));
        let id = file(&mut base, "q", &[]);
        assert_eq!(kind(&base, "q"), 'U');
        assert_eq!(base.unchecked().collect::<Vec<_>>(), vec![id.clone()]);
        attach(&mut base, &id, &["a"], q_from_a());
        assert_eq!(kind(&base, "q"), 'C');
        assert_eq!(base.unchecked().count(), 0);
        let report = revise(&mut base, vec![support("1", "b", None), Change::Clock(4)]);
        let dispute = Change::Dispute(Evidence {
            origin: "2".into(),
            atom: atom("a"),
            expires_at: None,
        });
        let disputed = revise(&mut base, vec![dispute]).recorded;
        assert!(report.proofs.is_empty());
        let answer = base.ask(&atom("q"), SEARCH);
        assert!(matches!(answer.verdict(), Verdict::Certain(c) if c.lean().is_some()));
        // R15 for a premise that only the certificate names.
        assert_eq!(answer.disputes(), &BTreeSet::from_iter(disputed));
        // Only the exact query: the certificate is no premise of others.
        assert_eq!(kind(&base, "a"), 'U');
        // With both verifiers, the Horn proof is the one given.
        revise(&mut base, vec![horn(Standing::Accepted)]);
        let answer = base.ask(&atom("q"), SEARCH);
        assert!(matches!(answer.verdict(), Verdict::Certain(c) if c.proof().is_some()));
    }

    #[test]
    fn r34_a_conditional_certificate_follows_the_evidence_of_its_hypotheses() {
        let mut base = lean_only(theory(&[], vec![rule("q", &["a", "b"])]));
        let id = file(&mut base, "q", &["a", "b"]);
        attach(&mut base, &id, &[], vec![rule("q", &["a", "b"])]);
        assert_eq!(kind(&base, "q"), 'U');
        let ids = revise(
            &mut base,
            vec![
                support("1", "a", None),
                support("2", "a", None),
                support("3", "b", Some(5)),
            ],
        )
        .recorded;
        let answer = base.ask(&atom("q"), SEARCH);
        let Verdict::Supported { evidence, .. } = answer.verdict() else {
            panic!("{answer:?}")
        };
        assert_eq!(
            evidence[&atom("a")],
            [ids[0].clone(), ids[1].clone()].into()
        );
        assert_eq!(evidence[&atom("b")], [ids[2].clone()].into());

        // One of two records: nothing is lost.
        let report = revise(&mut base, vec![Change::Withdraw(ids[0].clone())]);
        assert!(report.proofs.is_empty() && kind(&base, "q") == 'S');
        let report = revise(&mut base, vec![Change::Withdraw(ids[1].clone())]);
        let cause = Cause::Withdrawn(ids[1].clone());
        assert_eq!(report.proofs, [(id.clone(), cause)].into());
        assert_eq!(kind(&base, "q"), 'U');
        // The conditional statement still holds, so no run is needed.
        revise(&mut base, vec![support("4", "a", None)]);
        assert_eq!(kind(&base, "q"), 'S');
        let report = revise(&mut base, vec![Change::Clock(5)]);
        let cause = Cause::Expired(ids[2].clone());
        assert_eq!(report.proofs, [(id.clone(), cause)].into());
        assert!(base.certificate(&id).is_some() && kind(&base, "q") == 'U');
        // Support that comes and goes within one commit was never lost.
        let report = revise(
            &mut base,
            vec![support("5", "b", Some(6)), Change::Clock(6)],
        );
        assert!(report.proofs.is_empty());
    }

    #[test]
    fn r35_a_new_theory_drops_every_certificate_and_names_the_cause() {
        let both = || theory(&["a", "z"], q_from_a());
        for (next, cause) in [
            (theory(&["z"], q_from_a()), Cause::AxiomRemoved(atom("a"))),
            (
                theory(&["a"], vec![]),
                Cause::RuleRemoved(rule("q", &["a"])),
            ),
            (theory(&["a"], q_from_a()), Cause::TheoryReplaced),
            (both(), Cause::TheoryReplaced),
        ] {
            let mut base = lean_only(both());
            let id = file(&mut base, "q", &[]);
            attach(&mut base, &id, &["a"], q_from_a());
            let same = Arc::clone(&base.theory);
            assert!(revise(&mut base, vec![Change::Theory(same)])
                .proofs
                .is_empty());
            assert_eq!(kind(&base, "q"), 'C');
            let report = revise(&mut base, vec![Change::Theory(next)]);
            assert_eq!(report.proofs, [(id.clone(), cause)].into());
            assert!(base.certificate(&id).is_none());
            assert_eq!(kind(&base, "q"), 'U');
            assert_eq!(base.unchecked().collect::<Vec<_>>(), vec![id]);
        }
    }

    #[test]
    fn r36_r38_a_recheck_names_the_same_axioms_in_the_new_prelude() {
        let mut base = lean_only(theory(&["m"], vec![rule("q", &["m"])]));
        let body = "theorem Proofs.q : @M.parent .c_q .c_x := @M.rule_0 @M.ax_0";
        let submitted = submission(base.theory(), "q", &[], body);
        let id = revise(&mut base, vec![Change::Proof(Arc::new(submitted.clone()))])
            .filed
            .remove(0);
        // Unchanged theory: the very bytes that were submitted.
        assert_eq!(base.recheck(&id).unwrap().submission(), &submitted);

        // One axiom and one rule sort before those of the proof.
        let rules = vec![rule("b", &["a"]), rule("q", &["m"])];
        revise(&mut base, vec![Change::Theory(theory(&["a", "m"], rules))]);
        let recheck = base.recheck(&id).unwrap();
        let expected = submission(base.theory(), "q", &[], &body.replace("_0", "_1"));
        assert_eq!(recheck.submission(), &expected);
        assert_eq!(base.proof(&id), Some(&submitted));

        for next in [
            theory(&["a"], vec![rule("q", &["m"])]),
            theory(&["m"], vec![rule("q", &["m", "m"])]),
        ] {
            revise(&mut base, vec![Change::Theory(next)]);
            assert_eq!(base.recheck(&id).unwrap_err(), ProofError::MissingPremise);
        }
    }

    #[test]
    fn r39_r40_r41_no_check_outlives_its_theory_verifier_or_proof() {
        type Way = fn(&EvidenceBase<'_>) -> Vec<Vec<Change>>;
        let ways: [Way; 3] = [
            |b| {
                let old = Arc::clone(&b.theory);
                let twin = Change::Theory(theory(&["a"], q_from_a()));
                vec![vec![twin], vec![Change::Theory(old)]]
            },
            |_| {
                vec![
                    vec![lean(Standing::Retired)],
                    vec![lean(Standing::Accepted)],
                ]
            },
            |_| vec![vec![lean(Standing::Retired), lean(Standing::Accepted)]],
        ];
        for way in ways {
            let mut base = lean_only(theory(&["a"], q_from_a()));
            let id = file(&mut base, "q", &[]);
            let early = pretend(&base.recheck(&id).unwrap(), &["a"], q_from_a());
            base.attach(early.clone()).unwrap();
            for changes in way(&base) {
                revise(&mut base, changes);
                assert_eq!(base.attach(early.clone()), Err(ProofError::Stale));
            }
            assert_eq!(kind(&base, "q"), 'U');
            attach(&mut base, &id, &["a"], q_from_a());
            assert_eq!(kind(&base, "q"), 'C');
        }

        let mut base = lean_only(theory(&["a"], q_from_a()));
        let id = file(&mut base, "q", &[]);
        let early = pretend(&base.recheck(&id).unwrap(), &["a"], q_from_a());
        base.attach(early.clone()).unwrap();
        let report = revise(&mut base, vec![lean(Standing::Retired)]);
        assert_eq!(report.proofs, [(id.clone(), Cause::VerifierRetired)].into());
        assert_eq!(base.recheck(&id).unwrap_err(), ProofError::VerifierRetired);
        revise(&mut base, vec![lean(Standing::Accepted)]);

        let refused = |base: &mut EvidenceBase<'_>, id: &ProofId, twice: bool| {
            let mut changes = vec![Change::WithdrawProof(id.clone())];
            changes.extend(twice.then(|| changes[0].clone()));
            let seen = base.revision();
            let error = base.revise(test_kernel(), seen, changes, 0).unwrap_err();
            assert_eq!(base.revision(), seen);
            error
        };
        let twice = refused(&mut base, &id, true);
        assert_eq!(twice, ReviseError::ProofAlreadyWithdrawn(id.clone()));
        let mut past = base.at(test_kernel(), base.revision()).unwrap();
        let unknown = refused(&mut past, &id, false);
        assert_eq!(unknown, ReviseError::UnknownProof(id.clone()));
        assert_eq!(past.attach(early.clone()), Err(ProofError::Unknown));
        assert_eq!(past.recheck(&id).unwrap_err(), ProofError::Unknown);
        assert!(past.proof(&id).is_none() && past.certificate(&id).is_none());

        attach(&mut base, &id, &["a"], q_from_a());
        let late = pretend(&base.recheck(&id).unwrap(), &["a"], q_from_a());
        let report = revise(&mut base, vec![Change::WithdrawProof(id.clone())]);
        assert_eq!(report.proofs, [(id.clone(), Cause::ProofWithdrawn)].into());
        assert_eq!(base.attach(late), Err(ProofError::Withdrawn));
        assert_eq!(base.recheck(&id).unwrap_err(), ProofError::Withdrawn);
        assert_eq!((kind(&base, "q"), base.unchecked().count()), ('U', 0));
        assert!(base.proof(&id).is_some());
        let again = refused(&mut base, &id, false);
        assert_eq!(again, ReviseError::ProofAlreadyWithdrawn(id));
        // A past view replays the filing and the withdrawal, not the check.
        let past = base.at(test_kernel(), base.revision() - 1).unwrap();
        assert_eq!((kind(&past, "q"), past.unchecked().count()), ('U', 1));
        let now = base.at(test_kernel(), base.revision()).unwrap();
        assert_eq!(now.unchecked().count(), 0);
    }

    /// Rewriting must not repair a record that never fitted.
    #[test]
    fn r42_a_record_that_does_not_fit_is_refused_before_rewriting() {
        let spoil: [fn(&mut LeanSubmission); 8] = [
            |s| s.artifact.push('\n'),
            |s| s.envelope.artifact_sha256 = "0".repeat(64),
            |s| s.envelope.prelude_sha256 = "0".repeat(64),
            |s| s.envelope.statement.push(' '),
            |s| s.envelope.theory += 1,
            |s| s.query = atom("a"),
            |s| s.limits.heartbeats = 0,
            |s| s.standard_axioms = ["sorryAx".to_string()].into(),
        ];
        for (i, spoil) in spoil.into_iter().enumerate() {
            let mut base = lean_only(theory(&["a"], q_from_a()));
            let mut submission = submission(base.theory(), "q", &[], "");
            spoil(&mut submission);
            let id = revise(&mut base, vec![Change::Proof(Arc::new(submission))])
                .filed
                .remove(0);
            let twin = Change::Theory(theory(&["a"], q_from_a()));
            for changes in [vec![lean(Standing::Accepted)], vec![twin]] {
                revise(&mut base, changes);
                let error = base.recheck(&id).unwrap_err();
                assert_eq!(error, ProofError::Rejected(LeanReject::Mismatch), "{i}");
            }
        }
    }

    /// R43. The false certificates stand for a defect of either verifier.
    #[test]
    fn r43_verifiers_that_disagree_give_no_conclusion() {
        let disagree = |base: &EvidenceBase<'_>| {
            let answer = base.ask(&atom("q"), SEARCH);
            matches!(answer.verdict(), Verdict::Unknown(Hold::Disagreement))
        };
        let mut base = EvidenceBase::new(test_kernel(), theory(&[], q_from_a()));
        // Unsettled: the search has not spoken yet.
        let id = file(&mut base, "q", &["b"]);
        attach(&mut base, &id, &[], vec![]);
        assert_eq!(kind(&base, "q"), 'N');
        revise(&mut base, vec![support("1", "b", None)]);
        assert!(disagree(&base));
        // Supported by Horn, but certain by Lean alone.
        revise(&mut base, vec![support("2", "a", None)]);
        assert_eq!(kind(&base, "q"), 'S');
        let certain = file(&mut base, "q", &[]);
        let kept = base.ask(&atom("q"), SEARCH);
        assert!(matches!(kept.verdict(), Verdict::Supported { .. }) && base.is_current(&kept));
        attach(&mut base, &certain, &[], vec![]);
        assert!(disagree(&base) && !base.is_current(&kept));
        assert_eq!(kept.revision(), base.revision());

        // The end of the search can also reveal it.
        let mut base = EvidenceBase::new(test_kernel(), theory(&[], q_from_a()));
        let false_claim = submission(base.theory(), "q", &[], "");
        let filing = vec![Change::Proof(Arc::new(false_claim))];
        let id = base.revise(test_kernel(), 0, filing, 0).unwrap().filed[0].clone();
        attach(&mut base, &id, &[], vec![]);
        let kept = base.ask(&atom("q"), SEARCH);
        assert!(matches!(kept.verdict(), Verdict::Certain(_)) && base.is_current(&kept));
        assert!(base.settle(&mut 100));
        assert!(disagree(&base) && !base.is_current(&kept));
        // With nothing left to search, answers stay current.
        let now = base.ask(&atom("q"), SEARCH);
        assert!(base.settle(&mut 100) && base.is_current(&now));

        // An unfinished search is no disagreement: the certificate answers.
        let mut base = EvidenceBase::new(test_kernel(), theory(&["a"], q_from_a()));
        let submission = submission(base.theory(), "q", &[], "");
        let filing = vec![Change::Proof(Arc::new(submission))];
        let id = base.revise(test_kernel(), 0, filing, 0).unwrap().filed[0].clone();
        assert_eq!((kind(&base, "q"), base.is_settled()), ('U', false));
        attach(&mut base, &id, &["a"], q_from_a());
        assert_eq!(kind(&base, "q"), 'C');
        // Nor are limits too small for the Horn proof.
        assert!(base.settle(&mut 100));
        let lean_only = Search { fuel: 4, nodes: 0 };
        let answer = base.ask(&atom("q"), lean_only);
        assert!(matches!(answer.verdict(), Verdict::Certain(c) if c.lean().is_some()));
    }

    /// R59. The certificates come before the Horn proof, all from one budget.
    #[test]
    fn r59_certificates_are_charged_and_outlast_an_exhausted_horn_proof() {
        let mut base = EvidenceBase::new(test_kernel(), theory(&["a"], q_from_a()));
        assert!(base.settle(&mut 100));
        let run = |base: &EvidenceBase<'_>, fuel, nodes| {
            let answer = base.ask(&atom("q"), Search { fuel, nodes });
            let kind = match answer.verdict() {
                Verdict::Certain(c) if c.lean().is_some() => 'L',
                Verdict::Certain(_) => 'H',
                Verdict::Unknown(Hold::Exhausted) => 'E',
                other => panic!("{other:?}"),
            };
            (kind, answer.disputes().len())
        };
        // The Horn proof: two atoms and one premise.
        assert_eq!((run(&base, 2, 2), run(&base, 3, 2)), (('E', 0), ('H', 0)));
        // The certificate: itself, one axiom, one rule of one premise.
        let id = file(&mut base, "q", &[]);
        attach(&mut base, &id, &["a"], q_from_a());
        assert_eq!((run(&base, 3, 2), run(&base, 4, 2)), (('E', 0), ('L', 0)));
        assert_eq!((run(&base, 6, 2), run(&base, 7, 2)), (('L', 0), ('H', 0)));
        assert_eq!(run(&base, 7, 1), ('L', 0));
        // Ten disputes, read for each answer that is worked out.
        let dispute = |i| {
            Change::Dispute(Evidence {
                origin: format!("d{i}"),
                atom: atom("a"),
                expires_at: None,
            })
        };
        revise(&mut base, (0..10).map(dispute).collect());
        assert_eq!(
            (run(&base, 13, 2), run(&base, 14, 2)),
            (('E', 0), ('L', 10))
        );
        assert_eq!(
            (run(&base, 26, 2), run(&base, 27, 2)),
            (('L', 10), ('H', 10))
        );
        // Twenty more proofs of the query count once they have a certificate.
        let more: Vec<_> = (0..20).map(|_| file(&mut base, "q", &[])).collect();
        assert_eq!(run(&base, 14, 2), ('L', 10));
        for id in &more {
            attach(&mut base, id, &["a"], q_from_a());
        }
        assert_eq!(
            (run(&base, 33, 2), run(&base, 34, 2)),
            (('E', 0), ('L', 10))
        );
    }

    /// R61. Limits that cover the certificate show the disagreement with all
    /// disputes of the query; smaller ones do not find it.
    #[test]
    fn r61_limits_never_hide_a_disagreement_that_was_found() {
        let mut base = EvidenceBase::new(test_kernel(), theory(&[], q_from_a()));
        assert!(base.settle(&mut 100));
        let id = file(&mut base, "q", &[]);
        attach(&mut base, &id, &[], vec![]);
        let dispute = |i| {
            Change::Dispute(Evidence {
                origin: format!("d{i}"),
                atom: atom("q"),
                expires_at: None,
            })
        };
        revise(&mut base, (0..10).map(dispute).collect());
        let run = |base: &EvidenceBase<'_>, fuel| {
            let answer = base.ask(&atom("q"), Search { fuel, nodes: 0 });
            let hold = match answer.verdict() {
                Verdict::Unknown(hold) => *hold,
                other => panic!("{other:?}"),
            };
            (hold, answer.disputes().len())
        };
        // The certificate and ten disputes.
        assert_eq!(run(&base, 10), (Hold::Exhausted, 0));
        for fuel in [11, 12, 21, 22, 1_000] {
            assert_eq!(run(&base, fuel), (Hold::Disagreement, 10), "{fuel}");
        }
        // Supported by Horn and certain by Lean, whatever the Horn side costs.
        revise(&mut base, vec![support("s", "a", None)]);
        for fuel in [11, 14, 1_000] {
            assert_eq!(run(&base, fuel), (Hold::Disagreement, 10), "{fuel}");
        }
    }

    /// R59 for a conditional certificate and the evidence of its premise.
    #[test]
    fn r59_evidence_of_a_conditional_certificate_is_charged() {
        let mut base = lean_only(theory(&[], q_from_a()));
        let id = file(&mut base, "q", &["a"]);
        attach(&mut base, &id, &[], q_from_a());
        let many = (0..50).map(|i| support(&format!("s{i}"), "a", None));
        revise(&mut base, many.collect());
        // The certificate with its premise, its rule, fifty records.
        for (fuel, enough) in [(53, false), (54, true)] {
            let answer = base.ask(&atom("q"), Search { fuel, nodes: 0 });
            match answer.verdict() {
                Verdict::Supported { evidence, .. } => {
                    assert!(enough && evidence[&atom("a")].len() == 50);
                }
                Verdict::Unknown(Hold::Exhausted) => assert!(!enough),
                other => panic!("{other:?}"),
            }
        }
    }

    /// Random histories against a model that keeps plain lists and looks at
    /// everything for each answer.
    #[test]
    fn random_histories_agree_with_a_full_recomputation() {
        const NAMES: [&str; 4] = ["a", "b", "c", "d"];
        /// Query, hypotheses, withdrawn, has a certificate.
        type Model = (usize, Vec<usize>, bool, bool);
        let mut state = 7_u64;
        let mut below = move |n: usize| {
            state = state
                .wrapping_mul(6_364_136_223_846_793_005)
                .wrapping_add(1);
            (state >> 33) as usize % n
        };
        let mut seen = [0; 3];
        for _ in 0..60 {
            let mut axioms = below(16);
            let named = |mask: usize| -> Vec<&str> {
                (0..4)
                    .filter(|i| (mask >> i) & 1 == 1)
                    .map(|i| NAMES[i])
                    .collect()
            };
            let mut base = lean_only(theory(&named(axioms), vec![]));
            let mut proofs: Vec<Model> = Vec::new();
            // Atom, expiry and whether withdrawn.
            let mut told: Vec<(usize, u64, bool)> = Vec::new();
            let mut clock = 0;
            for turn in 0..40 {
                match below(9) {
                    0 | 1 => {
                        let (x, until) = (below(4), clock + 1 + below(6) as u64);
                        told.push((x, until, false));
                        revise(
                            &mut base,
                            vec![support(&turn.to_string(), NAMES[x], Some(until))],
                        );
                    }
                    2 if !told.is_empty() => {
                        let i = below(told.len());
                        if !std::mem::replace(&mut told[i].2, true) {
                            let id = base.evidence_id(i).unwrap();
                            revise(&mut base, vec![Change::Withdraw(id)]);
                        }
                    }
                    3 => {
                        clock += 1;
                        revise(&mut base, vec![Change::Clock(clock)]);
                    }
                    4 => {
                        let (query, mask) = (below(4), below(16));
                        let hypotheses: Vec<usize> =
                            (0..4).filter(|i| (mask >> i) & 1 == 1).collect();
                        file(&mut base, NAMES[query], &named(mask));
                        proofs.push((query, hypotheses, false, false));
                    }
                    5 | 6 => {
                        for id in base.unchecked().collect::<Vec<_>>() {
                            attach(&mut base, &id, &[], vec![]);
                            proofs[id.value()].3 = true;
                        }
                    }
                    7 if !proofs.is_empty() => {
                        let i = below(proofs.len());
                        if !std::mem::replace(&mut proofs[i].2, true) {
                            let id = base.proof_id(i).unwrap();
                            revise(&mut base, vec![Change::WithdrawProof(id)]);
                        }
                    }
                    8 if below(3) == 0 => {
                        axioms = below(16);
                        let next = theory(&named(axioms), vec![]);
                        revise(&mut base, vec![Change::Theory(next)]);
                        proofs.iter_mut().for_each(|p| p.3 = false);
                    }
                    _ => {}
                }
                let is_axiom = |x: &usize| (axioms >> x) & 1 == 1;
                let active = |x: &usize| told.iter().any(|t| t.0 == *x && clock < t.1 && !t.2);
                for (q, name) in NAMES.iter().enumerate() {
                    let usable = || proofs.iter().filter(move |p| p.0 == q && !p.2 && p.3);
                    let expected = if usable().any(|p| p.1.iter().all(is_axiom)) {
                        'C'
                    } else if usable().any(|p| p.1.iter().all(|x| is_axiom(x) || active(x))) {
                        'S'
                    } else {
                        'U'
                    };
                    assert_eq!(kind(&base, name), expected);
                    seen["CSU".find(expected).unwrap()] += 1;
                }
            }
        }
        assert!(seen.iter().all(|&n| n > 200), "{seen:?}");
    }
}
