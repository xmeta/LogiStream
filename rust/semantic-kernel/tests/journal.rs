//! Counterexamples R21 to R31 and R44 of docs/evidence-revision-contract.md.
//! R25, R30 and R31 need injected failures and are unit tests.
use logistream_semantic_kernel::{
    epistemic::{
        revision::{
            journal::{Journal, JournalError, Tip},
            proofs::LeanSubmission,
            Change, Evidence, EvidenceBase, ReviseError, Standing, Verdict, Verifier,
        },
        Theory, TrustedKernel,
    },
    lean::{self, sha256_hex, LeanEnvelope},
    Atom, Limits, Predicate, Rule,
};
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, OnceLock};

const FUEL: usize = 10_000;
const LIMITS: Limits = Limits {
    fuel: 1_000,
    nodes: 1_000,
};
const ATOMS: [&str; 6] = ["a", "b", "c", "d", "e", "f"];

fn kernel() -> &'static TrustedKernel {
    static K: OnceLock<TrustedKernel> = OnceLock::new();
    K.get_or_init(|| TrustedKernel::bootstrap().expect("first bootstrap in this process"))
}

fn atom(x: &str) -> Atom {
    Atom::new(Predicate::Parent, x, "x").unwrap()
}

fn theory(axioms: &[&str], rules: &[(&str, &[&str])]) -> Arc<Theory> {
    let axioms = axioms.iter().map(|a| atom(a)).collect();
    let rules = rules
        .iter()
        .map(|(h, b)| Rule::new(atom(h), b.iter().map(|x| atom(x)).collect()).unwrap())
        .collect();
    Arc::new(kernel().theory(axioms, rules).unwrap())
}

fn evidence(origin: &str, x: &str, expires_at: Option<u64>) -> Evidence {
    Evidence {
        origin: origin.into(),
        atom: atom(x),
        expires_at,
    }
}

fn support(origin: &str, x: &str) -> Change {
    Change::Support(evidence(origin, x, None))
}

/// A path of its own, removed at the end.
struct Scratch(PathBuf);

impl Scratch {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let n = NEXT.fetch_add(1, Ordering::Relaxed);
        let name = format!("logistream-journal-{}-{n}", std::process::id());
        let path = std::env::temp_dir().join(name);
        let _ = fs::remove_file(&path);
        Self(path)
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

fn open(path: &Path, known: Option<&Tip>) -> Result<Journal<'static>, JournalError> {
    let mut journal = Journal::open(kernel(), path, known)?;
    assert!(journal.settle(&mut FUEL.clone()));
    Ok(journal)
}

fn commit(journal: &mut Journal<'_>, changes: Vec<Change>) {
    let seen = journal.tip().revision;
    journal.commit(kernel(), seen, changes, FUEL).unwrap();
}

/// Kinds of all answers, and all records.
fn kinds(base: &EvidenceBase<'_>) -> Vec<String> {
    let mut seen = records(base);
    seen.extend(ATOMS.iter().map(|x| {
        let answer = base.ask(&atom(x), LIMITS);
        match answer.verdict() {
            Verdict::Certain(_) => "certain".into(),
            Verdict::Supported { .. } => "supported".into(),
            other => format!("{other:?}"),
        }
    }));
    seen
}

fn records(base: &EvidenceBase<'_>) -> Vec<String> {
    let mut seen = vec![format!("{} {}", base.revision(), base.clock())];
    let ids = (0..).map_while(|i| base.evidence_id(i));
    seen.extend(ids.map(|id| format!("{:?} {}", base.evidence(&id), base.is_active(&id))));
    seen
}

/// Everything a reader can see, with evidence as positions.
fn view(base: &EvidenceBase<'_>) -> Vec<String> {
    let mut seen = records(base);
    seen.extend(ATOMS.iter().map(|x| {
        let answer = base.ask(&atom(x), LIMITS);
        let verdict = match answer.verdict() {
            Verdict::Certain(_) => "certain".to_string(),
            Verdict::Supported { evidence, .. } => format!("{evidence:?}"),
            other => format!("{other:?}"),
        };
        format!("{x}: {verdict} {:?}", answer.disputes())
    }));
    seen
}

