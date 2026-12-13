//! Opt-in, in-process validity of cached ground proofs (#74).
//!
//! A trusted owner selects the current gate and must replace its profile on
//! *every* policy transition. No global currentness or persistent receipts.
//! A caller's version string cannot install a verifier: only the built-in
//! verifier can run, and binding always requires the existing capability.
use super::{admit, Confidence, Theory, TrustedKernel};
use crate::{Atom, Limits, Proof, Snapshot};
use std::sync::Arc;

const BUILTIN: &str = "ground::verify/v1";

struct Activation;

/// Opaque cache entry, not a transferable certificate or write authority.
pub struct SavedProof {
    activation: Arc<Activation>,
    confidence: Confidence,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Decision {
    /// Certain only in this selected ground theory and snapshot.
    Current,
    /// No conclusion. Never evidence for the negation.
    Unknown,
}

/// Single current profile of one trusted owner. No Clone or deserialization.
pub struct ProofGate<'a> {
    activation: Arc<Activation>,
    theory: &'a Theory,
    snapshot: Arc<Snapshot>,
    enabled: bool,
}

impl<'a> ProofGate<'a> {
    pub fn new(
        _: &TrustedKernel,
        theory: &'a Theory,
        snapshot: Arc<Snapshot>,
        requested: &str,
    ) -> Self {
        Self {
            activation: Arc::new(Activation),
            theory,
            snapshot,
            enabled: requested == BUILTIN,
        }
    }

    /// Even an unsupported selection retires the previous activation.
    /// Returning to identical inputs does not revive old cache entries.
    pub fn select(
        &mut self,
        kernel: &TrustedKernel,
        theory: &'a Theory,
        snapshot: Arc<Snapshot>,
        requested: &str,
    ) {
        *self = Self::new(kernel, theory, snapshot, requested);
    }

    /// Recheck one proposed proof from scratch. None means hold, including
    /// exhaustion, empirical assumptions and unapproved rule dependencies.
    pub fn check(
        &self,
        kernel: &TrustedKernel,
        query: &Atom,
        candidate: &Proof,
        limits: Limits,
    ) -> Option<SavedProof> {
        if !self.enabled {
            return None;
        }
        let cert = admit(
            kernel,
            self.theory,
            &self.snapshot,
            query,
            candidate,
            limits,
        )
        .ok()?;
        if cert.verifier() != BUILTIN {
            return None;
        }
        let confidence = Confidence::Proven(Arc::new(cert));
        confidence
            .is_certain(self.theory, &self.snapshot)
            .then(|| SavedProof {
                activation: Arc::clone(&self.activation),
                confidence,
            })
    }

    /// Check the entry at use time. The result itself must never be cached.
    pub fn current(&self, query: &Atom, saved: &SavedProof) -> Decision {
        if self.enabled
            && Arc::ptr_eq(&self.activation, &saved.activation)
            && saved.confidence.atom() == Some(query)
            && saved.confidence.is_certain(self.theory, &self.snapshot)
        {
            Decision::Current
        } else {
            Decision::Unknown
        }
    }
}
