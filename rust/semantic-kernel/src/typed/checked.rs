//! Independent check of a proposed finite grounding; does not call ground().
use super::{Domain, GroundError, GroundLimits, Grounded, Pattern, Schema, Sort, Template, Term};
use crate::{charge, valid_token, verify, Atom, Edit, Limits, Proof, RevisionError, Snapshot};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

fn spend(fuel: &mut usize) -> Result<(), GroundError> {
    if charge(fuel) {
        Ok(())
    } else {
        Err(GroundError::Exhausted)
    }
}

// Unlike the lowering producer, validate by inspecting actual argument positions.
fn validate_pattern(
    pattern: &Pattern,
    template: &Template,
    schema: &Schema,
    domain: &Domain,
    variables: &mut BTreeSet<usize>,
    fuel: &mut usize,
) -> Result<(), GroundError> {
    spend(fuel)?;
    let signature = schema.get(&pattern.predicate).ok_or(GroundError::Invalid)?;
    for (term, expected) in pattern.args.iter().zip(signature) {
        spend(fuel)?;
        let actual = match term {
            Term::Constant(c) => domain.get(c),
            Term::Variable(i) => {
                variables.insert(*i);
                template.variables.get(*i)
            }
        };
        if actual != Some(expected) {
            return Err(GroundError::Invalid);
        }
    }
    Ok(())
}

fn matches_pattern(
    atom: &Atom,
    pattern: &Pattern,
    bindings: &[String],
    fuel: &mut usize,
) -> Result<(), GroundError> {
    spend(fuel)?;
    if atom.predicate != pattern.predicate {
        return Err(GroundError::Invalid);
    }
    for (actual, term) in atom.args.iter().zip(&pattern.args) {
        spend(fuel)?;
        let expected = match term {
            Term::Constant(c) => Some(c),
            Term::Variable(i) => bindings.get(*i),
        };
        if expected != Some(actual) {
            return Err(GroundError::Invalid);
        }
    }
    Ok(())
}

fn valid_fact(atom: &Atom, schema: &Schema, domain: &Domain) -> bool {
    schema.get(&atom.predicate).is_some_and(|signature| {
        atom.args
            .iter()
            .zip(signature)
            .all(|(arg, sort)| domain.get(arg) == Some(sort))
    })
}

/// Verify soundness AND completeness of finite lowering using membership,
/// uniqueness of (source, substitution), and cardinality of the Cartesian product.
/// A reordered complete grounding is permitted; its order becomes snapshot identity.
/// Fuel counts declared operations, not comparison bytes or allocator cost.
pub fn check_lowering(
    schema: &Schema,
    domain: &Domain,
    templates: &[Template],
    grounded: &Grounded,
    limits: GroundLimits,
) -> Result<(), GroundError> {
    if grounded.rules.len() != grounded.origins.len() {
        return Err(GroundError::Invalid);
    }
    if grounded.rules.len() > limits.rules {
        return Err(GroundError::Exhausted);
    }
    let mut fuel = limits.fuel;
    let mut sizes: BTreeMap<Sort, usize> = BTreeMap::new();
    for (name, sort) in domain {
        spend(&mut fuel)?;
        if !valid_token(name) {
            return Err(GroundError::Invalid);
        }
        *sizes.entry(*sort).or_default() += 1;
    }
    let mut sources = BTreeMap::new();
    let mut total = 0_usize;
    for template in templates {
        spend(&mut fuel)?;
        if template.body.is_empty() || sources.insert(template.source_id, template).is_some() {
            return Err(GroundError::Invalid);
        }
        let mut head = BTreeSet::new();
        let mut body = BTreeSet::new();
        validate_pattern(
            &template.head,
            template,
            schema,
            domain,
            &mut head,
            &mut fuel,
        )?;
        for pattern in &template.body {
            validate_pattern(pattern, template, schema, domain, &mut body, &mut fuel)?;
        }
        if !head.is_subset(&body) || body.len() != template.variables.len() {
            return Err(GroundError::Invalid);
        }
        // First detect empty sorts: an empty Cartesian product of choices yields
        // zero instances even if other factors would overflow.
        let mut counts = Vec::new();
        for sort in &template.variables {
            spend(&mut fuel)?;
            counts.push(*sizes.get(sort).unwrap_or(&0));
        }
        let count = if counts.contains(&0) {
            0
        } else {
            let mut product = 1_usize;
            for n in counts {
                spend(&mut fuel)?;
                product = product.checked_mul(n).ok_or(GroundError::Exhausted)?;
            }
            product
        };
        total = total.checked_add(count).ok_or(GroundError::Exhausted)?;
        if total > limits.rules {
            return Err(GroundError::Exhausted);
        }
    }
    if grounded.rules.len() != total {
        return Err(GroundError::Invalid);
    }
    let mut seen = BTreeSet::new();
    for (rule, (source, bindings)) in grounded.rules.iter().zip(&grounded.origins) {
        spend(&mut fuel)?;
        let template = sources.get(source).ok_or(GroundError::Invalid)?;
        if bindings.len() != template.variables.len() || rule.body.len() != template.body.len() {
            return Err(GroundError::Invalid);
        }
        for (binding, sort) in bindings.iter().zip(&template.variables) {
            spend(&mut fuel)?;
            if domain.get(binding) != Some(sort) {
                return Err(GroundError::Invalid);
            }
        }
        if !seen.insert((*source, bindings)) {
            return Err(GroundError::Invalid);
        }
        matches_pattern(&rule.head, &template.head, bindings, &mut fuel)?;
        for (atom, pattern) in rule.body.iter().zip(&template.body) {
            matches_pattern(atom, pattern, bindings, &mut fuel)?;
        }
    }
    Ok(())
}