/// One commit of every kind; the files of most tests.
fn sample(path: &Path) -> (Vec<Tip>, Vec<Vec<String>>) {
    let rules: [(&str, &[&str]); 2] = [("b", &["a"]), ("d", &["b", "c"])];
    let mut j = Journal::create(kernel(), path, theory(&["e"], &rules)).unwrap();
    assert!(j.settle(&mut FUEL.clone()));
    let mut states = vec![(j.tip().clone(), view(j.base().unwrap()))];
    type Commit = dyn Fn(&Journal<'_>) -> Vec<Change>;
    let commits: [&Commit; 4] = [
        &|_| {
            vec![
                support("報告 1%\n", "a"),
                Change::Support(evidence("2", "c", Some(7))),
            ]
        },
        &|_| vec![Change::Dispute(evidence("3", "a", None)), Change::Clock(3)],
        &|j| {
            vec![
                Change::Withdraw(j.base().unwrap().evidence_id(0).unwrap()),
                Change::Verifier(Verifier::Horn, Standing::Retired),
            ]
        },
        &|_| {
            vec![
                Change::Theory(theory(&["a"], &[("f", &["a"])])),
                Change::Verifier(Verifier::Horn, Standing::Accepted),
            ]
        },
    ];
    for changes in commits {
        let changes = changes(&j);
        commit(&mut j, changes);
        states.push((j.tip().clone(), view(j.base().unwrap())));
    }
    states.into_iter().unzip()
}

fn is_corrupt(path: &Path) -> bool {
    let before = fs::read(path).unwrap();
    let refused = matches!(open(path, None), Err(JournalError::Corrupt { .. }));
    refused && fs::read(path).unwrap() == before
}

/// The digests come from an independent SHA-256 (Python hashlib, chained as
/// the contract says), so this pins the format and not just a round trip.
#[test]
fn stored_bytes_are_the_documented_format() {
    let path = Scratch::new();
    sample(&path.0);
    assert_eq!(fs::read_to_string(&path.0).unwrap(), GOLDEN);
}

const GOLDEN: &str = "\
logistream-evidence/1
000000000000005d ba75b6c8fdd09e764b6ec2186f44b7b590bb0d729152767e4169496b84301c96 917398b5727a1e03
theory 1 2
axiom parent e x
rule parent b x parent a x
rule parent d x parent b x parent c x
0000000000000049 971a7604f5c85e8606c8fdc0a39b4d9ecce9fc67f239de34efb672b6045b3742 7ee8792590c40f98
support - parent a x %E5%A0%B1%E5%91%8A%201%25%0A
support 7 parent c x 2
000000000000001f c158d1ebf4b52874cfb2055bee9304e456c95f26ff2f8c34d670f463a7214676 0a481d4f8ba3879a
dispute - parent a x 3
clock 3
000000000000001c a9e42b87ea7ac0b1313c28c35221a574469db38dd8a67e1352b9171f7a9e53f0 25411e7a720e7ae7
withdraw 0
verifier retired
0000000000000049 d704e87134349df41544930564d47f7087656c8e8163f8ba7cfbd1eee9fc658a f56e00738ac48d6e
theory 1 1
axiom parent a x
rule parent f x parent a x
verifier accepted
";

/// A record that no check would accept, with every kind of character.
fn submission() -> LeanSubmission {
    LeanSubmission {
        query: atom("a"),
        hypotheses: vec![atom("c"), atom("b"), atom("c")],
        envelope: LeanEnvelope {
            theory: 9,
            toolchain: String::new(),
            toolchain_sha256: "1f".into(),
            dependencies: [("D.E".to_string(), "2f".to_string())].into(),
            prelude_sha256: "3".into(),
            statement: "p → q".into(),
            statement_sha256: "4".into(),
            artifact_module: "M".into(),
            artifact_sha256: "5".into(),
            theorem: "t".into(),
            check: String::new(),
        },
        artifact: "import M\r\n\n%41 «証明»\t\u{0}\u{2028}\n".into(),
        standard_axioms: ["propext".to_string(), "Quot.sound".to_string()].into(),
        limits: lean::Limits {
            wall_ms: 0,
            memory_bytes: u64::MAX,
            heartbeats: 2,
            output_bytes: 3,
        },
    }
}

/// R44. The lines are fixed here; the files of stage 2a are `GOLDEN`.
#[test]
fn proofs_are_stored_as_submitted_and_come_back_unchecked() {
    let path = Scratch::new();
    let mut j = Journal::create(kernel(), &path.0, theory(&[], &[])).unwrap();
    let proof = || Change::Proof(Arc::new(submission()));
    commit(&mut j, vec![proof(), proof()]);
    let first = j.base().unwrap().proof_id(0).unwrap();
    let changes = vec![
        Change::WithdrawProof(first.clone()),
        Change::Verifier(Verifier::Lean, Standing::Retired),
        Change::Verifier(Verifier::Lean, Standing::Accepted),
    ];
    commit(&mut j, changes);
    let lines = "\
proof 3 1 2
query parent a x
hypothesis parent c x
hypothesis parent b x
hypothesis parent c x
dependency D.E 2f
allow Quot.sound
allow propext
limits 0 18446744073709551615 2 3
envelope 9  1f 3 p%20%E2%86%92%20q 4 M 5 t 
artifact import%20M%0D%0A%0A%2541%20%C2%AB%E8%A8%BC%E6%98%8E%C2%BB%09%00%E2%80%A8%0A
";
    let text = fs::read_to_string(&path.0).unwrap();
    assert!(text.contains(&format!("\n{lines}{lines}")), "{text}");
    assert!(text.ends_with("\nwithdraw-proof 0\nverifier lean retired\nverifier lean accepted\n"));
    drop(j);

    let j = open(&path.0, None).unwrap();
    let base = j.base().unwrap();
    let ids: Vec<_> = (0..).map_while(|i| base.proof_id(i)).collect();
    assert_eq!(ids.len(), 2);
    assert!(ids.iter().all(|id| base.proof(id) == Some(&submission())));
    assert_eq!(base.unchecked().collect::<Vec<_>>(), vec![ids[1].clone()]);
    assert!(base.certificate(&ids[1]).is_none());
    // R28 for proofs.
    assert!(base.proof(&first).is_none());
}

struct Lcg(u64);

impl Lcg {
    fn below(&mut self, n: usize) -> usize {
        self.0 = self
            .0
            .wrapping_mul(6_364_136_223_846_793_005)
            .wrapping_add(1_442_695_040_888_963_407);
        (self.0 >> 33) as usize % n
    }
}

#[test]
fn r21_reopening_matches_the_base_in_memory() {
    let mut reopened = 0;
    for seed in 0..12 {
        let mut rng = Lcg(seed);
        let path = Scratch::new();
        let first = theory(&[], &[("b", &["a"]), ("c", &["b"]), ("b", &["c"])]);
        let mut journal = Journal::create(kernel(), &path.0, Arc::clone(&first)).unwrap();
        let mut memory = EvidenceBase::new(kernel(), first);
        assert!(journal.settle(&mut FUEL.clone()) && memory.settle(&mut FUEL.clone()));
        let (mut records, mut clock) = (0, 0);
        for step in 0..40 {
            let x = ATOMS[rng.below(ATOMS.len())];
            let y = ATOMS[rng.below(ATOMS.len())];
            let expires_at = (rng.below(3) == 0).then(|| clock + 1 + rng.below(6) as u64);
            let told = evidence(&format!("{step}"), x, expires_at);
            // Withdrawals name a record of the base they are given to.
            let kind = rng.below(10);
            let target = rng.below(records.max(1));
            let changed = theory(&[x], &[(y, &[x]), ("c", &["b"]), (x, &[y, "d"])]);
            clock += u64::from(kind == 7);
            let changes = |base: &EvidenceBase<'_>| match kind {
                0..=3 => vec![Change::Support(told.clone())],
                4 => vec![Change::Dispute(told.clone())],
                5 | 6 => base
                    .evidence_id(target)
                    .map(Change::Withdraw)
                    .into_iter()
                    .collect(),
                7 => vec![Change::Clock(clock)],
                8 => vec![Change::Theory(Arc::clone(&changed))],
                _ => vec![Change::Verifier(
                    Verifier::Horn,
                    [Standing::Accepted, Standing::Retired][target % 2],
                )],
            };
            records += usize::from(kind <= 4);
            let seen = memory.revision();
            let told = changes(&memory);
            let stored = changes(journal.base().unwrap());
            let in_memory = memory.revise(kernel(), seen, told, FUEL);
            let on_disk = journal.commit(kernel(), seen, stored, FUEL);
            // Both refuse the same commits, for example a second withdrawal.
            assert_eq!(in_memory.is_ok(), on_disk.is_ok());
            if rng.below(4) == 0 {
                let tip = journal.tip().clone();
                journal = open(&path.0, Some(&tip)).unwrap();
                assert!(journal.discarded().is_empty() && *journal.tip() == tip);
                reopened += 1;
            }
            // Which of several proofs is kept depends on the order of the
            // search, so the kinds of answers agree, not the premises.
            assert_eq!(kinds(journal.base().unwrap()), kinds(&memory));
        }
    }
    assert!(reopened > 50, "{reopened}");
}

