//! Counterexamples R45 to R56 of docs/evidence-revision-contract.md: bounds of
//! probabilities under revision, with two independent checks.
use logistream_semantic_kernel::{
    epistemic::{
        revision::{
            chance::{Estimate, Finding, Range, ONE},
            journal::Journal,
            Cause, Change, Evidence, EvidenceBase, EvidenceId, Hold, Report, Standing, Verdict,
            Verifier,
        },
        Theory, TrustedKernel,
    },
    Atom, Limits, Predicate, Rule,
};
use std::collections::BTreeSet;
use std::sync::{Arc, OnceLock};

const FUEL: usize = 100_000;
const LIMITS: Limits = Limits {
    fuel: 10_000,
    nodes: 1_000,
};
const TENTH: u64 = ONE / 10;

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

fn told(origin: &str, x: &str) -> Evidence {
    Evidence {
        origin: origin.into(),
        atom: atom(x),
        expires_at: None,
    }
}

/// Bounds in tenths.
fn assess(origin: &str, x: &str, lower: u64, upper: u64) -> Change {
    let range = Range::new(lower * TENTH, upper * TENTH).unwrap();
    Change::Assess(told(origin, x), range)
}

fn revise(b: &mut EvidenceBase<'_>, changes: Vec<Change>) -> Report {
    let report = b.revise(kernel(), b.revision(), changes, FUEL).unwrap();
    assert!(report.settled);
    report
}

fn estimate(b: &EvidenceBase<'_>, x: &str) -> Estimate {
    let found = b.estimate(&atom(x), LIMITS);
    assert!(b.is_current_estimate(&found));
    found
}

fn range(b: &EvidenceBase<'_>, x: &str) -> (u64, u64) {
    match estimate(b, x).finding() {
        Finding::Within { range, .. } => range.bounds(),
        other => panic!("no range for {x}: {other:?}"),
    }
}

fn tenths(b: &EvidenceBase<'_>, x: &str) -> (u64, u64) {
    let (lower, upper) = range(b, x);
    assert_eq!((lower % TENTH, upper % TENTH), (0, 0));
    (lower / TENTH, upper / TENTH)
}

fn hold(b: &EvidenceBase<'_>, x: &str) -> Option<Hold> {
    match estimate(b, x).finding() {
        Finding::Within { .. } => None,
        Finding::Unknown(hold) => Some(*hold),
    }
}

#[test]
fn r45_nothing_is_assumed_independent_or_counted_twice() {
    let rules: [(&str, &[&str]); 4] = [
        ("q", &["a", "b"]),
        ("r", &["a", "a"]),
        ("s", &["a"]),
        ("s", &["b"]),
    ];
    let mut b = base(&[], &rules);
    let ids = revise(
        &mut b,
        vec![assess("1", "a", 9, 9), assess("2", "b", 9, 10)],
    )
    .recorded;
    // Not 0.81, and nothing from above for a head.
    assert_eq!(tenths(&b, "q"), (8, 10));
    assert_eq!(tenths(&b, "r"), (9, 10));
    // Two reasons for the same head do not add up either.
    assert_eq!(tenths(&b, "s"), (9, 10));
    // A second report about the same atom is a second constraint.
    revise(&mut b, vec![assess("3", "a", 5, 9)]);
    assert_eq!((tenths(&b, "a"), tenths(&b, "q")), ((9, 9), (8, 10)));
    let found = estimate(&b, "q");
    let Finding::Within { evidence, .. } = found.finding() else {
        panic!("{found:?}")
    };
    let all: BTreeSet<EvidenceId> = (0..3).map(|i| b.evidence_id(i).unwrap()).collect();
    assert!(evidence == &all && evidence.is_superset(&BTreeSet::from_iter(ids)));
}

