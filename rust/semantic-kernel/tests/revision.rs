//! Counterexamples R1 to R19, R57 and R58 (R20 is a unit test) of docs/evidence-revision-contract.md, and an
//! independent model-enumeration oracle over random histories.
use logistream_semantic_kernel::{
    epistemic::{
        revision::{
            Answer, Cause, Change, Evidence, EvidenceBase, EvidenceId, Hold, Report, ReviseError,
            Standing, Verdict, Verifier,
        },
        Theory, TrustedKernel,
    },
    Atom, Limits, Predicate, Rule,
};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{Arc, OnceLock, RwLock};

const FUEL: usize = 10_000;
const LIMITS: Limits = Limits {
    fuel: 10_000,
    nodes: 1_000,
};

fn kernel() -> &'static TrustedKernel {
    static K: OnceLock<TrustedKernel> = OnceLock::new();
    K.get_or_init(|| TrustedKernel::bootstrap().expect("first bootstrap in this process"))
}

fn atom(x: &str) -> Atom {
    Atom::new(Predicate::Parent, x, "x").unwrap()
}

fn rule(head: &str, body: &[&str]) -> Rule {
    Rule::new(atom(head), body.iter().map(|b| atom(b)).collect()).unwrap()
}

fn theory(axioms: &[&str], rules: &[(&str, &[&str])]) -> Arc<Theory> {
    let axioms = axioms.iter().map(|a| atom(a)).collect();
    let rules = rules.iter().map(|(h, b)| rule(h, b)).collect();
    Arc::new(kernel().theory(axioms, rules).unwrap())
}

fn base(axioms: &[&str], rules: &[(&str, &[&str])]) -> EvidenceBase<'static> {
    let mut b = EvidenceBase::new(kernel(), theory(axioms, rules));
    assert!(b.settle(&mut FUEL.clone()));
    b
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

fn withdraw(id: &EvidenceId) -> Change {
    Change::Withdraw(id.clone())
}

fn revise(b: &mut EvidenceBase<'_>, changes: Vec<Change>) -> Report {
    let report = b.revise(kernel(), b.revision(), changes, FUEL).unwrap();
    assert!(report.settled);
    report
}

fn ask(b: &EvidenceBase<'_>, x: &str) -> Answer {
    let answer = b.ask(&atom(x), LIMITS);
    assert!(b.is_current(&answer));
    answer
}

/// `C`ertain, `S`upported, `N`ot derived or `U`nknown.
fn kind(answer: &Answer) -> char {
    match answer.verdict() {
        Verdict::Certain(_) => 'C',
        Verdict::Supported { .. } => 'S',
        Verdict::NotDerived => 'N',
        Verdict::Unknown(_) => 'U',
    }
}

fn kinds(b: &EvidenceBase<'_>, atoms: &[&str]) -> String {
    atoms.iter().map(|x| kind(&ask(b, x))).collect()
}

fn premises(answer: &Answer) -> BTreeMap<Atom, BTreeSet<EvidenceId>> {
    match answer.verdict() {
        Verdict::Supported { evidence, .. } => evidence.clone(),
        other => panic!("expected a supported conclusion, got {other:?}"),
    }
}

#[test]
fn r1_r2_withdrawal_needs_every_support_gone() {
    let mut b = base(&[], &[("q", &["a"])]);
    let r = revise(&mut b, vec![support("1", "a"), support("2", "a")]);
    let [one, two] = r.recorded.clone().try_into().unwrap();
    assert_eq!(
        premises(&ask(&b, "q"))[&atom("a")],
        [one.clone(), two.clone()].into()
    );

    let r = revise(&mut b, vec![withdraw(&one)]);
    assert!(r.supported.is_empty() && r.fuel_used == 0, "{r:?}");
    assert_eq!(premises(&ask(&b, "q"))[&atom("a")], [two.clone()].into());

    let r = revise(&mut b, vec![withdraw(&two)]);
    let cause = Cause::Withdrawn(two.clone());
    assert_eq!(
        r.supported,
        [(atom("a"), cause.clone()), (atom("q"), cause)].into()
    );
    assert_eq!(kinds(&b, &["a", "q"]), "NN");
    // The raw record outlives its withdrawal.
    assert_eq!(b.evidence(&two), Some(&evidence("2", "a", None)));
    assert!(!b.is_active(&two));
}

