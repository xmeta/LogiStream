//! One append-only file for the commits of an [`EvidenceBase`] (#74 stage 2a,
//! docs/evidence-revision-contract.md).
//!
//! Only what was told is stored. Opening replays it under the capability, so
//! no stored conclusion or certificate is ever trusted. The hash chain finds
//! damage and mix-ups; it does not authenticate the file. Whoever can write
//! the file can add axioms.
use super::chance::Range;
use super::proofs::{CheckedProof, LeanSubmission, ProofError};
use super::{Change, Evidence, EvidenceBase, Report, ReviseError, Standing, Verifier};
use crate::epistemic::{Theory, TrustedKernel};
use crate::lean::{self, predicate, sha256_hex, LeanEnvelope};
use crate::{Atom, Predicate, Rule};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt::{self, Write as _};
use std::fs::{File, OpenOptions};
use std::io::{self, Read, Seek, SeekFrom, Write as _};
use std::path::{Path, PathBuf};
use std::sync::Arc;

const MAGIC: &str = "logistream-evidence/1\n";
/// Length (16 hex), space, digest (64), space, header check (16), newline.
const HEADER: usize = 16 + 1 + 64 + 1 + 16 + 1;

/// Position of a history: its revision and the digest of its last frame.
///
/// Keep it somewhere else to notice that a file lost its end.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Tip {
    pub revision: usize,
    pub digest: String,
}

#[derive(Debug)]
pub enum JournalError {
    Io(io::Error),
    /// [`Journal::create`] made the file but could not confirm its content.
    /// It may be incomplete, which [`Journal::open`] refuses, or hold the
    /// whole first revision, which opens.
    CreateUnconfirmed(io::Error),
    /// [`Journal::open`] was cutting off an interrupted write and could not
    /// confirm it. The bytes may or may not still be in the file; both open
    /// at the same revision.
    CutUnconfirmed {
        discarded: Vec<u8>,
        error: io::Error,
    },
    /// The commit is invalid; nothing was written.
    Refused(ReviseError),
    /// An earlier write failed, so the stored state is not known. Open the
    /// file again.
    Stopped,
    /// The file is not as long as this journal left it.
    ChangedByOthers,
    /// A frame that cannot be an interrupted write is wrong, starting at
    /// this byte. The file was not changed.
    Corrupt {
        offset: usize,
    },
    /// The file does not contain the given [`Tip`]. It was not changed.
    TipMismatch,
}

impl fmt::Display for JournalError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io(e) => write!(f, "journal i/o: {e}"),
            Self::CreateUnconfirmed(e) => write!(f, "journal creation not confirmed: {e}"),
            Self::CutUnconfirmed { discarded, error } => {
                let n = discarded.len();
                write!(
                    f,
                    "cutting {n} bytes off the journal not confirmed: {error}"
                )
            }
            Self::Refused(e) => write!(f, "commit refused: {e}"),
            Self::Stopped => write!(f, "journal stopped after a failed write"),
            Self::ChangedByOthers => write!(f, "journal file changed by another writer"),
            Self::Corrupt { offset } => write!(f, "corrupt journal frame at byte {offset}"),
            Self::TipMismatch => write!(f, "journal does not contain the known tip"),
        }
    }
}

impl std::error::Error for JournalError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(e) | Self::CreateUnconfirmed(e) => Some(e),
            Self::CutUnconfirmed { error, .. } => Some(error),
            Self::Refused(e) => Some(e),
            _ => None,
        }
    }
}

impl From<io::Error> for JournalError {
    fn from(e: io::Error) -> Self {
        Self::Io(e)
    }
}

/// The operations on a journal file, each of which can fail on its own.
trait Storage: Send + Sync {
    fn len(&self) -> io::Result<u64>;
    fn read(&mut self) -> io::Result<Vec<u8>>;
    /// Write at the end. Not durable before [`Self::sync`].
    fn append(&mut self, bytes: &[u8]) -> io::Result<()>;
    fn truncate(&mut self, len: u64) -> io::Result<()>;
    fn sync(&mut self) -> io::Result<()>;
    /// Make the directory entry of the file durable.
    fn sync_directory(&mut self) -> io::Result<()>;
}

struct Disk {
    file: File,
    directory: PathBuf,
}

