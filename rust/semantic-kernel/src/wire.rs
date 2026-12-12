//! Portable ground proof v1. Exact canonical snapshot bytes, not a digest or signature.
use super::{verify, Atom, Limits, Predicate, Proof, Snapshot, Step};
use std::sync::Arc;

const SNAP_MAGIC: &[u8] = b"LSGS\x01";
const PROOF_MAGIC: &[u8] = b"LSPF\x01";

#[derive(Clone, Copy, Debug)]
pub struct WireLimits {
    pub bytes: usize,
    pub nodes: usize,
    pub references: usize,
    pub fuel: usize,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum WireError {
    Limit,
    Invalid,
    WrongSnapshot,
    InvalidProof,
}

pub(crate) struct Writer {
    pub(crate) bytes: Vec<u8>,
    limit: usize,
}

impl Writer {
    pub(crate) fn new(limit: usize) -> Self {
        Self {
            bytes: Vec::new(),
            limit,
        }
    }

    pub(crate) fn put(&mut self, bytes: &[u8]) -> Result<(), WireError> {
        if bytes.len() > self.limit.saturating_sub(self.bytes.len()) {
            return Err(WireError::Limit);
        }
        self.bytes.extend_from_slice(bytes);
        Ok(())
    }

    pub(crate) fn number(&mut self, value: u64) -> Result<(), WireError> {
        self.put(&value.to_be_bytes())
    }

    pub(crate) fn size(&mut self, value: usize) -> Result<(), WireError> {
        self.number(u64::try_from(value).map_err(|_| WireError::Limit)?)
    }

    fn atom(&mut self, atom: &Atom) -> Result<(), WireError> {
        self.put(&[match atom.predicate {
            Predicate::Ancestor => 0,
            Predicate::Likes => 1,
            Predicate::Parent => 2,
            Predicate::Prami => 3,
        }])?;
        for arg in &atom.args {
            self.size(arg.len())?;
            self.put(arg.as_bytes())?;
        }
        Ok(())
    }
}

/// Collision-free content identity by exact encoding. Includes the ordered rules,
/// repeated premises, sorted facts, format/schema identifier and u64 version.
pub fn snapshot_bytes(snapshot: &Snapshot, max_bytes: usize) -> Result<Vec<u8>, WireError> {
    let mut out = Writer::new(max_bytes);
    out.put(SNAP_MAGIC)?;
    out.number(snapshot.version)?;
    out.size(snapshot.facts.len())?;
    for atom in &snapshot.facts {
        out.atom(atom)?;
    }
    out.size(snapshot.rules.len())?;
    for rule in &snapshot.rules {
        out.atom(&rule.head)?;
        out.size(rule.body.len())?;
        for atom in &rule.body {
            out.atom(atom)?;
        }
    }
    Ok(out.bytes)
}

fn proof_limits(limits: WireLimits) -> Limits {
    Limits {
        fuel: limits.fuel,
        nodes: limits.nodes,
    }
}

/// Encode a checked ground proof. Size limits bound logical encoded bytes and
/// counts, not allocator capacity, snapshot comparison cost, or process memory.
pub fn encode(
    snapshot: &Snapshot,
    query: &Atom,
    proof: &Proof,
    limits: WireLimits,
) -> Result<Vec<u8>, WireError> {
    if proof.steps.len() > limits.nodes {
        return Err(WireError::Limit);
    }
    let mut references = limits.references;
    for step in &proof.steps {
        if let Step::Rule { premises, .. } = step {
            references = references
                .checked_sub(premises.len())
                .ok_or(WireError::Limit)?;
        }
    }
    if !verify(snapshot, query, proof, proof_limits(limits)) {
        return Err(WireError::InvalidProof);
    }
    let identity = snapshot_bytes(snapshot, limits.bytes)?;
    let mut out = Writer::new(limits.bytes);
    out.put(PROOF_MAGIC)?;
    out.size(identity.len())?;
    out.put(&identity)?;
    out.size(proof.steps.len())?;
    for step in &proof.steps {
        match step {
            Step::Fact(atom) => {
                out.put(&[0])?;
                out.atom(atom)?;
            }
            Step::Rule {
                atom,
                rule,
                premises,
            } => {
                out.put(&[1])?;
                out.atom(atom)?;
                out.size(*rule)?;
                out.size(premises.len())?;
                for index in premises {
                    out.size(*index)?;
                }
            }
        }
    }
    Ok(out.bytes)
}

pub(crate) struct Reader<'a> {
    pub(crate) rest: &'a [u8],
}