#[test]
fn r3_another_proof_keeps_the_conclusion() {
    let mut b = base(&[], &[("q", &["a"]), ("q", &["b"]), ("r", &["q"])]);
    let ids = revise(&mut b, vec![support("1", "a"), support("2", "b")]).recorded;
    let used = premises(&ask(&b, "r"));
    assert_eq!(used.len(), 1);
    let (gone, kept) = if used.contains_key(&atom("a")) {
        (ids[0].clone(), ("b", ids[1].clone()))
    } else {
        (ids[1].clone(), ("a", ids[0].clone()))
    };
    let r = revise(&mut b, vec![withdraw(&gone)]);
    assert!(r.supported.contains_key(&atom("r")));
    let expected = BTreeMap::from([(atom(kept.0), [kept.1].into())]);
    assert_eq!(premises(&ask(&b, "r")), expected);
}

#[test]
fn r4_a_cycle_does_not_support_itself() {
    let rules: [(&str, &[&str]); 4] = [("p", &["a"]), ("q", &["p"]), ("r", &["q"]), ("p", &["r"])];
    let mut b = base(&[], &rules);
    let id = revise(&mut b, vec![support("1", "a")]).recorded[0].clone();
    assert_eq!(kinds(&b, &["p", "q", "r"]), "SSS");
    revise(&mut b, vec![withdraw(&id)]);
    assert_eq!(kinds(&b, &["p", "q", "r"]), "NNN");
}

#[test]
fn r5_r6_expiry_is_exact_and_final() {
    for end in [7, u64::MAX] {
        let mut b = base(&[], &[("q", &["a"])]);
        let changes = vec![Change::Support(evidence("1", "a", Some(end)))];
        let id = revise(&mut b, changes).recorded[0].clone();
        revise(&mut b, vec![Change::Clock(end - 1)]);
        assert_eq!(kinds(&b, &["a", "q"]), "SS");
        let r = revise(&mut b, vec![Change::Clock(end)]);
        assert_eq!(r.supported[&atom("q")], Cause::Expired(id));
        assert_eq!(kinds(&b, &["a", "q"]), "NN");
        for tick in [end, end - 1] {
            assert_eq!(
                b.revise(kernel(), b.revision(), vec![Change::Clock(tick)], FUEL),
                Err(ReviseError::ClockNotAdvanced)
            );
        }
        // A report that arrives after its expiry is recorded, not used.
        let late = vec![Change::Support(evidence("late", "a", Some(3)))];
        let late = revise(&mut b, late).recorded[0].clone();
        assert!(b.evidence(&late).is_some() && !b.is_active(&late));
        assert_eq!(kinds(&b, &["a", "q"]), "NN");
    }
}

#[test]
fn r7_axiom_and_rule_removal_are_told_apart() {
    let mut b = base(&["a", "b"], &[("q", &["a"]), ("r", &["b"])]);
    assert_eq!(kinds(&b, &["q", "r"]), "CC");
    let next = theory(&["b"], &[("q", &["a"])]);
    let r = revise(&mut b, vec![Change::Theory(next)]);
    let axiom = Cause::AxiomRemoved(atom("a"));
    let expected = BTreeMap::from([
        (atom("a"), axiom.clone()),
        (atom("q"), axiom),
        (atom("r"), Cause::RuleRemoved(rule("r", &["b"]))),
    ]);
    assert_eq!((&r.certain, &r.supported), (&expected, &expected));
    assert_eq!(kinds(&b, &["a", "b", "q", "r"]), "NCNN");
    // Evidence for the former axiom supports, but no longer proves.
    revise(&mut b, vec![support("1", "a")]);
    assert_eq!(kinds(&b, &["a", "q"]), "SS");
}