impl Disk {
    fn open(path: &Path, options: &mut OpenOptions) -> io::Result<Self> {
        let parent = path.parent().filter(|p| !p.as_os_str().is_empty());
        Ok(Self {
            file: options.read(true).write(true).open(path)?,
            directory: parent.unwrap_or(Path::new(".")).into(),
        })
    }
}

impl Storage for Disk {
    fn len(&self) -> io::Result<u64> {
        Ok(self.file.metadata()?.len())
    }
    fn read(&mut self) -> io::Result<Vec<u8>> {
        let mut bytes = Vec::new();
        self.file.seek(SeekFrom::Start(0))?;
        self.file.read_to_end(&mut bytes)?;
        Ok(bytes)
    }
    fn append(&mut self, bytes: &[u8]) -> io::Result<()> {
        self.file.seek(SeekFrom::End(0))?;
        self.file.write_all(bytes)
    }
    fn truncate(&mut self, len: u64) -> io::Result<()> {
        self.file.set_len(len)
    }
    fn sync(&mut self) -> io::Result<()> {
        self.file.sync_all()
    }
    fn sync_directory(&mut self) -> io::Result<()> {
        if cfg!(unix) {
            File::open(&self.directory)?.sync_all()?;
        }
        Ok(())
    }
}

/// An [`EvidenceBase`] whose commits are on disk before they take effect.
///
/// One process may write a file at a time; the caller sees to that.
pub struct Journal<'k> {
    storage: Box<dyn Storage>,
    len: u64,
    tip: Tip,
    base: EvidenceBase<'k>,
    stopped: bool,
    discarded: Vec<u8>,
}

impl<'k> Journal<'k> {
    /// Start a history in a new file.
    ///
    /// # Errors
    ///
    /// [`JournalError::Io`] if the file exists or cannot be made; nothing
    /// changed. [`JournalError::CreateUnconfirmed`] if a later step failed.
    pub fn create(
        kernel: &'k TrustedKernel,
        path: &Path,
        theory: Arc<Theory>,
    ) -> Result<Self, JournalError> {
        let disk = Disk::open(path, OpenOptions::new().create_new(true))?;
        Self::create_on(Box::new(disk), kernel, theory)
    }

    fn create_on(
        mut storage: Box<dyn Storage>,
        kernel: &'k TrustedKernel,
        theory: Arc<Theory>,
    ) -> Result<Self, JournalError> {
        let mut body = String::new();
        encode_theory(&mut body, &theory);
        let (frame, digest) = frame(&sha256_hex(MAGIC.as_bytes()), &body);
        let mut bytes = MAGIC.as_bytes().to_vec();
        bytes.extend(frame);
        storage
            .append(&bytes)
            .and_then(|()| storage.sync())
            .and_then(|()| storage.sync_directory())
            .map_err(JournalError::CreateUnconfirmed)?;
        Ok(Self {
            storage,
            len: bytes.len() as u64,
            tip: Tip {
                revision: 0,
                digest,
            },
            base: EvidenceBase::new(kernel, theory),
            stopped: false,
            discarded: Vec::new(),
        })
    }

    /// Replay a file. The base is unsettled; call [`Self::settle`].
    ///
    /// An incomplete last frame is an interrupted write: no `commit` returned
    /// success for it. It is cut off the file and kept in
    /// [`Self::discarded`]. A file that lost its end looks the same, unless
    /// `known` names a revision that must be there.
    ///
    /// # Errors
    ///
    /// [`JournalError::CutUnconfirmed`] if cutting off an interrupted write
    /// failed on the way; it carries the bytes. Every other error leaves the
    /// content of the file as it was.
    pub fn open(
        kernel: &'k TrustedKernel,
        path: &Path,
        known: Option<&Tip>,
    ) -> Result<Self, JournalError> {
        let disk = Disk::open(path, &mut OpenOptions::new())?;
        Self::open_on(Box::new(disk), kernel, known)
    }

