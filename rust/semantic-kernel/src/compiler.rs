//! Deliberately narrow, versioned ground-atom compiler. Not a general Lojban parser.
use crate::typed::{TypedKnowledge, TypedProof, TypedRevisionError};
use crate::{derive, valid_token, Atom, Edit, Limits, Outcome, Predicate};
use std::sync::Arc;

pub const COMPILER_VERSION: &str = "semantic-atom-v1";

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Format {
    Structured,
    ControlledLojban,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum CompileError {
    InputLimit,
    Syntax,
    UnsupportedPredicate,
    MissingSignature,
    UnknownConstant,
    TypeMismatch,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum EditKind {
    Add,
    Delete,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum CommitError {
    WrongContext,
    Revision(TypedRevisionError),
}

#[derive(Debug)]
pub enum Answer {
    Verified(TypedProof),
    Nonderived,
    Unknown,
}

/// A checked interpretation, not a fact, authorization, or evidence that the
/// source sentence is true. Source text is retained verbatim within input cap.
#[derive(Debug)]
pub struct CompiledAtom {
    knowledge: Arc<TypedKnowledge>,
    format: Format,
    source: String,
    atom: Atom,
}

fn structured(text: &str) -> Result<(&str, &str, &str), CompileError> {
    let (p, rest) = text.split_once('(').ok_or(CompileError::Syntax)?;
    let body = rest.strip_suffix(')').ok_or(CompileError::Syntax)?;
    let (x, y) = body.split_once(',').ok_or(CompileError::Syntax)?;
    if ![p, x, y].into_iter().all(valid_token) {
        return Err(CompileError::Syntax);
    }
    Ok((p, x, y))
}

fn controlled(text: &str) -> Result<(&str, &str, &str), CompileError> {
    let rest = text.strip_prefix("la .").ok_or(CompileError::Syntax)?;
    let (x, rest) = rest.split_once(". ").ok_or(CompileError::Syntax)?;
    let (swap, rest) = match rest.strip_prefix("se ") {
        Some(rest) => (true, rest),
        None => (false, rest),
    };
    let (p, rest) = rest.split_once(" la .").ok_or(CompileError::Syntax)?;
    let y = rest.strip_suffix('.').ok_or(CompileError::Syntax)?;
    if ![p, x, y].into_iter().all(valid_token) {
        return Err(CompileError::Syntax);
    }
    if p != "prami" {
        return Err(CompileError::UnsupportedPredicate);
    }
    Ok(if swap { (p, y, x) } else { (p, x, y) })
}

/// Full-string consumption. No normalization, whitespace folding, implicit
/// type coercion, vocabulary invention, or mutation of knowledge.
pub fn compile(
    knowledge: &Arc<TypedKnowledge>,
    format: Format,
    text: &str,
    max_bytes: usize,
) -> Result<CompiledAtom, CompileError> {
    if text.len() > max_bytes {
        return Err(CompileError::InputLimit);
    }
    let (p, x, y) = match format {
        Format::Structured => structured(text)?,
        Format::ControlledLojban => controlled(text)?,
    };
    let predicate = match p {
        "ancestor" => Predicate::Ancestor,
        "likes" => Predicate::Likes,
        "parent" => Predicate::Parent,
        "prami" => Predicate::Prami,
        _ => return Err(CompileError::UnsupportedPredicate),
    };
    let signature = knowledge
        .signature(predicate)
        .ok_or(CompileError::MissingSignature)?;
    let x_sort = knowledge.sort_of(x).ok_or(CompileError::UnknownConstant)?;
    let y_sort = knowledge.sort_of(y).ok_or(CompileError::UnknownConstant)?;
    if [x_sort, y_sort] != *signature {
        return Err(CompileError::TypeMismatch);
    }
    let atom = Atom::new(predicate, x, y).map_err(|_| CompileError::Syntax)?;
    Ok(CompiledAtom {
        knowledge: Arc::clone(knowledge),
        format,
        source: text.into(),
        atom,
    })
}

impl CompiledAtom {
    pub(crate) fn matches(&self, current: &Arc<TypedKnowledge>) -> bool {
        current.as_ref() == self.knowledge.as_ref()
    }
    pub fn atom(&self) -> &Atom {
        &self.atom
    }

    pub fn source(&self) -> &str {
        &self.source
    }

    pub fn format(&self) -> Format {
        self.format
    }

    /// A separate explicit caller admission decision. Rejected or stale
    /// candidates cannot edit a different admitted context, including an
    /// equal version with different content. No implicit fact registration.
    pub fn commit(
        &self,
        current: &Arc<TypedKnowledge>,
        kind: EditKind,
        max_edits: usize,
    ) -> Result<Arc<TypedKnowledge>, CommitError> {
        if !self.matches(current) {
            return Err(CommitError::WrongContext);
        }
        let edit = match kind {
            EditKind::Add => Edit::Add(self.atom.clone()),
            EditKind::Delete => Edit::Delete(self.atom.clone()),
        };
        current
            .revise(&[edit], max_edits)
            .map_err(CommitError::Revision)
    }

    /// Only a verified positive candidate is returned as Verified.
    /// A stale context, exhausted producer or rejected proof yields Unknown.
    /// Nonderived is not negation. Separate inference and verification fuel.
    pub fn evaluate(
        &self,
        current: &Arc<TypedKnowledge>,
        inference: Limits,
        verification: Limits,
    ) -> Answer {
        if current.as_ref() != self.knowledge.as_ref() {
            return Answer::Unknown;
        }
        match derive(current.snapshot(), &self.atom, inference) {
            Outcome::Candidate(ground) => {
                let proof = TypedProof {
                    knowledge: Arc::clone(current),
                    ground,
                };
                if current.verify(&self.atom, &proof, verification) {
                    Answer::Verified(proof)
                } else {
                    Answer::Unknown
                }
            }
            Outcome::Nonderived => Answer::Nonderived,
            Outcome::Unknown => Answer::Unknown,
        }
    }
}
