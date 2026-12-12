//! LF is the only boundary. The caller owns admission, history and retrieval epochs.
use crate::compiler::{compile, CompiledAtom, EditKind, Format};
use crate::typed::TypedKnowledge;
use crate::Edit;
use std::sync::Arc;

#[derive(Debug)]
pub struct Proposal {
    epoch: u64,
    candidate: CompiledAtom,
}

impl Proposal {
    pub fn candidate(&self) -> &CompiledAtom {
        &self.candidate
    }
}

#[derive(Debug)]
pub enum Event {
    Propose(Proposal),
    Reject,
}

pub struct Decoder {
    context: Arc<TypedKnowledge>,
    epoch: u64,
    format: Format,
    cap: usize,
    bytes: Vec<u8>,
    dropping: bool,
}

impl Decoder {
    pub fn new(context: Arc<TypedKnowledge>, epoch: u64, format: Format, cap: usize) -> Self {
        Self {
            context,
            epoch,
            format,
            cap,
            bytes: Vec::new(),
            dropping: false,
        }
    }

    pub fn pending(&self) -> usize {
        self.bytes.len()
    }

    pub fn push(&mut self, byte: u8) -> Option<Event> {
        if byte != b'\n' {
            if self.bytes.len() == self.cap {
                self.dropping = true;
            } else {
                self.bytes.push(byte);
            }
            return None;
        }
        let proposal = if self.dropping {
            None
        } else {
            std::str::from_utf8(&self.bytes)
                .ok()
                .and_then(|s| compile(&self.context, self.format, s, self.cap).ok())
        };
        self.bytes.clear();
        self.dropping = false;
        Some(match proposal {
            Some(candidate) => Event::Propose(Proposal {
                epoch: self.epoch,
                candidate,
            }),
            None => Event::Reject,
        })
    }

    pub fn finish(self) -> Option<Event> {
        (self.dropping || !self.bytes.is_empty()).then_some(Event::Reject)
    }
}

#[derive(Debug, PartialEq, Eq)]
pub enum Failure {
    Exhausted,
    Stale,
    Invalid,
    MissingHistory,
}

#[derive(Clone, Debug)]
pub struct Checkpoint {
    pub knowledge: Arc<TypedKnowledge>,
    pub epoch: u64,
    pub position: u64,
}

impl Checkpoint {
    /// One revision per batch. Invalidate downstream state from the first
    /// affected event (or genesis for a retraction with unknown dependencies).
    pub fn admit(&self, batch: &[(EditKind, &Proposal)], cap: usize) -> Result<Self, Failure> {
        if batch.len() > cap {
            return Err(Failure::Exhausted);
        }
        let mut edits = Vec::new();
        for (kind, proposal) in batch {
            let c = proposal.candidate();
            if proposal.epoch != self.epoch || !c.matches(&self.knowledge) {
                return Err(Failure::Stale);
            }
            edits.push(match kind {
                EditKind::Add => Edit::Add(c.atom().clone()),
                EditKind::Delete => Edit::Delete(c.atom().clone()),
            });
        }
        Ok(Self {
            position: self.position.checked_add(1).ok_or(Failure::Exhausted)?,
            epoch: self.epoch,
            knowledge: self
                .knowledge
                .revise(&edits, cap)
                .map_err(|_| Failure::Invalid)?,
        })
    }

    /// Replay trusted, consecutive single-edit records. The expected end
    /// position is external so a missing suffix cannot look like success.
    pub fn replay(
        &self,
        end: u64,
        records: &[(u64, u64, EditKind, Format, &str)],
        max_records: usize,
        max_bytes: usize,
    ) -> Result<Self, Failure> {
        if records.len() > max_records {
            return Err(Failure::Exhausted);
        }
        let mut state = self.clone();
        for &(position, epoch, kind, format, text) in records {
            if state.position.checked_add(1) != Some(position) || epoch != state.epoch {
                return Err(Failure::MissingHistory);
            }
            let candidate =
                compile(&state.knowledge, format, text, max_bytes).map_err(|_| Failure::Invalid)?;
            state = state.admit(&[(kind, &Proposal { epoch, candidate })], 1)?;
        }
        if state.position != end {
            return Err(Failure::MissingHistory);
        }
        Ok(state)
    }
}