    fn open_on(
        mut storage: Box<dyn Storage>,
        kernel: &'k TrustedKernel,
        known: Option<&Tip>,
    ) -> Result<Self, JournalError> {
        let mut bytes = storage.read()?;
        if !bytes.starts_with(MAGIC.as_bytes()) {
            return Err(JournalError::Corrupt { offset: 0 });
        }
        let mut at = MAGIC.len();
        let mut digest = sha256_hex(MAGIC.as_bytes());
        let mut base: Option<EvidenceBase<'k>> = None;
        let mut found = false;
        while let Some((body, next)) =
            read_frame(&bytes[at..], &digest).map_err(|()| JournalError::Corrupt { offset: at })?
        {
            let replayed = match base {
                None => decode_theory(kernel, body).map(|t| EvidenceBase::new(kernel, t)),
                Some(base) => replay(kernel, base, body),
            };
            let replayed = replayed.ok_or(JournalError::Corrupt { offset: at })?;
            at += HEADER + body.len();
            digest = next;
            found |= known.is_some_and(|k| k.revision == replayed.revision() && k.digest == digest);
            base = Some(replayed);
        }
        if known.is_some() && !found {
            return Err(JournalError::TipMismatch);
        }
        // No `create` returned success without the first frame.
        let base = base.ok_or(JournalError::Corrupt { offset: at })?;
        let discarded = bytes.split_off(at);
        let cut = if discarded.is_empty() {
            Ok(())
        } else {
            storage.truncate(at as u64)
        };
        // A frame may be complete but not yet durable if its writer died.
        let durable = cut
            .and_then(|()| storage.sync())
            .and_then(|()| storage.sync_directory());
        if let Err(error) = durable {
            return Err(if discarded.is_empty() {
                JournalError::Io(error)
            } else {
                JournalError::CutUnconfirmed { discarded, error }
            });
        }
        Ok(Self {
            storage,
            len: at as u64,
            tip: Tip {
                revision: base.revision(),
                digest,
            },
            base,
            stopped: false,
            discarded,
        })
    }

    /// Bytes of an interrupted write that [`Self::open`] cut off.
    pub fn discarded(&self) -> &[u8] {
        &self.discarded
    }

    pub fn tip(&self) -> &Tip {
        &self.tip
    }

    /// The current state. `None` after a failed write: a withdrawal may be on
    /// disk, so the conclusions from before it are not given out.
    pub fn base(&self) -> Option<&EvidenceBase<'k>> {
        (!self.stopped).then_some(&self.base)
    }

    /// As [`EvidenceBase::settle`].
    pub fn settle(&mut self, fuel: &mut usize) -> bool {
        self.base.settle(fuel)
    }

    /// As [`EvidenceBase::attach`]. The certificate is not stored: after
    /// opening the file again, the proof has to be checked again.
    ///
    /// # Errors
    ///
    /// [`ProofError::Stale`] also after a failed write.
    pub fn attach(&mut self, checked: CheckedProof) -> Result<(), ProofError> {
        if self.stopped {
            return Err(ProofError::Stale);
        }
        self.base.attach(checked)
    }

    /// As [`EvidenceBase::revise`], with the commit on disk first.
    ///
    /// # Errors
    ///
    /// After [`JournalError::Refused`] nothing changed. After any other error
    /// the journal is stopped. Opening the file again shows whether the
    /// commit was stored.
    pub fn commit(
        &mut self,
        kernel: &TrustedKernel,
        seen: usize,
        changes: Vec<Change>,
        fuel: usize,
    ) -> Result<Report, JournalError> {
        if self.stopped {
            return Err(JournalError::Stopped);
        }
        self.base
            .validate(seen, &changes)
            .map_err(JournalError::Refused)?;
        let (frame, digest) = frame(&self.tip.digest, &encode(&changes));
        self.stopped = true;
        if self.storage.len()? != self.len {
            return Err(JournalError::ChangedByOthers);
        }
        self.storage.append(&frame)?;
        self.storage.sync()?;
        self.len += frame.len() as u64;
        let report = self
            .base
            .revise(kernel, seen, changes, fuel)
            .map_err(JournalError::Refused)?;
        self.tip = Tip {
            revision: report.revision,
            digest,
        };
        self.stopped = false;
        Ok(report)
    }
}

/// Header and body of one frame, and its digest.
fn frame(previous: &str, body: &str) -> (Vec<u8>, String) {
    let len = format!("{:016x}", body.len());
    let digest = sha256_hex(format!("{previous}{len}{body}").as_bytes());
    let check = header_check(previous, &len, &digest);
    let bytes = format!("{len} {digest} {check}\n{body}").into_bytes();
    (bytes, digest)
}

/// Tells a damaged length from an interrupted body.
fn header_check(previous: &str, len: &str, digest: &str) -> String {
    let mut check = sha256_hex(format!("{previous}{len}{digest}").as_bytes());
    check.truncate(16);
    check
}