#[test]
fn r8_equal_theory_reissues_without_search() {
    let mut b = base(&["a"], &[("q", &["a"])]);
    let before = ask(&b, "q");
    let next = theory(&["a"], &[("q", &["a"])]);
    let r = revise(&mut b, vec![Change::Theory(next)]);
    assert!(r.certain.is_empty() && r.supported.is_empty() && r.fuel_used == 0);
    assert!(!b.is_current(&before));
    assert_eq!(kind(&ask(&b, "q")), 'C');
}

#[test]
fn r9_retired_verifier_holds_every_answer() {
    let mut b = base(&["a"], &[("q", &["a"])]);
    let before = ask(&b, "q");
    revise(
        &mut b,
        vec![Change::Verifier(Verifier::Horn, Standing::Retired)],
    );
    for x in ["a", "q", "none"] {
        let answer = ask(&b, x);
        assert!(matches!(
            answer.verdict(),
            Verdict::Unknown(Hold::VerifierRetired)
        ));
    }
    revise(
        &mut b,
        vec![Change::Verifier(Verifier::Horn, Standing::Accepted)],
    );
    assert!(!b.is_current(&before));
    assert_eq!(kinds(&b, &["a", "q", "none"]), "CCN");
}

#[test]
fn r10_to_r13_refused_commits_change_nothing() {
    let mut b = base(&[], &[("q", &["a"])]);
    let ids = revise(&mut b, vec![support("1", "a"), support("2", "b")]).recorded;
    revise(&mut b, vec![withdraw(&ids[1]), Change::Clock(5)]);
    let mut other = base(&[], &[]);
    let many = ["1", "2", "3"].map(|o| support(o, "a")).to_vec();
    let foreign = revise(&mut other, many).recorded[2].clone();
    let before = ask(&b, "q");

    let first = withdraw(&ids[0]);
    let same = ReviseError::DuplicateOrigin;
    let cases = [
        (1, vec![first.clone()], ReviseError::Conflict { current: 2 }),
        (3, vec![first.clone()], ReviseError::Conflict { current: 2 }),
        (2, vec![], ReviseError::Empty),
        (2, vec![support(" ", "a")], ReviseError::BlankOrigin),
        // Resent, resent after withdrawal, resent as a dispute, twice at once.
        (2, vec![support("1", "a")], same.clone()),
        (2, vec![support("2", "b")], same.clone()),
        (
            2,
            vec![Change::Dispute(evidence("1", "a", None))],
            same.clone(),
        ),
        (2, vec![support("3", "a"), support("3", "a")], same.clone()),
        (
            2,
            vec![withdraw(&ids[1])],
            ReviseError::AlreadyWithdrawn(ids[1].clone()),
        ),
        (
            2,
            vec![first.clone(), first.clone()],
            ReviseError::AlreadyWithdrawn(ids[0].clone()),
        ),
        (
            2,
            vec![withdraw(&foreign)],
            ReviseError::UnknownEvidence(foreign.clone()),
        ),
        (
            2,
            vec![Change::Clock(9), Change::Clock(9)],
            ReviseError::ClockNotAdvanced,
        ),
    ];
    for (seen, bad, error) in cases {
        // Alone, and behind valid changes of every kind.
        let mut mixed = vec![
            support("new", "c"),
            Change::Clock(6),
            Change::Theory(theory(&["z"], &[])),
            Change::Verifier(Verifier::Horn, Standing::Retired),
        ];
        mixed.extend(bad.iter().cloned());
        assert_eq!(b.revise(kernel(), seen, bad, FUEL), Err(error.clone()));
        if error != ReviseError::Empty {
            assert_eq!(b.revise(kernel(), seen, mixed, FUEL), Err(error.clone()));
        }
        assert!(b.is_current(&before));
        assert_eq!((b.clock(), b.commits().len()), (5, 2));
        assert_eq!(kinds(&b, &["a", "q", "b", "c", "z"]), "SSNNN");
    }
    // The refused origins were not used up.
    revise(&mut b, vec![support("new", "c"), support("3", "b")]);
    assert_eq!(kinds(&b, &["b", "c"]), "SS");
}