#[test]
fn r46_an_ended_assessment_takes_its_bounds_along() {
    let mut b = base(&[], &[("q", &["a"]), ("q", &["b"]), ("r", &["q"])]);
    let mut late = told("3", "b");
    late.expires_at = Some(5);
    let changes = vec![
        assess("1", "a", 8, 10),
        assess("2", "a", 6, 10),
        Change::Assess(late, Range::new(7 * TENTH, ONE).unwrap()),
    ];
    let ids = revise(&mut b, changes).recorded;
    assert_eq!(tenths(&b, "r"), (8, 10));
    let r = revise(&mut b, vec![Change::Withdraw(ids[1].clone())]);
    assert!(r.bounds.is_empty() && r.fuel_used == 0, "{r:?}");
    let r = revise(&mut b, vec![Change::Withdraw(ids[0].clone())]);
    let cause = Cause::Withdrawn(ids[0].clone());
    let gone = ["a", "q", "r"].map(|x| (atom(x), cause.clone()));
    assert_eq!(r.bounds, gone.into());
    // The other reason takes over.
    assert_eq!((tenths(&b, "a"), tenths(&b, "r")), ((0, 10), (7, 10)));
    let r = revise(&mut b, vec![Change::Clock(5)]);
    let cause = Cause::Expired(ids[2].clone());
    let gone = ["b", "q", "r"].map(|x| (atom(x), cause.clone()));
    assert_eq!(r.bounds, gone.into());
    assert_eq!(tenths(&b, "r"), (0, 10));

    let old = revise(&mut b, vec![assess("4", "a", 8, 9)]).recorded;
    let r = revise(&mut b, vec![Change::Calibrate, assess("5", "a", 3, 4)]);
    assert_eq!(r.bounds[&atom("r")], Cause::Recalibrated);
    assert_eq!((tenths(&b, "a"), tenths(&b, "r")), ((3, 4), (3, 10)));
    // The old record stays, without effect, and can still be withdrawn.
    assert!(b.evidence(&old[0]).is_some() && !b.is_active(&old[0]));
    let r = revise(&mut b, vec![Change::Withdraw(old[0].clone())]);
    assert!(r.bounds.is_empty() && r.fuel_used == 0);
}

#[test]
fn r47_theory_changes_and_axioms() {
    let mut b = base(&["k"], &[("q", &["a", "k"])]);
    revise(&mut b, vec![assess("1", "a", 7, 9)]);
    // An axiom costs nothing in the sum.
    assert_eq!((tenths(&b, "k"), tenths(&b, "q")), ((10, 10), (7, 10)));
    let r = revise(
        &mut b,
        vec![Change::Theory(theory(&[], &[("q", &["a", "k"])]))],
    );
    assert_eq!(r.bounds[&atom("q")], Cause::AxiomRemoved(atom("k")));
    assert_eq!((tenths(&b, "k"), tenths(&b, "q")), ((0, 10), (0, 10)));
    revise(
        &mut b,
        vec![Change::Theory(theory(&["k"], &[("q", &["a", "k"])]))],
    );
    assert_eq!(tenths(&b, "q"), (7, 10));
    let r = revise(&mut b, vec![Change::Theory(theory(&["k"], &[]))]);
    let cause = Cause::RuleRemoved(rule("q", &["a", "k"]));
    assert_eq!(r.bounds, [(atom("q"), cause)].into());
    assert_eq!(tenths(&b, "q"), (0, 10));
}

#[test]
fn r48_a_cycle_does_not_keep_its_own_bound() {
    let mut b = base(&[], &[("a", &["c"]), ("b", &["a"]), ("c", &["b"])]);
    let ids = revise(
        &mut b,
        vec![assess("1", "a", 9, 10), assess("2", "b", 4, 10)],
    )
    .recorded;
    assert_eq!(["a", "b", "c"].map(|x| tenths(&b, x).0), [9, 9, 9]);
    revise(&mut b, vec![Change::Withdraw(ids[0].clone())]);
    assert_eq!(["a", "b", "c"].map(|x| tenths(&b, x).0), [4, 4, 4]);
    revise(&mut b, vec![Change::Withdraw(ids[1].clone())]);
    assert_eq!(["a", "b", "c"].map(|x| tenths(&b, x).0), [0, 0, 0]);
}

