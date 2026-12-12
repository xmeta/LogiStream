//! Typed envelope v1: exact admitted metadata plus unchanged ground proof v1.
use super::{valid_fact, Pattern, Sort, Term, TypedKnowledge, TypedProof};
use crate::wire::{self, Reader, WireError, WireLimits, Writer};
use crate::{Atom, Predicate};
use std::sync::Arc;

const MAGIC: &[u8] = b"LSTP\x01";

fn predicate(p: Predicate) -> u8 {
    match p {
        Predicate::Ancestor => 0,
        Predicate::Likes => 1,
        Predicate::Parent => 2,
        Predicate::Prami => 3,
    }
}

fn sort(s: Sort) -> u8 {
    match s {
        Sort::Entity => 0,
        Sort::Person => 1,
        Sort::Object => 2,
    }
}

fn token(out: &mut Writer, value: &str) -> Result<(), WireError> {
    out.size(value.len())?;
    out.put(value.as_bytes())
}

fn pattern(out: &mut Writer, p: &Pattern) -> Result<(), WireError> {
    out.put(&[predicate(p.predicate)])?;
    for term in &p.args {
        match term {
            Term::Constant(c) => {
                out.put(&[0])?;
                token(out, c)?;
            }
            Term::Variable(i) => {
                out.put(&[1])?;
                out.size(*i)?;
            }
        }
    }
    Ok(())
}

// The envelope tag fixes the metadata schema. Ground bytes carry the version,
// ordered ground rules and facts; metadata carries every remaining context field.
fn metadata(k: &TypedKnowledge, limit: usize) -> Result<Vec<u8>, WireError> {
    let mut out = Writer::new(limit);
    out.size(k.schema.len())?;
    for (p, signature) in &k.schema {
        out.put(&[predicate(*p), sort(signature[0]), sort(signature[1])])?;
    }
    out.size(k.domain.len())?;
    for (name, s) in &k.domain {
        token(&mut out, name)?;
        out.put(&[sort(*s)])?;
    }
    out.size(k.templates.len())?;
    for template in &k.templates {
        out.number(template.source_id)?;
        out.size(template.variables.len())?;
        for s in &template.variables {
            out.put(&[sort(*s)])?;
        }
        pattern(&mut out, &template.head)?;
        out.size(template.body.len())?;
        for p in &template.body {
            pattern(&mut out, p)?;
        }
    }
    out.size(k.origins.len())?;
    for (id, bindings) in &k.origins {
        out.number(*id)?;
        out.size(bindings.len())?;
        for binding in bindings {
            token(&mut out, binding)?;
        }
    }
    Ok(out.bytes)
}

/// Encode relative to a caller-selected admitted context. No authentication
/// of source history is implied. All bytes count toward one envelope cap.
pub fn encode_typed(
    knowledge: &TypedKnowledge,
    query: &Atom,
    proof: &TypedProof,
    limits: WireLimits,
) -> Result<Vec<u8>, WireError> {
    if knowledge != proof.knowledge.as_ref() {
        return Err(WireError::WrongSnapshot);
    }
    if !valid_fact(query, &knowledge.schema, &knowledge.domain) {
        return Err(WireError::InvalidProof);
    }
    let header = MAGIC.len() + 8;
    let payload_limit = limits.bytes.checked_sub(header).ok_or(WireError::Limit)?;
    let meta = metadata(knowledge, payload_limit)?;
    let ground_limit = payload_limit - meta.len();
    let ground = wire::encode(
        &knowledge.snapshot,
        query,
        &proof.ground,
        WireLimits {
            bytes: ground_limit,
            ..limits
        },
    )?;
    let mut out = Writer::new(limits.bytes);
    out.put(MAGIC)?;
    out.size(meta.len())?;
    out.put(&meta)?;
    out.put(&ground)?;
    Ok(out.bytes)
}

/// Compare metadata against an already admitted context, never admit
/// untrusted metadata. Delegate the complete remaining slice to ground v1.
pub fn decode_typed(
    knowledge: &Arc<TypedKnowledge>,
    query: &Atom,
    bytes: &[u8],
    limits: WireLimits,
) -> Result<TypedProof, WireError> {
    if bytes.len() > limits.bytes {
        return Err(WireError::Limit);
    }
    if !valid_fact(query, &knowledge.schema, &knowledge.domain) {
        return Err(WireError::InvalidProof);
    }
    let mut input = Reader { rest: bytes };
    if input.take(MAGIC.len())? != MAGIC {
        return Err(WireError::Invalid);
    }
    let n = input.size()?;
    let claimed = input.take(n)?;
    let expected = metadata(knowledge, n).map_err(|_| WireError::WrongSnapshot)?;
    if claimed != expected {
        return Err(WireError::WrongSnapshot);
    }
    let ground = wire::decode_verified(
        &knowledge.snapshot,
        query,
        input.rest,
        WireLimits {
            bytes: input.rest.len(),
            ..limits
        },
    )?;
    Ok(TypedProof {
        knowledge: Arc::clone(knowledge),
        ground,
    })
}