#[test]
fn r10_concurrent_writers_and_readers() {
    let shared = RwLock::new(base(&[], &[("q", &["a"])]));
    let wins: usize = std::thread::scope(|scope| {
        let writers: Vec<_> = (0..4)
            .map(|w| {
                let shared = &shared;
                scope.spawn(move || {
                    let mut wins = 0;
                    for i in 0..50 {
                        let seen = shared.read().unwrap().revision();
                        let change = vec![support(&format!("{w}-{i}"), "a")];
                        let done = shared.write().unwrap().revise(kernel(), seen, change, FUEL);
                        match done {
                            Ok(_) => wins += 1,
                            Err(e) => assert!(matches!(e, ReviseError::Conflict { .. })),
                        }
                        let guard = shared.read().unwrap();
                        let answer = ask(&guard, "q");
                        // Every record is about `a`, so the answer lists them all.
                        if guard.revision() > 0 {
                            assert_eq!(premises(&answer)[&atom("a")].len(), guard.revision());
                        }
                    }
                    wins
                })
            })
            .collect();
        writers.into_iter().map(|w| w.join().unwrap()).sum()
    });
    assert_eq!(shared.read().unwrap().revision(), wins);
    assert!(wins > 0);
}

#[test]
fn r14_exhausted_search_never_reuses_the_old_proof() {
    let rules: [(&str, &[&str]); 4] = [("q", &["a"]), ("q", &["b"]), ("r", &["q"]), ("s", &["c"])];
    let mut b = base(&[], &rules);
    let ids = revise(
        &mut b,
        vec![support("1", "a"), support("2", "b"), support("3", "c")],
    )
    .recorded;
    let gone = if premises(&ask(&b, "q")).contains_key(&atom("a")) {
        ids[0].clone()
    } else {
        ids[1].clone()
    };
    let r = b.revise(kernel(), 1, vec![withdraw(&gone)], 0).unwrap();
    assert!(!r.settled && r.fuel_used == 0);
    for x in ["q", "r", "none"] {
        let answer = ask(&b, x);
        assert!(
            matches!(answer.verdict(), Verdict::Unknown(Hold::Pending)),
            "{x}: {answer:?}"
        );
    }
    // Conclusions that lost nothing stay available.
    assert_eq!(kind(&ask(&b, "s")), 'S');
    while !b.settle(&mut 2) {}
    assert_eq!(kinds(&b, &["q", "r", "s", "none"]), "SSSN");
}

#[test]
fn query_limits_hold_without_a_partial_answer() {
    let b = base(&["a"], &[("q", &["a"])]);
    for (fuel, nodes) in [(2, 2), (3, 1), (0, 0)] {
        let answer = b.ask(&atom("q"), Limits { fuel, nodes });
        assert!(matches!(
            answer.verdict(),
            Verdict::Unknown(Hold::Exhausted)
        ));
    }
    let exact = Limits { fuel: 3, nodes: 2 };
    assert_eq!(kind(&b.ask(&atom("q"), exact)), 'C');
}

/// The kind of answer for `x` and how many disputes it lists.
fn within(b: &EvidenceBase<'_>, x: &str, fuel: usize, nodes: usize) -> (char, usize) {
    let answer = b.ask(&atom(x), Limits { fuel, nodes });
    let exhausted = matches!(answer.verdict(), Verdict::Unknown(Hold::Exhausted));
    let kind = if exhausted { 'E' } else { kind(&answer) };
    (kind, answer.disputes().len())
}

