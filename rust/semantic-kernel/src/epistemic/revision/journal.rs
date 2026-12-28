//! One append-only file for the commits of an [`EvidenceBase`] (#74 stage 2a,
//! docs/evidence-revision-contract.md).
//!
//! Only what was told is stored. Opening replays it under the capability, so
//! no stored conclusion or certificate is ever trusted. The hash chain finds
//! damage and mix-ups; it does not authenticate the file. Whoever can write
//! the file can add axioms.
use super::{Change, Evidence, EvidenceBase, Report, ReviseError, Verifier};
use crate::epistemic::{Theory, TrustedKernel};
use crate::lean::{predicate, sha256_hex};
use crate::{Atom, Predicate, Rule};
use std::collections::BTreeSet;
use std::fmt::{self, Write as _};
use std::fs::{File, OpenOptions};
use std::io::{self, Read, Seek, SeekFrom, Write as _};
use std::path::Path;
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
            Self::Io(e) => Some(e),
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

/// Where frames go. `Ok` means the bytes are durable.
trait Sink: Send + Sync {
    fn len(&self) -> io::Result<u64>;
    fn append(&mut self, bytes: &[u8]) -> io::Result<()>;
}

impl Sink for File {
    fn len(&self) -> io::Result<u64> {
        Ok(self.metadata()?.len())
    }
    fn append(&mut self, bytes: &[u8]) -> io::Result<()> {
        self.seek(SeekFrom::End(0))?;
        self.write_all(bytes)?;
        self.sync_all()
    }
}