impl<'a> Reader<'a> {
    pub(crate) fn take(&mut self, n: usize) -> Result<&'a [u8], WireError> {
        if n > self.rest.len() {
            return Err(WireError::Invalid);
        }
        let (head, tail) = self.rest.split_at(n);
        self.rest = tail;
        Ok(head)
    }

    fn byte(&mut self) -> Result<u8, WireError> {
        Ok(self.take(1)?[0])
    }

    pub(crate) fn size(&mut self) -> Result<usize, WireError> {
        let bytes = self.take(8)?.try_into().map_err(|_| WireError::Invalid)?;
        usize::try_from(u64::from_be_bytes(bytes)).map_err(|_| WireError::Limit)
    }

    fn token(&mut self) -> Result<&'a str, WireError> {
        let n = self.size()?;
        std::str::from_utf8(self.take(n)?).map_err(|_| WireError::Invalid)
    }

    fn atom(&mut self) -> Result<Atom, WireError> {
        let predicate = match self.byte()? {
            0 => Predicate::Ancestor,
            1 => Predicate::Likes,
            2 => Predicate::Parent,
            3 => Predicate::Prami,
            _ => return Err(WireError::Invalid),
        };
        let x = self.token()?;
        let y = self.token()?;
        Atom::new(predicate, x, y).map_err(|_| WireError::Invalid)
    }
}

/// Parse untrusted wire bytes against a caller-selected, trusted ground snapshot.
/// Never accepts a snapshot supplied solely by the proof. Counts are checked
/// before allocating proof nodes/references; no attacker-sized reserve calls.
pub fn decode_verified(
    snapshot: &Arc<Snapshot>,
    query: &Atom,
    bytes: &[u8],
    limits: WireLimits,
) -> Result<Proof, WireError> {
    if bytes.len() > limits.bytes {
        return Err(WireError::Limit);
    }
    let mut input = Reader { rest: bytes };
    if input.take(PROOF_MAGIC.len())? != PROOF_MAGIC {
        return Err(WireError::Invalid);
    }
    let n = input.size()?;
    let claimed = input.take(n)?;
    // Use the claimed length as a second cap so a short forgery cannot trigger
    // an arbitrarily large identity allocation.
    let identity = snapshot_bytes(snapshot, n).map_err(|_| WireError::WrongSnapshot)?;
    if claimed != identity {
        return Err(WireError::WrongSnapshot);
    }
    let n = input.size()?;
    if n == 0 {
        return Err(WireError::Invalid);
    }
    if n > limits.nodes || n > limits.fuel {
        return Err(WireError::Limit);
    }
    let mut references = limits.references;
    let mut fuel = limits.fuel - n;
    let mut steps = Vec::new();
    for i in 0..n {
        let tag = input.byte()?;
        let atom = input.atom()?;
        let step = match tag {
            0 => Step::Fact(atom),
            1 => {
                let rule = input.size()?;
                let count = input.size()?;
                references = references.checked_sub(count).ok_or(WireError::Limit)?;
                fuel = fuel.checked_sub(count).ok_or(WireError::Limit)?;
                if count > input.rest.len() / 8 {
                    return Err(WireError::Invalid);
                }
                let mut premises = Vec::new();
                for _ in 0..count {
                    let index = input.size()?;
                    if index >= i {
                        return Err(WireError::Invalid);
                    }
                    premises.push(index);
                }
                Step::Rule {
                    atom,
                    rule,
                    premises,
                }
            }
            _ => return Err(WireError::Invalid),
        };
        steps.push(step);
    }
    if !input.rest.is_empty() {
        return Err(WireError::Invalid);
    }
    let proof = Proof {
        snapshot: Arc::clone(snapshot),
        steps,
    };
    if !verify(snapshot, query, &proof, proof_limits(limits)) {
        return Err(WireError::InvalidProof);
    }
    Ok(proof)
}
