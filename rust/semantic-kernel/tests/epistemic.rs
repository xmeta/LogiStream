//! Contract IDs in docs/epistemic-contract.md. Compile failures live on the types.
use logistream_semantic_kernel::{
    epistemic::*, Atom, Limits, Predicate, Proof, Rule, Snapshot, Step,
};
use std::sync::{Arc, OnceLock};

fn kernel() -> &'static TrustedKernel {
    static K: OnceLock<TrustedKernel> = OnceLock::new();
    K.get_or_init(|| TrustedKernel::bootstrap().unwrap())
}
fn atom(x: &str) -> Atom {
    Atom::new(Predicate::Parent, x, "x").unwrap()
}
fn theory() -> Theory {
    kernel().theory([atom("a")].into(), vec![rule()]).unwrap()
}
fn rule() -> Rule {
    Rule::new(atom("q"), vec![atom("a")]).unwrap()
}
fn proof() -> Proof {
    Proof {
        snapshot: Snapshot::new(1, [atom("a"), atom("b")].into(), vec![rule()]),
        steps: vec![
            Step::Fact(atom("a")),
            Step::Rule {
                atom: atom("q"),
                rule: 0,
                premises: vec![0],
            },
        ],
    }
}
const EXACT: Limits = Limits { fuel: 3, nodes: 2 };
fn cert(t: &Theory, p: &Proof) -> ProvenCert {
    admit(
        kernel(),
        t,
        &p.snapshot,
        &atom("q"),
        p,
        Limits { fuel: 8, nodes: 4 },
    )
    .unwrap()
}
fn record(a: &str) -> Record {
    Record {
        proposition_id: a.into(),
        atom: atom(a),
        source: "test".into(),
        evidence: "e".into(),
        dependencies: [atom("a")].into(),
        scope: "local".into(),
        observed_at: 0,
        version: 1,
        expiry: "on change".into(),
        status: Status::Verified,
    }
}

#[test]
fn n1_n2_n3_finite_ordered_unit_interval() {
    for x in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
        assert!(Interval::new(x, 1.).is_none() && Interval::new(0., x).is_none());
    }
    for (x, y) in [(-0.1, 0.5), (0.5, 1.1), (0.7, 0.3)] {
        assert!(Interval::new(x, y).is_none());
    }
    let (l, u) = Interval::new(-0., -0.).unwrap().bounds();
    assert_eq!((l.to_bits(), u.to_bits()), (0, 0));
}

#[test]
fn n4_n18_n20_belief_is_not_verified() {
    let t = theory();
    let s = proof().snapshot;
    let b = Belief {
        atom: atom("q"),
        tick: 0,
        evidence: "e".into(),
        calibration: kernel().register_calibration().unwrap(),
        interval: Interval::new(1., 1.).unwrap(),
    };
    let c = Confidence::Probabilistic(b.clone());
    assert!(!c.is_certain(&t, &s));
    let mut r = record("q");
    r.dependencies.clear();
    assert!(Claim::new(&t, &s, r.clone(), c.clone()).is_none());
    r.status = Status::Observed;
    assert!(Claim::new(&t, &s, r.clone(), c.clone()).is_some());
    r.observed_at = 1;
    assert!(Claim::new(&t, &s, r, c).is_none());
    assert_eq!(
        b.intersection(&Belief {
            interval: Interval::new(0., 1.).unwrap(),
            ..b.clone()
        }),
        Some(b.interval)
    );
    for other in [
        Belief {
            atom: atom("a"),
            ..b.clone()
        },
        Belief {
            tick: 1,
            ..b.clone()
        },
        Belief {
            calibration: kernel().register_calibration().unwrap(),
            ..b.clone()
        },
        Belief {
            interval: Interval::new(0., 0.5).unwrap(),
            ..b.clone()
        },
    ] {
        assert!(b.intersection(&other).is_none());
    }
}

#[test]
fn n6_n7_n12_reject_in_order_without_prefix_admission() {
    let p = proof();
    let t = theory();
    let s = &p.snapshot;
    let check = |proof: &Proof, lim| admit(kernel(), &t, s, &atom("q"), proof, lim);
    assert!(check(&p, EXACT).is_ok());
    for l in [Limits { nodes: 1, ..EXACT }, Limits { fuel: 2, ..EXACT }] {
        assert_eq!(check(&p, l).unwrap_err(), Reject::Exhausted);
    }
    let mut bad = p.clone();
    bad.snapshot = Snapshot::new(1, Default::default(), vec![]);
    assert_eq!(
        check(&bad, Limits { nodes: 0, fuel: 0 }).unwrap_err(),
        Reject::WrongSnapshot
    );
    for step in [
        Step::Fact(atom("missing")),
        Step::Rule {
            atom: atom("q"),
            rule: 1,
            premises: vec![0],
        },
        Step::Rule {
            atom: atom("q"),
            rule: 0,
            premises: vec![1],
        },
    ] {
        let mut bad = p.clone();
        bad.steps[1] = step;
        assert_eq!(check(&bad, EXACT).unwrap_err(), Reject::Invalid);
    }
    assert_eq!(
        admit(kernel(), &t, s, &atom("a"), &p, EXACT).unwrap_err(),
        Reject::Invalid
    );
    let mut bad = p.clone();
    bad.steps[0] = Step::Fact(atom("missing"));
    assert_eq!(check(&bad, EXACT).unwrap_err(), Reject::Invalid);
    assert_eq!(
        check(&bad, Limits { fuel: 2, ..EXACT }).unwrap_err(),
        Reject::Exhausted
    );
}