#[test]
fn r57_every_evidence_id_read_is_charged() {
    let mut b = base(&[], &[("q", &["a", "b"])]);
    let many = |x: &'static str, n: usize| (0..n).map(move |i| support(&format!("{x}{i}"), x));
    revise(&mut b, many("a", 50).chain(many("b", 7)).collect());
    assert_eq!(within(&b, "a", 1, 1), ('E', 0));
    assert_eq!(within(&b, "a", 50, 1), ('E', 0));
    assert_eq!(within(&b, "a", 51, 1), ('S', 0));
    // Three atoms, two premises and the records of both premises.
    assert_eq!(within(&b, "q", 61, 3), ('E', 0));
    assert_eq!(within(&b, "q", 62, 3), ('S', 0));
    let exact = Limits { fuel: 62, nodes: 3 };
    let found = premises(&b.ask(&atom("q"), exact));
    assert_eq!((found[&atom("a")].len(), found[&atom("b")].len()), (50, 7));
}

#[test]
fn r58_every_dispute_read_is_charged() {
    let mut b = base(&["x"], &[("y", &["x"])]);
    let against = |x: &str, n: usize| {
        let one = |i| Change::Dispute(evidence(&format!("{x}{i}"), x, None));
        (0..n).map(one).collect::<Vec<_>>()
    };
    revise(&mut b, against("x", 20));
    // Certain conclusions too: two atoms, one premise, twenty disputes.
    assert_eq!(within(&b, "y", 3, 2), ('E', 0));
    assert_eq!(within(&b, "y", 22, 2), ('E', 0));
    assert_eq!(within(&b, "y", 23, 2), ('C', 20));
    // An atom that is not derived has no proof to pay for.
    revise(&mut b, against("none", 20));
    assert_eq!(within(&b, "none", 19, 0), ('E', 0));
    assert_eq!(within(&b, "none", 20, 0), ('N', 20));
}

#[test]
fn r15_disputes_accompany_the_conclusion() {
    let mut b = base(&["x"], &[("q", &["a"]), ("y", &["x"])]);
    revise(&mut b, vec![support("1", "a"), support("2", "c")]);
    let changes = vec![
        Change::Dispute(evidence("3", "a", None)),
        Change::Dispute(evidence("4", "x", Some(9))),
        Change::Dispute(evidence("5", "none", None)),
    ];
    let r = revise(&mut b, changes);
    assert!(r.supported.is_empty() && r.certain.is_empty());
    let [a, x, none] = r.recorded.clone().try_into().unwrap();
    for (query, expected_kind, expected) in [
        ("a", 'S', BTreeSet::from([a.clone()])),
        ("q", 'S', [a.clone()].into()),
        ("c", 'S', [].into()),
        ("y", 'C', [x].into()),
        ("none", 'N', [none].into()),
    ] {
        let answer = ask(&b, query);
        assert_eq!(
            (kind(&answer), answer.disputes()),
            (expected_kind, &expected),
            "{query}"
        );
    }
    revise(&mut b, vec![withdraw(&a), Change::Clock(9)]);
    assert!(ask(&b, "q").disputes().is_empty() && ask(&b, "y").disputes().is_empty());
}

#[test]
fn r16_answers_belong_to_one_revision_of_one_base() {
    let build = || {
        let mut b = base(&[], &[("q", &["a"])]);
        revise(&mut b, vec![support("1", "a")]);
        b
    };
    let (mut b, twin) = (build(), build());
    let old = ask(&b, "q");
    assert!(!twin.is_current(&old));
    revise(&mut b, vec![support("2", "zzz")]);
    assert!(!b.is_current(&old));

    // The past is answered by a separate base.
    let mut past = b.at(kernel(), 1).unwrap();
    assert!(past.settle(&mut FUEL.clone()));
    assert_eq!(kinds(&past, &["q", "zzz"]), "SN");
    assert!(!b.is_current(&ask(&past, "q")) && !past.is_current(&old));
    assert!(b.at(kernel(), 3).is_none());
}