#[test]
fn r22_r24_cut_files_recover_or_miss_the_known_tip() {
    let path = Scratch::new();
    let (tips, views) = sample(&path.0);
    let bytes = fs::read(&path.0).unwrap();
    // Frames end where a whole-file read of each prefix changes its revision.
    let mut revisions = Vec::new();
    for cut in 0..=bytes.len() {
        fs::write(&path.0, &bytes[..cut]).unwrap();
        let mut journal = match open(&path.0, None) {
            Ok(journal) => journal,
            Err(e) => {
                assert!(matches!(e, JournalError::Corrupt { .. }) && revisions.is_empty());
                continue;
            }
        };
        let revision = journal.tip().revision;
        assert_eq!(*journal.tip(), tips[revision]);
        assert_eq!(view(journal.base().unwrap()), views[revision]);
        let kept = fs::read(&path.0).unwrap();
        assert_eq!([&kept, journal.discarded()].concat(), bytes[..cut]);
        // Writing goes on after the last whole frame.
        commit(&mut journal, vec![support("next", "f")]);
        let tip = journal.tip().clone();
        assert_eq!(
            open(&path.0, Some(&tip)).unwrap().tip().revision,
            revision + 1
        );
        revisions.push(revision);

        // Every tip up to here is found, and later ones are missed.
        for (r, tip) in tips.iter().enumerate() {
            fs::write(&path.0, &bytes[..cut]).unwrap();
            match open(&path.0, Some(tip)) {
                Ok(_) => assert!(r <= revision),
                Err(e) => {
                    assert!(matches!(e, JournalError::TipMismatch) && r > revision);
                    assert_eq!(fs::read(&path.0).unwrap(), bytes[..cut]);
                }
            }
        }
    }
    assert!(revisions.is_sorted());
    revisions.dedup();
    assert_eq!(revisions, [0, 1, 2, 3, 4]);

    // Another history of the same length.
    let other = Scratch::new();
    let mut j = Journal::create(kernel(), &other.0, theory(&[], &[])).unwrap();
    commit(&mut j, vec![support("1", "a")]);
    assert!(matches!(
        open(&other.0, Some(&tips[1])),
        Err(JournalError::TipMismatch)
    ));
}