#[test]
fn n8_n9_n15_n17_n23_n24_n25_identity_and_binding() {
    let t = theory();
    let other = theory();
    assert!(TrustedKernel::bootstrap().is_none());
    assert_ne!(t.id(), other.id());
    let p = proof();
    let s = &p.snapshot;
    let newer = Snapshot::new(2, [atom("a"), atom("b")].into(), vec![rule()]);
    assert!(kernel().axiom(&t, &atom("b")).is_none());
    let ax = Confidence::Axiomatic(kernel().axiom(&t, &atom("a")).unwrap());
    let proven = Confidence::Proven(Arc::new(cert(&t, &p)));
    for (a, c) in [("a", ax), ("q", proven)] {
        assert!(c.is_certain(&t, &proof().snapshot));
        assert!(!c.is_certain(&other, s));
        let claim = Claim::new(&t, s, record(a), c.clone()).unwrap();
        assert!(matches!(claim.current(&other, s), Confidence::Unknown));
        assert!(Claim::new(&other, s, record(a), c.clone()).is_none());
        let current = claim.current(&t, &newer);
        if a == "a" {
            assert!(matches!(current, Confidence::Axiomatic(_)));
        } else {
            assert!(matches!(current, Confidence::Unknown));
        }
        assert_eq!(claim.record().status, Status::Verified);
        assert!(claim.current(&t, s).is_certain(&t, s));
        for deps in [vec![], vec![atom("b")], vec![atom("a"), atom("b")]] {
            let mut r = record(a);
            r.dependencies = deps.into_iter().collect();
            assert!(Claim::new(&t, s, r, c.clone()).is_none());
        }
    }
}

#[test]
fn n10_n16_n22_conditions_survive_and_unused_steps_do_not_taint() {
    let mut p = proof();
    p.steps.insert(1, Step::Fact(atom("b")));
    assert!(cert(&theory(), &p).empirical().is_empty());
    let s = &p.snapshot;
    // The second theory approves a different body with exactly the same head.
    for (t, empirical) in [
        (
            kernel().theory(Default::default(), vec![rule()]).unwrap(),
            true,
        ),
        (
            kernel()
                .theory(
                    [atom("a")].into(),
                    vec![Rule::new(atom("q"), vec![atom("b")]).unwrap()],
                )
                .unwrap(),
            false,
        ),
    ] {
        let proof_cert = cert(&t, &p);
        assert_eq!(proof_cert.rules().collect::<Vec<_>>(), vec![&rule()]);
        assert_eq!(proof_cert.empirical().contains(&atom("a")), empirical);
        assert_eq!(proof_cert.unapproved().count(), usize::from(!empirical));
        let mut r = record("q");
        r.dependencies = proof_cert.axioms().clone();
        let c = Confidence::Proven(Arc::new(proof_cert));
        assert!(!c.is_certain(&t, s));
        assert!(Claim::new(&t, s, r.clone(), c.clone()).is_none());
        r.status = Status::Inferred;
        let claim = Claim::new(&t, s, r, c).unwrap();
        assert!(matches!(claim.original(), Confidence::Proven(_)));
        assert!(matches!(claim.current(&t, s), Confidence::Unknown));
    }
}

#[test]
fn n14_n20_n21_no_relabel_no_in_place_update() {
    let t = theory();
    let p = proof();
    let s = &p.snapshot;
    let c = Confidence::Proven(Arc::new(cert(&t, &p)));
    assert!(Claim::new(&t, s, record("a"), c.clone()).is_none());
    let mut r = record("q");
    assert!(Claim::new(&t, s, r.clone(), Confidence::Unknown).is_none());
    r.status = Status::Refuted;
    assert!(Claim::new(&t, s, r.clone(), c.clone()).is_none());
    let claim = Claim::new(&t, s, record("q"), c.clone()).unwrap();
    r.status = Status::Hypothesis;
    r.dependencies.clear();
    let new = claim.revise(&t, s, r.clone(), Confidence::Unknown).unwrap();
    assert_eq!(new.record().version, 2);
    assert_eq!(claim.record().version, 1);
    assert!(claim.current(&t, s).is_certain(&t, s));
    for changed in [
        Record {
            scope: "elsewhere".into(),
            ..r.clone()
        },
        Record {
            expiry: "never".into(),
            ..r.clone()
        },
    ] {
        assert!(claim.revise(&t, s, changed, Confidence::Unknown).is_none());
    }
    let max = Claim::new(
        &t,
        s,
        Record {
            version: u64::MAX,
            ..record("q")
        },
        c,
    )
    .unwrap();
    assert!(max.revise(&t, s, r, Confidence::Unknown).is_none());
}