/// Body and digest of the first frame. `None` at the end of the bytes or at a
/// frame that they cut short; `Err` for a wrong frame.
fn read_frame<'b>(bytes: &'b [u8], previous: &str) -> Result<Option<(&'b str, String)>, ()> {
    let Some(header) = bytes.get(..HEADER) else {
        return Ok(None);
    };
    let header = std::str::from_utf8(header).map_err(|_| ())?;
    let line = header.strip_suffix('\n').ok_or(())?;
    let mut fields = line.split(' ');
    let (Some(len), Some(digest), Some(check), None) =
        (fields.next(), fields.next(), fields.next(), fields.next())
    else {
        return Err(());
    };
    if check != header_check(previous, len, digest) {
        return Err(());
    }
    let size = usize::from_str_radix(len, 16).map_err(|_| ())?;
    let end = HEADER.checked_add(size).ok_or(())?;
    let Some(body) = bytes.get(HEADER..end) else {
        return Ok(None);
    };
    let body = std::str::from_utf8(body).map_err(|_| ())?;
    let (expected, digest) = frame(previous, body);
    if expected != bytes[..end] {
        return Err(());
    }
    Ok(Some((body, digest)))
}

fn put(out: &mut String, line: fmt::Arguments<'_>) {
    out.write_fmt(line).expect("writing to a String");
}

fn encode_atom(out: &mut String, atom: &Atom) {
    let [x, y] = &atom.args;
    put(out, format_args!(" {} {x} {y}", predicate(atom.predicate)));
}

fn encode_theory(out: &mut String, theory: &Theory) {
    let (axioms, rules) = (theory.axiom_atoms(), theory.approved_rules());
    let count = theory.approved_rules().count();
    put(out, format_args!("theory {} {count}\n", axioms.len()));
    for axiom in axioms {
        out.push_str("axiom");
        encode_atom(out, axiom);
        out.push('\n');
    }
    for (head, body) in rules {
        out.push_str("rule");
        encode_atom(out, head);
        body.iter().for_each(|atom| encode_atom(out, atom));
        out.push('\n');
    }
}

fn encode_evidence(out: &mut String, word: &str, evidence: &Evidence) {
    out.push_str(word);
    match evidence.expires_at {
        Some(tick) => put(out, format_args!(" {tick}")),
        None => out.push_str(" -"),
    }
    encode_atom(out, &evidence.atom);
    encode_text(out, &evidence.origin);
    out.push('\n');
}

/// A space, then the text without spaces, line ends or non-ASCII bytes.
fn encode_text(out: &mut String, text: &str) {
    out.push(' ');
    for byte in text.bytes() {
        if byte.is_ascii_graphic() && byte != b'%' {
            out.push(char::from(byte));
        } else {
            put(out, format_args!("%{byte:02X}"));
        }
    }
}

/// Everything as submitted, also what does not fit together: whether it does
/// is judged when the proof is checked, so a stricter check never makes a
/// file unreadable.
fn encode_submission(out: &mut String, submission: &LeanSubmission) {
    let LeanSubmission {
        query,
        hypotheses,
        envelope,
        artifact,
        standard_axioms,
        limits,
    } = submission;
    let (atoms, allowed) = (hypotheses.len(), standard_axioms.len());
    let dependencies = envelope.dependencies.len();
    put(
        out,
        format_args!("proof {atoms} {dependencies} {allowed}\nquery"),
    );
    encode_atom(out, query);
    for hypothesis in hypotheses {
        out.push_str("\nhypothesis");
        encode_atom(out, hypothesis);
    }
    for (name, hash) in &envelope.dependencies {
        out.push_str("\ndependency");
        encode_text(out, name);
        encode_text(out, hash);
    }
    for axiom in standard_axioms {
        out.push_str("\nallow");
        encode_text(out, axiom);
    }
    let lean::Limits {
        wall_ms,
        memory_bytes,
        heartbeats,
        output_bytes,
    } = limits;
    put(
        out,
        format_args!("\nlimits {wall_ms} {memory_bytes} {heartbeats} {output_bytes}"),
    );
    put(out, format_args!("\nenvelope {}", envelope.theory));
    for text in [
        &envelope.toolchain,
        &envelope.toolchain_sha256,
        &envelope.prelude_sha256,
        &envelope.statement,
        &envelope.statement_sha256,
        &envelope.artifact_module,
        &envelope.artifact_sha256,
        &envelope.theorem,
        &envelope.check,
    ] {
        encode_text(out, text);
    }
    out.push_str("\nartifact");
    encode_text(out, artifact);
    out.push('\n');
}