#[test]
fn r49_contradictions_give_no_range() {
    // `q` follows equally well from `a` and from `b`.
    let rules: [(&str, &[&str]); 3] = [("q", &["a"]), ("q", &["b"]), ("r", &["q"])];
    let mut b = base(&["k"], &rules);
    revise(&mut b, vec![assess("1", "a", 6, 9), assess("2", "b", 6, 9)]);
    let wrong = revise(&mut b, vec![assess("3", "a", 1, 2)]).recorded;
    for x in ["a", "q", "r"] {
        assert_eq!(hold(&b, x), Some(Hold::Inconsistent), "{x}");
    }
    // `b` has nothing to do with it.
    assert_eq!(tenths(&b, "b"), (6, 9));
    revise(&mut b, vec![Change::Withdraw(wrong[0].clone())]);
    assert_eq!(tenths(&b, "r"), (6, 10));
    // A head less probable than its premise, and an axiom that may be false.
    revise(&mut b, vec![assess("4", "q", 0, 5), assess("5", "k", 9, 9)]);
    assert_eq!(hold(&b, "q"), Some(Hold::Inconsistent));
    assert_eq!(hold(&b, "k"), Some(Hold::Inconsistent));
    assert_eq!(tenths(&b, "a"), (6, 9));
    revise(&mut b, vec![Change::Calibrate]);
    assert_eq!((tenths(&b, "k"), tenths(&b, "q")), ((10, 10), (0, 10)));
}

#[test]
fn r50_a_probability_is_no_conclusion_and_support_no_probability() {
    let mut b = base(&[], &[("q", &["a"]), ("r", &["s"])]);
    let changes = vec![
        assess("1", "a", 10, 10),
        Change::Support(told("2", "s")),
        Change::Dispute(told("3", "a")),
    ];
    let ids = revise(&mut b, changes).recorded;
    assert_eq!(tenths(&b, "q"), (10, 10));
    for x in ["a", "q"] {
        let answer = b.ask(&atom(x), LIMITS);
        assert!(matches!(answer.verdict(), Verdict::NotDerived), "{x}");
    }
    assert_eq!(tenths(&b, "r"), (0, 10));
    assert_eq!(estimate(&b, "q").disputes(), &[ids[2].clone()].into());
    let retired = Change::Verifier(Verifier::Horn, Standing::Retired);
    revise(&mut b, vec![retired]);
    assert_eq!(hold(&b, "q"), Some(Hold::VerifierRetired));
}

#[test]
fn r51_r52_no_old_or_unfinished_estimate_is_used() {
    let mut b = base(&[], &[("q", &["a"]), ("r", &["q"])]);
    let id = revise(&mut b, vec![assess("1", "a", 8, 10)])
        .recorded
        .remove(0);
    let kept = estimate(&b, "r");
    let twin = b.at(kernel(), b.revision()).unwrap();
    assert!(!twin.is_current_estimate(&kept));
    let changes = vec![Change::Withdraw(id), assess("2", "a", 5, 10)];
    let report = b.revise(kernel(), 1, changes, 0).unwrap();
    assert!(!report.settled && !b.is_current_estimate(&kept));
    assert_eq!(hold(&b, "r"), Some(Hold::Pending));
    // The search for conclusions is complete, so those are given.
    assert!(matches!(
        b.ask(&atom("r"), LIMITS).verdict(),
        Verdict::NotDerived
    ));
    let before = estimate(&b, "r");
    assert!(b.settle(&mut FUEL.clone()));
    assert!(!b.is_current_estimate(&before));
    assert_eq!(tenths(&b, "r"), (5, 10));
}