#[test]
fn r23_damage_is_refused_and_left_alone() {
    let path = Scratch::new();
    let (tips, _) = sample(&path.0);
    let bytes = fs::read(&path.0).unwrap();
    for i in 0..bytes.len() {
        for flip in [0x01, 0x20, 0x80] {
            let mut bad = bytes.clone();
            bad[i] ^= flip;
            fs::write(&path.0, &bad).unwrap();
            assert!(is_corrupt(&path.0), "byte {i} ^ {flip:#x}");
        }
    }
    // Frame borders: each digest is found 17 bytes into its frame.
    let find = |digest: &str| {
        let mut at = bytes.windows(64).enumerate();
        at.find(|(_, w)| *w == digest.as_bytes()).unwrap().0 - 17
    };
    let mut borders: Vec<usize> = tips.iter().map(|t| find(&t.digest)).collect();
    borders.push(bytes.len());
    let head = &bytes[..borders[0]];
    let frames: Vec<&[u8]> = borders.windows(2).map(|w| &bytes[w[0]..w[1]]).collect();
    assert_eq!(frames.len(), 5);
    for order in [
        &[1, 2, 3, 4][..],
        &[0, 2, 3, 4],
        &[0, 1, 1, 2],
        &[0, 2, 1, 3],
        &[0, 1, 2, 4],
        &[0, 0],
    ] {
        let body: Vec<u8> = order.iter().flat_map(|&i| frames[i]).copied().collect();
        fs::write(&path.0, [head, &body].concat()).unwrap();
        assert!(is_corrupt(&path.0), "{order:?}");
    }
    // A tail of the right length but with other content is not guessed away.
    let mut zeroed = bytes.clone();
    let last = zeroed.len() - 5;
    zeroed[last..].fill(0);
    fs::write(&path.0, &zeroed).unwrap();
    assert!(is_corrupt(&path.0));
}