#[test]
fn r17_r18_unrelated_evidence_costs_no_search() {
    let mut b = base(&["x"], &[("q", &["a"]), ("y", &["x"])]);
    revise(&mut b, vec![support("1", "a")]);
    let r = revise(&mut b, vec![support("2", "lone")]);
    assert_eq!((r.fuel_used, r.supported.len()), (0, 0));
    let r = revise(&mut b, vec![withdraw(&r.recorded[0])]);
    assert_eq!((r.fuel_used, r.supported.len(), r.certain.len()), (0, 1, 0));
    assert_eq!(kinds(&b, &["q", "y"]), "SC");
}

#[test]
fn r19_evidence_ids_belong_to_one_base() {
    let build = |x| {
        let mut b = base(&[], &[("q", &["a"]), ("q", &["b"])]);
        let id = revise(&mut b, vec![support("1", x)]).recorded[0].clone();
        (b, id)
    };
    let (mut b, own) = build("a");
    let (_, other) = build("b");
    let (_, twin) = build("a");
    let mut past = b.at(kernel(), 1).unwrap();
    assert!(past.settle(&mut FUEL.clone()));
    let replayed = past.evidence_id(own.value()).unwrap();
    let from_answer = premises(&ask(&past, "q"))[&atom("a")].first().cloned();
    assert_eq!(from_answer.as_ref(), Some(&replayed));

    // Every one has position 0, and only `own` is from this base.
    let answer = ask(&b, "q");
    for foreign in [&other, &twin, &replayed] {
        assert_eq!(foreign.value(), own.value());
        assert_ne!(foreign, &own);
        assert!(b.evidence(foreign).is_none() && !b.is_active(foreign));
        let changes = vec![support("2", "c"), withdraw(foreign)];
        assert_eq!(
            b.revise(kernel(), 1, changes, FUEL),
            Err(ReviseError::UnknownEvidence(foreign.clone()))
        );
        assert!(b.is_current(&answer) && b.is_active(&own));
        assert_eq!((b.revision(), b.commits().len()), (1, 1));
        assert_eq!(kinds(&b, &["q", "a", "b", "c"]), "SSNN");
    }
    assert!(past.evidence(&own).is_none() && !past.is_active(&own));
    assert_eq!(
        past.revise(kernel(), 1, vec![withdraw(&own)], FUEL),
        Err(ReviseError::UnknownEvidence(own.clone()))
    );
    assert_eq!(kinds(&past, &["q"]), "S");

    // A withdrawal is replayed on the matching record of the new base.
    revise(&mut b, vec![withdraw(&own)]);
    let past = b.at(kernel(), 2).unwrap();
    let replayed = past.evidence_id(own.value()).unwrap();
    assert!(past.evidence(&replayed).is_some() && !past.is_active(&replayed));
    assert!(past.evidence_id(1).is_none());
}

#[test]
fn one_commit_replaces_support_without_a_gap() {
    let mut b = base(&[], &[("q", &["a"])]);
    let id = revise(&mut b, vec![support("1", "a")]).recorded[0].clone();
    let r = revise(&mut b, vec![withdraw(&id), support("2", "a")]);
    assert!(r.supported.is_empty());
    assert_eq!(
        premises(&ask(&b, "q"))[&atom("a")],
        r.recorded.into_iter().collect()
    );
    // Recorded and expired in the same commit.
    let changes = vec![
        Change::Support(evidence("3", "b", Some(4))),
        Change::Clock(4),
    ];
    let r = revise(&mut b, changes);
    assert!(!b.is_active(&r.recorded[0]));
    assert_eq!(kinds(&b, &["b"]), "N");
}

// ---- Independent oracle ----

const ATOMS: [&str; 8] = ["a", "b", "c", "d", "e", "f", "g", "h"];

fn has(mask: u32, i: usize) -> bool {
    (mask >> i) & 1 == 1
}