/// One line per change; a theory takes one more per axiom and rule, a proof
/// one more per part.
fn encode(changes: &[Change]) -> String {
    let mut out = String::new();
    for change in changes {
        match change {
            Change::Support(e) => encode_evidence(&mut out, "support", e),
            Change::Dispute(e) => encode_evidence(&mut out, "dispute", e),
            Change::Assess(e, range) => {
                let (lower, upper) = range.bounds();
                encode_evidence(&mut out, &format!("assess {lower} {upper}"), e);
            }
            Change::Calibrate => out.push_str("calibrate\n"),
            Change::Withdraw(id) => put(&mut out, format_args!("withdraw {}\n", id.local)),
            Change::Clock(tick) => put(&mut out, format_args!("clock {tick}\n")),
            Change::Theory(theory) => encode_theory(&mut out, theory),
            Change::Verifier(verifier, standing) => {
                let verifier = match verifier {
                    Verifier::Horn => "verifier",
                    Verifier::Lean => "verifier lean",
                };
                let standing = match standing {
                    Standing::Accepted => "accepted",
                    Standing::Retired => "retired",
                };
                put(&mut out, format_args!("{verifier} {standing}\n"));
            }
            Change::Proof(submission) => encode_submission(&mut out, submission),
            Change::WithdrawProof(id) => {
                put(&mut out, format_args!("withdraw-proof {}\n", id.value()));
            }
        }
    }
    out
}

type Fields<'b> = std::str::Split<'b, char>;

fn decode_atom(predicate: &str, fields: &mut Fields<'_>) -> Option<Atom> {
    let predicate = match predicate {
        "ancestor" => Predicate::Ancestor,
        "likes" => Predicate::Likes,
        "parent" => Predicate::Parent,
        "prami" => Predicate::Prami,
        _ => return None,
    };
    Atom::new(predicate, fields.next()?, fields.next()?).ok()
}

fn decode_text(text: &str) -> Option<String> {
    let mut bytes = Vec::with_capacity(text.len());
    let mut rest = text.as_bytes();
    while let Some((&first, tail)) = rest.split_first() {
        rest = tail;
        if first == b'%' {
            let hex = std::str::from_utf8(rest.get(..2)?).ok()?;
            bytes.push(u8::from_str_radix(hex, 16).ok()?);
            rest = &rest[2..];
        } else {
            bytes.push(first);
        }
    }
    String::from_utf8(bytes).ok()
}

fn decode_evidence(fields: &mut Fields<'_>) -> Option<Evidence> {
    let expires_at = match fields.next()? {
        "-" => None,
        tick => Some(tick.parse().ok()?),
    };
    let atom = decode_atom(fields.next()?, fields)?;
    Some(Evidence {
        origin: decode_text(fields.next()?)?,
        atom,
        expires_at,
    })
}

/// The lines after `proof <hypotheses> <dependencies> <allowed axioms>`.
fn decode_submission<'b>(
    fields: &mut Fields<'b>,
    lines: &mut impl Iterator<Item = &'b str>,
) -> Option<LeanSubmission> {
    let mut count = || fields.next()?.parse::<usize>().ok();
    let (atoms, dependencies, allowed) = (count()?, count()?, count()?);
    let mut line = |word: &str| -> Option<Fields<'b>> {
        let mut fields = lines.next()?.split(' ');
        (fields.next()? == word).then_some(fields)
    };
    let text = |fields: &mut Fields<'b>| decode_text(fields.next()?);
    let mut fields = line("query")?;
    let query = decode_atom(fields.next()?, &mut fields)?;
    let mut hypotheses = Vec::new();
    for _ in 0..atoms {
        let mut fields = line("hypothesis")?;
        hypotheses.push(decode_atom(fields.next()?, &mut fields)?);
    }
    let mut pinned = BTreeMap::new();
    for _ in 0..dependencies {
        let mut fields = line("dependency")?;
        pinned.insert(text(&mut fields)?, text(&mut fields)?);
    }
    let mut standard_axioms = BTreeSet::new();
    for _ in 0..allowed {
        standard_axioms.insert(text(&mut line("allow")?)?);
    }
    let mut fields = line("limits")?;
    let mut limit = || fields.next()?.parse::<u64>().ok();
    let limits = lean::Limits {
        wall_ms: limit()?,
        memory_bytes: limit()?,
        heartbeats: limit()?,
        output_bytes: limit()?,
    };
    let mut fields = line("envelope")?;
    let theory = fields.next()?.parse().ok()?;
    let mut next = || text(&mut fields);
    let envelope = LeanEnvelope {
        theory,
        toolchain: next()?,
        toolchain_sha256: next()?,
        dependencies: pinned,
        prelude_sha256: next()?,
        statement: next()?,
        statement_sha256: next()?,
        artifact_module: next()?,
        artifact_sha256: next()?,
        theorem: next()?,
        check: next()?,
    };
    Some(LeanSubmission {
        query,
        hypotheses,
        envelope,
        artifact: text(&mut line("artifact")?)?,
        standard_axioms,
        limits,
    })
}