/// Untrusted input to the admission boundary.
pub struct Admission {
    pub version: u64,
    pub schema: Schema,
    pub domain: Domain,
    pub templates: Vec<Template>,
    pub facts: BTreeSet<Atom>,
    pub grounded: Grounded,
}

/// A checked immutable typed context. All facts and the complete lowering
/// are validated at admission; the underlying ground snapshot is read-only.
#[derive(Debug, Eq, PartialEq)]
pub struct TypedKnowledge {
    schema: Schema,
    domain: Domain,
    templates: Vec<Template>,
    origins: Vec<(u64, Vec<String>)>,
    snapshot: Arc<Snapshot>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum TypedRevisionError {
    InvalidFact,
    Ground(RevisionError),
}

#[derive(Clone, Debug)]
pub struct TypedProof {
    pub knowledge: Arc<TypedKnowledge>,
    pub ground: Proof,
}

impl TypedKnowledge {
    /// Validate a supplied lowering without invoking the grounding producer.
    /// Fact admission has a separate fuel cap from lowering verification.
    pub fn admit(
        input: Admission,
        limits: GroundLimits,
        mut fact_fuel: usize,
    ) -> Result<Arc<Self>, GroundError> {
        let Admission {
            version,
            schema,
            domain,
            templates,
            facts,
            grounded,
        } = input;
        check_lowering(&schema, &domain, &templates, &grounded, limits)?;
        for atom in &facts {
            spend(&mut fact_fuel)?;
            if !valid_fact(atom, &schema, &domain) {
                return Err(GroundError::Invalid);
            }
        }
        Ok(Arc::new(Self {
            schema,
            domain,
            templates,
            origins: grounded.origins,
            snapshot: Snapshot::new(version, facts, grounded.rules),
        }))
    }

    /// Atomic fact-only revision; schema, domain, templates and origins are
    /// unchanged. Edit count is bounded, but cloning context is not byte-bounded.
    pub fn revise(
        &self,
        edits: &[Edit],
        max_edits: usize,
    ) -> Result<Arc<Self>, TypedRevisionError> {
        if edits.len() > max_edits {
            return Err(TypedRevisionError::Ground(RevisionError::Exhausted));
        }
        for edit in edits {
            let atom = match edit {
                Edit::Add(atom) | Edit::Delete(atom) => atom,
            };
            if !valid_fact(atom, &self.schema, &self.domain) {
                return Err(TypedRevisionError::InvalidFact);
            }
        }
        let snapshot = self
            .snapshot
            .revise(edits, max_edits)
            .map_err(TypedRevisionError::Ground)?;
        Ok(Arc::new(Self {
            schema: self.schema.clone(),
            domain: self.domain.clone(),
            templates: self.templates.clone(),
            origins: self.origins.clone(),
            snapshot,
        }))
    }

    pub(crate) fn signature(&self, predicate: crate::Predicate) -> Option<&[Sort; 2]> {
        self.schema.get(&predicate)
    }

    pub(crate) fn sort_of(&self, constant: &str) -> Option<Sort> {
        self.domain.get(constant).copied()
    }

    pub fn snapshot(&self) -> &Arc<Snapshot> {
        &self.snapshot
    }

    pub fn origins(&self) -> &[(u64, Vec<String>)] {
        &self.origins
    }

    /// The proof is bound to the complete typed context, not just the ground rules.
    /// Equality cost is not included in verifier fuel; this is an in-process API.
    pub fn verify(&self, query: &Atom, proof: &TypedProof, limits: Limits) -> bool {
        self == proof.knowledge.as_ref()
            && valid_fact(query, &self.schema, &self.domain)
            && verify(&self.snapshot, query, &proof.ground, limits)
    }
}

mod portable;
pub use portable::{decode_typed, encode_typed};