/// Atoms true in every truth assignment that satisfies the facts and rules.
fn entailed(facts: u32, rules: &[(usize, u32)]) -> u32 {
    (0..1u32 << ATOMS.len())
        .filter(|m| m & facts == facts)
        .filter(|m| rules.iter().all(|(h, b)| m & b != *b || has(*m, *h)))
        .fold(u32::MAX, |all, m| all & m)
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

/// The test's own record of what was told to the base.
struct Told {
    against: bool,
    atom: usize,
    expires_at: Option<u64>,
    withdrawn: bool,
}

#[derive(Clone)]
struct State {
    axioms: u32,
    rules: Vec<(usize, u32)>,
    clock: u64,
    accepted: bool,
}

fn names(mask: u32) -> Vec<&'static str> {
    (0..ATOMS.len())
        .filter(|i| has(mask, *i))
        .map(|i| ATOMS[i])
        .collect()
}

fn random_theory(rng: &mut Lcg, state: &mut State) -> Arc<Theory> {
    // Edit the old theory, so that part of it survives.
    if rng.below(2) == 0 {
        state.axioms ^= 1 << rng.below(ATOMS.len());
    }
    for _ in 0..rng.below(3) {
        if !state.rules.is_empty() && rng.below(2) == 0 {
            let i = rng.below(state.rules.len());
            state.rules.swap_remove(i);
        } else {
            let body = (0..1 + rng.below(2)).fold(0, |b, _| b | (1 << rng.below(ATOMS.len())));
            state.rules.push((rng.below(ATOMS.len()), body));
        }
    }
    let bodies: Vec<_> = state.rules.iter().map(|(h, b)| (*h, names(*b))).collect();
    let rules: Vec<_> = bodies.iter().map(|(h, b)| (ATOMS[*h], &b[..])).collect();
    theory(&names(state.axioms), &rules)
}

/// Compare every query with the oracle; `complete` if nothing is pending.
fn compare(b: &EvidenceBase<'_>, state: &State, told: &[Told], complete: bool) -> [usize; 4] {
    let active = |against: bool, atom: usize| -> BTreeSet<usize> {
        let live = |t: &Told| !t.withdrawn && t.expires_at.is_none_or(|e| state.clock < e);
        (0..told.len())
            .filter(|&i| told[i].against == against && told[i].atom == atom && live(&told[i]))
            .collect()
    };
    let ids = |set: &BTreeSet<EvidenceId>| set.iter().map(|i| i.value()).collect::<BTreeSet<_>>();
    let facts = (0..ATOMS.len())
        .filter(|&i| !active(false, i).is_empty())
        .fold(state.axioms, |f, i| f | (1 << i));
    let certain = entailed(state.axioms, &state.rules);
    let supported = entailed(facts, &state.rules);
    let mut seen = [0; 4];
    for (i, x) in ATOMS.iter().enumerate() {
        let answer = ask(b, x);
        let got = kind(&answer);
        let want = if !state.accepted {
            'U'
        } else if has(certain, i) {
            'C'
        } else if has(supported, i) {
            'S'
        } else {
            'N'
        };
        let sound = match got {
            'U' => !complete || !state.accepted,
            'S' => want == 'S' || !complete && want == 'C',
            _ => got == want,
        };
        assert!(sound, "{x}: got {got}, oracle {want}");
        seen["CSNU".find(got).unwrap()] += 1;

        let own = active(true, i);
        let disputes = ids(answer.disputes());
        assert!(own.is_subset(&disputes));
        assert!(disputes
            .iter()
            .all(|&d| active(true, told[d].atom).contains(&d)));
        if let Verdict::Supported { evidence, .. } = answer.verdict() {
            // The premises alone entail the query, and list all their records.
            let mut leaves = state.axioms;
            for (a, set) in evidence {
                let j = ATOMS.iter().position(|n| atom(n) == *a).unwrap();
                assert_eq!(ids(set), active(false, j));
                assert!(!has(state.axioms, j) && !set.is_empty());
                assert!(active(true, j).is_subset(&disputes));
                leaves |= 1 << j;
            }
            assert!(has(entailed(leaves, &state.rules), i));
        }
    }
    seen
}