/// The axiom and rule lines after `theory <axioms> <rules>`.
fn decode_theory_lines<'b>(
    kernel: &TrustedKernel,
    fields: &mut Fields<'b>,
    lines: &mut impl Iterator<Item = &'b str>,
) -> Option<Arc<Theory>> {
    let axiom_count: usize = fields.next()?.parse().ok()?;
    let rule_count: usize = fields.next()?.parse().ok()?;
    let mut axioms = BTreeSet::new();
    for _ in 0..axiom_count {
        let mut fields = lines.next()?.strip_prefix("axiom ")?.split(' ');
        axioms.insert(decode_atom(fields.next()?, &mut fields)?);
    }
    let mut rules = Vec::new();
    for _ in 0..rule_count {
        let mut fields = lines.next()?.strip_prefix("rule ")?.split(' ');
        let head = decode_atom(fields.next()?, &mut fields)?;
        let mut body = Vec::new();
        while let Some(predicate) = fields.next() {
            body.push(decode_atom(predicate, &mut fields)?);
        }
        rules.push(Rule::new(head, body).ok()?);
    }
    kernel.theory(axioms, rules).map(Arc::new)
}

/// `None` unless the body is exactly what [`encode_theory`] writes.
fn decode_theory(kernel: &TrustedKernel, body: &str) -> Option<Arc<Theory>> {
    let mut lines = body.lines();
    let mut fields = lines.next()?.strip_prefix("theory ")?.split(' ');
    let theory = decode_theory_lines(kernel, &mut fields, &mut lines)?;
    let mut again = String::new();
    encode_theory(&mut again, &theory);
    (again == body).then_some(theory)
}