/// A body that decodes, but is not what the journal writes, is refused even
/// with matching digests. So is a commit that the base refuses.
#[test]
fn r23_only_canonical_and_valid_commits_are_replayed() {
    let path = Scratch::new();
    let j = Journal::create(kernel(), &path.0, theory(&["e"], &[])).unwrap();
    let (bytes, tip) = (fs::read(&path.0).unwrap(), j.tip().digest.clone());
    let framed = |body: &str| {
        let len = format!("{:016x}", body.len());
        let digest = sha256_hex(format!("{tip}{len}{body}").as_bytes());
        let check = sha256_hex(format!("{tip}{len}{digest}").as_bytes());
        let frame = format!("{len} {digest} {}\n{body}", &check[..16]);
        [&bytes, frame.as_bytes()].concat()
    };
    for good in ["clock 3\n", "support - parent a x %25\n", "theory 0 0\n"] {
        fs::write(&path.0, framed(good)).unwrap();
        assert_eq!(open(&path.0, None).unwrap().tip().revision, 1, "{good}");
    }
    for bad in [
        "",
        "\n",
        "clock 3",
        "clock 03\n",
        "clock +3\n",
        "clock 3 \n",
        "clock 3\r\n",
        "clock 0\n",
        "clock 18446744073709551616\n",
        "support - parent a x %\n",
        "support - parent a x %2\n",
        "support - parent a x %7E\n",
        "support - parent a x %c3%A9\n",
        "support - parent a x %FF\n",
        "support - parent a x %20\n",
        "support - parent A x 1\n",
        "support - other a x 1\n",
        "support - parent a x 1\nsupport - parent b x 1\n",
        "withdraw 0\n",
        "support - parent a x 1\nwithdraw 0\n",
        "verifier other\n",
        "theory 1 0\n",
        "theory 2 0\naxiom parent b x\naxiom parent a x\n",
        "theory 2 0\naxiom parent a x\naxiom parent a x\n",
        "theory 0 1\nrule parent a x\n",
        "theory 18446744073709551615 0\n",
        "unknown\n",
    ] {
        fs::write(&path.0, framed(bad)).unwrap();
        assert!(is_corrupt(&path.0), "{bad:?}");
    }
}