#[test]
fn r53_limits_and_ranges_are_checked() {
    for (lower, upper) in [(2, 1), (0, ONE + 1), (u64::MAX, u64::MAX)] {
        assert!(Range::new(lower, upper).is_none());
    }
    let mut b = base(&[], &[("q", &["a"]), ("r", &["q"])]);
    revise(&mut b, vec![assess("1", "a", 8, 10)]);
    let run = |b: &EvidenceBase<'_>, fuel, nodes| {
        let found = b.estimate(&atom("r"), Limits { fuel, nodes });
        matches!(found.finding(), Finding::Within { .. })
    };
    assert!(run(&b, 6, 3) && !run(&b, 5, 3) && !run(&b, 6, 2));
    // With a conflict somewhere, the search for one behind the query is
    // limited as well.
    revise(&mut b, vec![assess("2", "z", 1, 2), assess("3", "z", 3, 4)]);
    assert!(run(&b, 10, 6) && !run(&b, 9, 6) && !run(&b, 10, 5));
}

/// R54: the journal keeps assessments and calibrations.
/// The finding under these limits, or `None` if they do not suffice. Then
/// nothing else may be listed either.
fn within(b: &EvidenceBase<'_>, x: &str, fuel: usize, nodes: usize) -> Option<Finding> {
    let found = b.estimate(&atom(x), Limits { fuel, nodes });
    if matches!(found.finding(), Finding::Unknown(Hold::Exhausted)) {
        assert!(found.disputes().is_empty());
        return None;
    }
    Some(found.finding().clone())
}

#[test]
fn r55_one_budget_covers_the_whole_estimate() {
    let rules: [(&str, &[&str]); 2] = [("q", &["m"]), ("m", &["a"])];
    let mut b = base(&[], &rules);
    revise(&mut b, vec![assess("1", "a", 5, 10)]);
    // The derivation: three atoms, two premises, one assessment.
    assert!(within(&b, "q", 6, 3).is_some());
    assert!(within(&b, "q", 5, 3).is_none());
    assert!(within(&b, "q", 6, 2).is_none());
    // A conflict elsewhere adds a walk over three atoms and two rules of one
    // premise. Either walk alone fits in the limits above.
    let conflict = vec![assess("2", "z", 0, 1), assess("3", "z", 2, 3)];
    revise(&mut b, conflict);
    assert!(within(&b, "q", 10, 6).is_some());
    assert!(within(&b, "q", 9, 6).is_none());
    assert!(within(&b, "q", 10, 5).is_none());
    assert!(within(&b, "q", 6, 3).is_none());
}

#[test]
fn r56_every_assessment_and_dispute_read_is_charged() {
    let mut b = base(&[], &[("q", &["a"])]);
    let many = (0..50).map(|i| assess(&format!("a{i}"), "a", 5, 10));
    revise(&mut b, many.collect());
    assert!(within(&b, "a", 1, 1).is_none());
    assert!(within(&b, "a", 50, 1).is_none());
    let Some(Finding::Within { evidence, .. }) = within(&b, "a", 51, 1) else {
        panic!("51 units are enough")
    };
    assert_eq!(evidence.len(), 50);
    // The same behind a rule, and for disputes.
    assert!(within(&b, "q", 52, 2).is_none());
    assert!(within(&b, "q", 53, 2).is_some());
    let against = (0..20).map(|i| Change::Dispute(told(&format!("d{i}"), "a")));
    revise(&mut b, against.collect());
    assert!(within(&b, "q", 72, 2).is_none());
    assert!(within(&b, "q", 73, 2).is_some());
    // Disputes of an atom without a bound, too.
    let against = (0..20).map(|i| Change::Dispute(told(&format!("e{i}"), "x")));
    revise(&mut b, against.collect());
    assert!(within(&b, "x", 20, 1).is_none());
    assert!(within(&b, "x", 21, 1).is_some());
}