/// Apply one stored commit. `None` unless the body is exactly what [`encode`]
/// writes for a commit that the base accepts.
fn replay<'k>(
    kernel: &TrustedKernel,
    mut base: EvidenceBase<'k>,
    body: &str,
) -> Option<EvidenceBase<'k>> {
    let mut changes = Vec::new();
    let mut lines = body.lines();
    while let Some(line) = lines.next() {
        let mut fields = line.split(' ');
        changes.push(match fields.next()? {
            "support" => Change::Support(decode_evidence(&mut fields)?),
            "dispute" => Change::Dispute(decode_evidence(&mut fields)?),
            "assess" => {
                let (lower, upper) = (fields.next()?.parse().ok()?, fields.next()?.parse().ok()?);
                let range = Range::new(lower, upper)?;
                Change::Assess(decode_evidence(&mut fields)?, range)
            }
            "calibrate" => Change::Calibrate,
            "withdraw" => Change::Withdraw(base.evidence_id(fields.next()?.parse().ok()?)?),
            "clock" => Change::Clock(fields.next()?.parse().ok()?),
            "theory" => Change::Theory(decode_theory_lines(kernel, &mut fields, &mut lines)?),
            "verifier" => {
                let (verifier, standing) = match fields.next()? {
                    "lean" => (Verifier::Lean, fields.next()?),
                    standing => (Verifier::Horn, standing),
                };
                let standing = match standing {
                    "accepted" => Standing::Accepted,
                    "retired" => Standing::Retired,
                    _ => return None,
                };
                Change::Verifier(verifier, standing)
            }
            "proof" => Change::Proof(Arc::new(decode_submission(&mut fields, &mut lines)?)),
            "withdraw-proof" => Change::WithdrawProof(base.proof_id(fields.next()?.parse().ok()?)?),
            _ => return None,
        });
    }
    if encode(&changes) != body {
        return None;
    }
    base.revise(kernel, base.revision(), changes, 0).ok()?;
    Some(base)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::epistemic::{revision::Verdict, test_kernel};
    use crate::Limits;
    use std::fs;

    /// The one operation that fails. The others work on the real file.
    #[derive(Clone, Copy, Debug, Eq, PartialEq)]
    enum Fault {
        /// Only the first bytes get written.
        Append(usize),
        /// Before or after the file got shorter.
        TruncateBefore,
        TruncateAfter,
        /// The bytes are written, but no sync takes place.
        Sync,
        SyncDirectory,
    }

    struct Faulty {
        disk: Disk,
        fault: Fault,
    }

    fn fail() -> io::Result<()> {
        Err(io::Error::other("injected"))
    }

    impl Storage for Faulty {
        fn len(&self) -> io::Result<u64> {
            self.disk.len()
        }
        fn read(&mut self) -> io::Result<Vec<u8>> {
            self.disk.read()
        }
        fn append(&mut self, bytes: &[u8]) -> io::Result<()> {
            let Fault::Append(keep) = self.fault else {
                return self.disk.append(bytes);
            };
            self.disk.append(&bytes[..keep])?;
            fail()
        }
        fn truncate(&mut self, len: u64) -> io::Result<()> {
            if self.fault != Fault::TruncateBefore {
                self.disk.truncate(len)?;
            }
            match self.fault {
                Fault::TruncateBefore | Fault::TruncateAfter => fail(),
                _ => Ok(()),
            }
        }
        fn sync(&mut self) -> io::Result<()> {
            if self.fault == Fault::Sync {
                return fail();
            }
            self.disk.sync()
        }
        fn sync_directory(&mut self) -> io::Result<()> {
            if self.fault == Fault::SyncDirectory {
                return fail();
            }
            self.disk.sync_directory()
        }
    }

    struct Scratch(PathBuf);

    impl Scratch {
        fn new(name: &str) -> Self {
            let name = format!("logistream-journal-{name}-{}", std::process::id());
            let path = std::env::temp_dir().join(name);
            let _ = fs::remove_file(&path);
            Self(path)
        }
        fn faulty(&self, options: &mut OpenOptions, fault: Fault) -> Box<Faulty> {
            let disk = Disk::open(&self.0, options).unwrap();
            Box::new(Faulty { disk, fault })
        }
    }

    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = fs::remove_file(&self.0);
        }
    }

    fn atom() -> Atom {
        Atom::new(Predicate::Parent, "a", "b").unwrap()
    }

    fn theory() -> Arc<Theory> {
        let theory = test_kernel().theory(BTreeSet::new(), Vec::new());
        Arc::new(theory.unwrap())
    }

    /// A file at revision 1, where `atom()` is supported by record 0.
    fn supported(path: &Scratch) -> Journal<'static> {
        let kernel = test_kernel();
        let mut journal = Journal::create(kernel, &path.0, theory()).unwrap();
        let support = Change::Support(Evidence {
            origin: "1".into(),
            atom: atom(),
            expires_at: None,
        });
        journal.commit(kernel, 0, vec![support], 0).unwrap();
        journal
    }

    /// R25: writing fails after every number of bytes, or only the sync does.
    #[test]
    fn failed_commits_stop_the_journal_and_leave_one_whole_revision() {
        let kernel = test_kernel();
        let limits = Limits { fuel: 9, nodes: 9 };
        let path = Scratch::new("commit");
        let journal = supported(&path);
        let before = fs::read(&path.0).unwrap();
        let withdraw = encode(&[Change::Withdraw(journal.base.evidence_id(0).unwrap())]);
        let size = frame(&journal.tip.digest, &withdraw).0.len();
        let faults = (0..=size).map(Fault::Append).chain([Fault::Sync]);
        for fault in faults {
            fs::write(&path.0, &before).unwrap();
            let mut journal = Journal::open(kernel, &path.0, None).unwrap();
            let id = journal.base().unwrap().evidence_id(0).unwrap();
            journal.storage = path.faulty(&mut OpenOptions::new(), fault);
            let failed = journal.commit(kernel, 1, vec![Change::Withdraw(id.clone())], 9);
            assert!(matches!(failed, Err(JournalError::Io(_))));
            // The withdrawal may be stored, so nothing is answered any more.
            assert!(journal.base().is_none());
            let again = journal.commit(kernel, 1, vec![Change::Withdraw(id)], 9);
            assert!(matches!(again, Err(JournalError::Stopped)));

            let journal = Journal::open(kernel, &path.0, None).unwrap();
            let kept = match fault {
                Fault::Append(keep) if keep < size => keep,
                _ => 0,
            };
            let stored = matches!(fault, Fault::Sync) || fault == Fault::Append(size);
            assert_eq!(journal.tip().revision, 1 + usize::from(stored));
            assert_eq!(journal.discarded().len(), kept);
            let answer = journal.base().unwrap().ask(&atom(), limits);
            match answer.verdict() {
                Verdict::NotDerived => assert!(stored),
                Verdict::Supported { .. } => assert!(!stored),
                other => panic!("{fault:?}: {other:?}"),
            }
        }
    }

    /// R30: a failed creation leaves an incomplete file, which does not open,
    /// or the whole first revision, which does.
    #[test]
    fn failed_creation_is_unconfirmed() {
        let kernel = test_kernel();
        let path = Scratch::new("create");
        let size = {
            Journal::create(kernel, &path.0, theory()).unwrap();
            fs::read(&path.0).unwrap().len()
        };
        let appends = (0..=size).map(Fault::Append);
        for fault in appends.chain([Fault::Sync, Fault::SyncDirectory]) {
            fs::remove_file(&path.0).unwrap();
            let storage = path.faulty(OpenOptions::new().create_new(true), fault);
            let failed = Journal::create_on(storage, kernel, theory());
            assert!(matches!(failed, Err(JournalError::CreateUnconfirmed(_))));
            let whole = !matches!(fault, Fault::Append(keep) if keep < size);
            match Journal::open(kernel, &path.0, None) {
                Ok(journal) => assert!(whole && journal.tip().revision == 0),
                Err(JournalError::Corrupt { .. }) => assert!(!whole),
                Err(e) => panic!("{fault:?}: {e}"),
            }
            // Never overwritten, whatever it holds.
            let left = fs::read(&path.0).unwrap();
            let again = Journal::create(kernel, &path.0, theory());
            assert!(matches!(again, Err(JournalError::Io(_))));
            assert_eq!(fs::read(&path.0).unwrap(), left);
        }
    }

    /// R31: the bytes of an interrupted write are handed over even if cutting
    /// them off fails, and the next opening finds the same revision.
    #[test]
    fn failed_recovery_returns_the_bytes_and_can_be_repeated() {
        const FAULTS: [Fault; 4] = [
            Fault::TruncateBefore,
            Fault::TruncateAfter,
            Fault::Sync,
            Fault::SyncDirectory,
        ];
        let kernel = test_kernel();
        let path = Scratch::new("recover");
        let tip = supported(&path).tip().clone();
        let whole = fs::read(&path.0).unwrap();
        let (next, _) = frame(&tip.digest, "clock 5\n");
        for torn in [&next[..1], &next[..HEADER], &next[..next.len() - 1]] {
            let bytes = [&whole, torn].concat();
            for fault in FAULTS {
                fs::write(&path.0, &bytes).unwrap();
                let storage = path.faulty(&mut OpenOptions::new(), fault);
                match Journal::open_on(storage, kernel, Some(&tip)) {
                    Err(JournalError::CutUnconfirmed { discarded, .. }) => {
                        assert_eq!(discarded, torn);
                    }
                    Err(e) => panic!("{fault:?}: {e}"),
                    Ok(_) => panic!("{fault:?} was not reported"),
                }
                let uncut = fault == Fault::TruncateBefore;
                let left = fs::read(&path.0).unwrap();
                assert_eq!(left, if uncut { &bytes[..] } else { &whole[..] });
                let journal = Journal::open(kernel, &path.0, Some(&tip)).unwrap();
                assert_eq!(*journal.tip(), tip);
                assert_eq!(journal.discarded(), if uncut { torn } else { &[] });
            }
        }
        // Without an interrupted write there is nothing to cut or to return.
        for fault in [Fault::Sync, Fault::SyncDirectory] {
            let storage = path.faulty(&mut OpenOptions::new(), fault);
            let failed = Journal::open_on(storage, kernel, Some(&tip));
            assert!(matches!(failed, Err(JournalError::Io(_))));
            assert_eq!(fs::read(&path.0).unwrap(), whole);
        }
    }
}