/// An [`EvidenceBase`] whose commits are on disk before they take effect.
///
/// One process may write a file at a time; the caller sees to that.
pub struct Journal<'k> {
    sink: Box<dyn Sink>,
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
    /// Fails if the file exists or cannot be made durable. A file left by a
    /// failed or interrupted call holds no history and does not open.
    pub fn create(
        kernel: &'k TrustedKernel,
        path: &Path,
        theory: Arc<Theory>,
    ) -> Result<Self, JournalError> {
        let mut body = String::new();
        encode_theory(&mut body, &theory);
        let (frame, digest) = frame(&sha256_hex(MAGIC.as_bytes()), &body);
        let mut bytes = MAGIC.as_bytes().to_vec();
        bytes.extend(frame);
        let mut file = OpenOptions::new()
            .read(true)
            .write(true)
            .create_new(true)
            .open(path)?;
        file.append(&bytes)?;
        sync_directory(path)?;
        Ok(Self {
            sink: Box::new(file),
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
    /// Fails without changing the file if anything else is wrong with it.
    pub fn open(
        kernel: &'k TrustedKernel,
        path: &Path,
        known: Option<&Tip>,
    ) -> Result<Self, JournalError> {
        let mut file = OpenOptions::new().read(true).write(true).open(path)?;
        let mut bytes = Vec::new();
        file.read_to_end(&mut bytes)?;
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
        // `create` never succeeded without the first frame.
        let base = base.ok_or(JournalError::Corrupt { offset: at })?;
        let discarded = bytes.split_off(at);
        if !discarded.is_empty() {
            file.set_len(at as u64)?;
        }
        // A frame may be complete but not yet durable if its writer died.
        file.sync_all()?;
        sync_directory(path)?;
        Ok(Self {
            sink: Box::new(file),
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
        if self.sink.len()? != self.len {
            return Err(JournalError::ChangedByOthers);
        }
        self.sink.append(&frame)?;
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

/// Make a new directory entry durable.
fn sync_directory(path: &Path) -> io::Result<()> {
    if cfg!(unix) {
        let parent = path.parent().filter(|p| !p.as_os_str().is_empty());
        File::open(parent.unwrap_or(Path::new(".")))?.sync_all()?;
    }
    Ok(())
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
    out.push(' ');
    for byte in evidence.origin.bytes() {
        if byte.is_ascii_graphic() && byte != b'%' {
            out.push(char::from(byte));
        } else {
            put(out, format_args!("%{byte:02X}"));
        }
    }
    out.push('\n');
}

/// One line per change; a theory takes one more per axiom and rule.
fn encode(changes: &[Change]) -> String {
    let mut out = String::new();
    for change in changes {
        match change {
            Change::Support(e) => encode_evidence(&mut out, "support", e),
            Change::Dispute(e) => encode_evidence(&mut out, "dispute", e),
            Change::Withdraw(id) => put(&mut out, format_args!("withdraw {}\n", id.local)),
            Change::Clock(tick) => put(&mut out, format_args!("clock {tick}\n")),
            Change::Theory(theory) => encode_theory(&mut out, theory),
            Change::Verifier(Verifier::Accepted) => out.push_str("verifier accepted\n"),
            Change::Verifier(Verifier::Retired) => out.push_str("verifier retired\n"),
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

fn decode_origin(text: &str) -> Option<String> {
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
        origin: decode_origin(fields.next()?)?,
        atom,
        expires_at,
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
            "withdraw" => Change::Withdraw(base.evidence_id(fields.next()?.parse().ok()?)?),
            "clock" => Change::Clock(fields.next()?.parse().ok()?),
            "theory" => Change::Theory(decode_theory_lines(kernel, &mut fields, &mut lines)?),
            "verifier" => Change::Verifier(match fields.next()? {
                "accepted" => Verifier::Accepted,
                "retired" => Verifier::Retired,
                _ => return None,
            }),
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
    use crate::epistemic::revision::Verdict;
    use crate::Limits;
    use std::path::PathBuf;

    /// Writes only the first bytes, then fails; or writes all, then fails to
    /// make them durable.
    struct Failing {
        file: File,
        keep: usize,
    }

    impl Sink for Failing {
        fn len(&self) -> io::Result<u64> {
            Sink::len(&self.file)
        }
        fn append(&mut self, bytes: &[u8]) -> io::Result<()> {
            self.file.append(&bytes[..self.keep.min(bytes.len())])?;
            Err(io::Error::other("injected"))
        }
    }

    struct Scratch(PathBuf);

    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = std::fs::remove_file(&self.0);
        }
    }

    /// R25: at every byte of the write, and at the fsync after it.
    #[test]
    fn failed_writes_stop_the_journal_and_leave_one_whole_revision() {
        let kernel = crate::epistemic::test_kernel();
        let atom = Atom::new(Predicate::Parent, "a", "b").unwrap();
        let limits = Limits { fuel: 9, nodes: 9 };
        let support = Change::Support(Evidence {
            origin: "1".into(),
            atom: atom.clone(),
            expires_at: None,
        });
        let name = format!("logistream-journal-unit-{}", std::process::id());
        let path = Scratch(std::env::temp_dir().join(name));
        let _ = std::fs::remove_file(&path.0);
        let theory = kernel.theory(BTreeSet::new(), Vec::new()).unwrap();
        let mut journal = Journal::create(kernel, &path.0, Arc::new(theory)).unwrap();
        journal.commit(kernel, 0, vec![support], 0).unwrap();
        let before = std::fs::read(&path.0).unwrap();
        let withdraw = encode(&[Change::Withdraw(journal.base.evidence_id(0).unwrap())]);
        let size = frame(&journal.tip.digest, &withdraw).0.len();
        for keep in 0..=size {
            std::fs::write(&path.0, &before).unwrap();
            let mut journal = Journal::open(kernel, &path.0, None).unwrap();
            let id = journal.base().unwrap().evidence_id(0).unwrap();
            let file = OpenOptions::new().write(true).open(&path.0).unwrap();
            journal.sink = Box::new(Failing { file, keep });
            let failed = journal.commit(kernel, 1, vec![Change::Withdraw(id.clone())], 9);
            assert!(matches!(failed, Err(JournalError::Io(_))));
            // The withdrawal may be stored, so `a` is not answered any more.
            assert!(journal.base().is_none());
            let again = journal.commit(kernel, 1, vec![Change::Withdraw(id)], 9);
            assert!(matches!(again, Err(JournalError::Stopped)));

            let journal = Journal::open(kernel, &path.0, None).unwrap();
            let stored = keep == size;
            assert_eq!(journal.tip().revision, 1 + usize::from(stored));
            assert_eq!(journal.discarded().len(), if stored { 0 } else { keep });
            let answer = journal.base().unwrap().ask(&atom, limits);
            assert_eq!(matches!(answer.verdict(), Verdict::NotDerived), stored);
            assert_eq!(
                matches!(answer.verdict(), Verdict::Supported { .. }),
                !stored
            );
        }
    }
}