#[test]
fn r54_assessments_are_stored() {
    let name = format!("logistream-chance-{}", std::process::id());
    let path = std::env::temp_dir().join(name);
    let _ = std::fs::remove_file(&path);
    let rules: [(&str, &[&str]); 1] = [("q", &["a"])];
    let mut j = Journal::create(kernel(), &path, theory(&[], &rules)).unwrap();
    let changes = vec![assess("1", "a", 9, 10)];
    j.commit(kernel(), 0, changes, FUEL).unwrap();
    let mut last = told("2 b", "a");
    last.expires_at = Some(9);
    let last = Change::Assess(last, Range::new(1, 2).unwrap());
    let changes = vec![Change::Calibrate, last];
    j.commit(kernel(), 1, changes, FUEL).unwrap();
    drop(j);
    let bytes = std::fs::read_to_string(&path).unwrap();
    assert!(bytes.contains("\nassess 900000000 1000000000 - parent a x 1\n"));
    assert!(bytes.ends_with("\ncalibrate\nassess 1 2 9 parent a x 2%20b\n"));
    let mut j = Journal::open(kernel(), &path, None).unwrap();
    assert!(j.settle(&mut FUEL.clone()));
    let b = j.base().unwrap();
    assert_eq!((range(b, "a"), range(b, "q")), ((1, 2), (1, ONE)));
    std::fs::remove_file(&path).unwrap();
}

const NAMES: [&str; 6] = ["a", "b", "c", "d", "e", "f"];
type Clause = (usize, Vec<usize>);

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

fn build(axioms: &[usize], clauses: &[Clause]) -> Arc<Theory> {
    let axioms = axioms.iter().map(|&i| atom(NAMES[i])).collect();
    let rules = clauses.iter().map(|(h, b)| {
        let body = b.iter().map(|&i| atom(NAMES[i])).collect();
        Rule::new(atom(NAMES[*h]), body).unwrap()
    });
    Arc::new(kernel().theory(axioms, rules.collect()).unwrap())
}

/// Every rule again and again until nothing changes, from plain lists.
/// Returns the lower bounds and what is told from above.
fn recompute(axioms: &[usize], clauses: &[Clause], told: &[(usize, u64, u64)]) -> [[i128; 6]; 2] {
    let one = i128::from(ONE);
    let (mut lower, mut upper) = ([0; 6], [one; 6]);
    axioms.iter().for_each(|&a| lower[a] = one);
    for &(a, l, u) in told {
        lower[a] = lower[a].max(l.into());
        upper[a] = upper[a].min(u.into());
    }
    loop {
        let before = lower;
        for (head, body) in clauses {
            let body: BTreeSet<_> = body.iter().collect();
            let missing: i128 = body.iter().map(|&&p| one - lower[p]).sum();
            lower[*head] = lower[*head].max(one - missing);
        }
        if lower == before {
            return [lower, upper];
        }
    }
}

/// Atoms from which some chain of rules leads to `query`, and `query`.
fn behind(clauses: &[Clause], query: usize) -> BTreeSet<usize> {
    let mut found = BTreeSet::from([query]);
    for _ in 0..NAMES.len() {
        for (head, body) in clauses {
            if found.contains(head) {
                found.extend(body);
            }
        }
    }
    found
}