#[test]
fn r27_r28_r29_refusals() {
    let path = Scratch::new();
    let mut j = Journal::create(kernel(), &path.0, theory(&[], &[("b", &["a"])])).unwrap();
    assert!(matches!(
        Journal::create(kernel(), &path.0, theory(&[], &[])),
        Err(JournalError::Io(_))
    ));
    commit(&mut j, vec![support("1", "a")]);
    let before = fs::read(&path.0).unwrap();
    for (seen, changes, error) in [
        (
            0,
            vec![support("2", "a")],
            ReviseError::Conflict { current: 1 },
        ),
        (
            1,
            vec![support("2", "a"), support("1", "a")],
            ReviseError::DuplicateOrigin,
        ),
        (1, vec![], ReviseError::Empty),
    ] {
        match j.commit(kernel(), seen, changes, FUEL) {
            Err(JournalError::Refused(e)) => assert_eq!(e, error),
            other => panic!("expected {error:?}, got {other:?}"),
        }
        assert_eq!(fs::read(&path.0).unwrap(), before);
    }
    let base = j.base().unwrap();
    let (answer, id) = (base.ask(&atom("b"), LIMITS), base.evidence_id(0).unwrap());
    assert!(matches!(answer.verdict(), Verdict::Supported { .. }));

    let mut again = open(&path.0, None).unwrap();
    assert!(!again.base().unwrap().is_current(&answer));
    assert!(matches!(
        again.commit(kernel(), 1, vec![Change::Withdraw(id)], FUEL),
        Err(JournalError::Refused(ReviseError::UnknownEvidence(_)))
    ));
    commit(&mut again, vec![support("2", "a")]);

    // `j` did not see that commit.
    let before = fs::read(&path.0).unwrap();
    let late = j.commit(kernel(), 1, vec![support("3", "a")], FUEL);
    assert!(matches!(late, Err(JournalError::ChangedByOthers)));
    assert!(j.base().is_none());
    assert_eq!(fs::read(&path.0).unwrap(), before);
    assert_eq!(open(&path.0, Some(again.tip())).unwrap().tip().revision, 2);
}

const CHILD: &str = "LOGISTREAM_JOURNAL_CHILD";

/// Not a test of its own: the writer that R26 starts and kills.
#[test]
fn child_writer() {
    let Some(path) = std::env::var_os(CHILD) else {
        return;
    };
    let mut j = open(Path::new(&path), None).unwrap();
    loop {
        let origin = format!("{}", j.tip().revision);
        commit(
            &mut j,
            vec![
                support(&origin, "a"),
                Change::Dispute(evidence(&format!("{origin}-no"), "b", None)),
            ],
        );
        println!("\nack {} {}", j.tip().revision, j.tip().digest);
        std::io::stdout().flush().unwrap();
    }
}

#[test]
fn r26_a_killed_writer_loses_no_acknowledged_commit() {
    let path = Scratch::new();
    Journal::create(kernel(), &path.0, theory(&[], &[])).unwrap();
    let mut known: Option<Tip> = None;
    for round in 0..15 {
        let mut child = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "child_writer", "--nocapture"])
            .env(CHILD, &path.0)
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .unwrap();
        let mut acks = 0;
        for line in BufReader::new(child.stdout.take().unwrap()).lines() {
            let line = line.unwrap();
            let Some((revision, digest)) =
                line.strip_prefix("ack ").and_then(|l| l.split_once(' '))
            else {
                continue;
            };
            known = Some(Tip {
                revision: revision.parse().unwrap(),
                digest: digest.into(),
            });
            acks += 1;
            // Later lines of a killed child still count: it had returned.
            if acks == 3 + round {
                child.kill().unwrap();
            }
        }
        child.wait().unwrap();
        assert!(acks >= 3 + round);
        let known = known.as_ref().unwrap();
        let journal = open(&path.0, Some(known)).unwrap();
        // At most the one commit that was not acknowledged comes on top.
        let extra = journal.tip().revision - known.revision;
        assert!(extra <= 1, "{extra}");
        let base = journal.base().unwrap();
        assert!(base.evidence_id(2 * base.revision() - 1).is_some());
        assert!(base.evidence_id(2 * base.revision()).is_none());
    }
}