#[test]
fn random_histories_agree_with_model_enumeration() {
    let mut seen = [0; 4];
    let mut pending = 0;
    for seed in 0..60 {
        let mut rng = Lcg(seed);
        let mut state = State {
            axioms: 1 << rng.below(ATOMS.len()),
            rules: Vec::new(),
            clock: 0,
            accepted: true,
        };
        for _ in 0..4 {
            random_theory(&mut rng, &mut state);
        }
        let mut b = EvidenceBase::new(kernel(), random_theory(&mut rng, &mut state));
        let mut told: Vec<Told> = Vec::new();
        // Conclusions after each commit whose search was finished.
        let mut history: Vec<(usize, String)> = Vec::new();
        let mut answers: Vec<Answer> = Vec::new();
        for step in 0..60 {
            let mut changes = Vec::new();
            let old = told.len();
            for n in 0..1 + rng.below(3) {
                match rng.below(20) {
                    0..=8 => {
                        let against = rng.below(4) == 0;
                        let x = rng.below(ATOMS.len());
                        let expires_at =
                            (rng.below(3) == 0).then(|| state.clock + rng.below(8) as u64);
                        let e = evidence(&format!("{step}-{n}"), ATOMS[x], expires_at);
                        changes.push(if against {
                            Change::Dispute(e)
                        } else {
                            Change::Support(e)
                        });
                        told.push(Told {
                            against,
                            atom: x,
                            expires_at,
                            withdrawn: false,
                        });
                    }
                    9..=14 if old > 0 => {
                        let i = rng.below(old);
                        if !told[i].withdrawn {
                            told[i].withdrawn = true;
                            changes.push(Change::Withdraw(b.evidence_id(i).unwrap()));
                        }
                    }
                    15 | 16 => {
                        state.clock += 1 + rng.below(3) as u64;
                        changes.push(Change::Clock(state.clock));
                    }
                    17 | 18 => {
                        changes.push(Change::Theory(random_theory(&mut rng, &mut state)));
                    }
                    19 => {
                        state.accepted = !state.accepted;
                        changes.push(Change::Verifier(
                            Verifier::Horn,
                            if state.accepted {
                                Standing::Accepted
                            } else {
                                Standing::Retired
                            },
                        ));
                    }
                    _ => {}
                }
            }
            if changes.is_empty() {
                continue;
            }
            let fuel = [0, 3, 10, FUEL][rng.below(4)];
            let report = b.revise(kernel(), b.revision(), changes, fuel).unwrap();
            assert!(report.fuel_used <= fuel);
            assert_eq!(report.settled, b.is_settled());
            assert!(answers.iter().all(|a| !b.is_current(a)));
            if !report.settled {
                pending += 1;
                compare(&b, &state, &told, false);
                // Sometimes the next commit arrives before the search ends.
                if rng.below(3) == 0 {
                    continue;
                }
                while !b.settle(&mut 3) {}
            }
            for (total, n) in seen.iter_mut().zip(compare(&b, &state, &told, true)) {
                *total += n;
            }
            answers.extend(ATOMS.iter().map(|x| ask(&b, x)));
            history.push((b.revision(), kinds(&b, &ATOMS)));
        }
        // Replaying the commits gives the same conclusions as maintaining them.
        for (revision, expected) in history.iter().step_by(7) {
            let mut past = b.at(kernel(), *revision).unwrap();
            assert!(past.settle(&mut FUEL.clone()));
            assert_eq!(&kinds(&past, &ATOMS), expected);
        }
    }
    // The histories must reach every verdict and the unfinished state.
    assert!(
        seen.iter().all(|&n| n > 100) && pending > 100,
        "{seen:?} {pending}"
    );
    println!("certain/supported/not derived/unknown {seen:?}, unfinished {pending}");
}