/// Two checks over random histories. Against a full recomputation: the same
/// ranges and the same contradictions. Against a real distribution over the
/// 64 worlds, of which every honest report is true: its probabilities lie in
/// every range given.
#[test]
fn random_histories_are_exact_and_sound() {
    let mut rng = Lcg(74_003);
    let (mut ranges, mut contradictions, mut informative) = (0, 0, 0);
    for round in 0..150 {
        let clauses: Vec<Clause> = (0..3 + rng.below(6))
            .map(|_| {
                let body = (0..1 + rng.below(3)).map(|_| rng.below(6)).collect();
                (rng.below(6), body)
            })
            .collect();
        let axiom = rng.below(6);
        // Weights of the worlds in which the axiom and every rule hold.
        let has = |w: usize, i: usize| (w >> i) & 1 == 1;
        let lawful = |w: &usize| {
            has(*w, axiom)
                && clauses
                    .iter()
                    .all(|(h, b)| has(*w, *h) || !b.iter().all(|&p| has(*w, p)))
        };
        let worlds: Vec<(usize, u64)> = (0..64)
            .filter(lawful)
            .map(|w| (w, (rng.below(8) as u64).pow(3) + u64::from(w == 63)))
            .collect();
        let total: u64 = worlds.iter().map(|w| w.1).sum();
        let mass = |i: usize| -> u64 { worlds.iter().filter(|w| has(w.0, i)).map(|w| w.1).sum() };
        let honest = round % 3 != 0;

        let mut axioms = vec![];
        let mut rules: Vec<Clause> = vec![];
        let mut b = EvidenceBase::new(kernel(), build(&axioms, &rules));
        // Atom, bounds, and whether still active.
        let mut reports: Vec<(usize, u64, u64, bool)> = vec![];
        for turn in 0..25 {
            let mut changes = vec![];
            match rng.below(8) {
                0..=3 => {
                    let i = rng.below(6);
                    let slack = rng.below(3) as u64 * TENTH;
                    let (l, u) = if honest {
                        let (low, high) = (mass(i) * ONE / total, (mass(i) * ONE).div_ceil(total));
                        (low.saturating_sub(slack), (high + slack).min(ONE))
                    } else {
                        let l = rng.below(11) as u64 * TENTH;
                        (l, (l + slack).min(ONE))
                    };
                    reports.push((i, l, u, true));
                    let range = Range::new(l, u).unwrap();
                    changes.push(Change::Assess(told(&turn.to_string(), NAMES[i]), range));
                }
                4 | 5 if !reports.is_empty() => {
                    let i = rng.below(reports.len());
                    if std::mem::replace(&mut reports[i].3, false) {
                        changes.push(Change::Withdraw(b.evidence_id(i).unwrap()));
                    }
                }
                6 => {
                    axioms = if rng.below(2) == 0 {
                        vec![axiom]
                    } else {
                        vec![]
                    };
                    let kept = clauses.iter().filter(|_| rng.below(4) != 0);
                    rules = kept.cloned().collect();
                    changes.push(Change::Theory(build(&axioms, &rules)));
                }
                7 if rng.below(4) == 0 => {
                    reports.iter_mut().for_each(|r| r.3 = false);
                    changes.push(Change::Calibrate);
                }
                _ => {}
            }
            if changes.is_empty() {
                continue;
            }
            // Search in small portions; the end result has to be the same.
            b.revise(kernel(), b.revision(), changes, rng.below(12))
                .unwrap();
            while !b.settle(&mut 6) {
                assert_eq!(hold(&b, "a"), Some(Hold::Pending));
            }
            let active: Vec<_> = reports
                .iter()
                .filter(|r| r.3)
                .map(|r| (r.0, r.1, r.2))
                .collect();
            let [lower, upper] = recompute(&axioms, &rules, &active);
            for (i, name) in NAMES.iter().enumerate() {
                if behind(&rules, i).iter().any(|&x| lower[x] > upper[x]) {
                    assert!(!honest, "a contradiction among true reports");
                    assert_eq!(hold(&b, name), Some(Hold::Inconsistent));
                    contradictions += 1;
                    continue;
                }
                let (l, u) = range(&b, name);
                assert_eq!((i128::from(l), i128::from(u)), (lower[i], upper[i]));
                ranges += 1;
                if honest {
                    let (mass, one) = (u128::from(mass(i)), u128::from(ONE));
                    let total = u128::from(total);
                    assert!(u128::from(l) * total <= mass * one, "{name} too high");
                    assert!(mass * one <= u128::from(u) * total, "{name} too low");
                    informative += usize::from(l > 0 && !active.iter().any(|r| r.0 == i));
                }
            }
        }
        // Replaying the history gives the same findings.
        let mut again = b.at(kernel(), b.revision()).unwrap();
        assert!(again.settle(&mut FUEL.clone()));
        for name in NAMES {
            assert_eq!(hold(&again, name), hold(&b, name));
            if hold(&b, name).is_none() {
                assert_eq!(range(&again, name), range(&b, name));
            }
        }
    }
    assert!(ranges > 5_000 && contradictions > 500 && informative > 500);
}
