//! #119 finite test only. The fixture, not Horn, declares the cases opposed.
use logistream_semantic_kernel::epistemic::{
    admit, revalidation::ProofGate, Claim, Confidence, Record, Reject, Status, TrustedKernel,
};
use logistream_semantic_kernel::typed::{
    ground, Admission, Domain, GroundLimits, Pattern, Schema, Sort, Template, Term, TypedKnowledge,
    TypedProof,
};
use logistream_semantic_kernel::{derive, Atom, Edit, Limits, Outcome, Predicate, Rule};
use std::collections::BTreeSet;
use std::sync::Arc;

const G: GroundLimits = GroundLimits {
    fuel: 256,
    rules: 2,
};
const L: Limits = Limits { fuel: 64, nodes: 8 };

fn atom(value: &str) -> Atom {
    Atom::new(Predicate::Likes, "e", value).unwrap()
}

fn pattern(value: &str) -> Pattern {
    Pattern {
        predicate: Predicate::Likes,
        args: [Term::Constant("e".into()), Term::Constant(value.into())],
    }
}

fn typed(version: u64, facts: BTreeSet<Atom>, names: [(&str, &str); 2]) -> Arc<TypedKnowledge> {
    let schema = Schema::from([(Predicate::Likes, [Sort::Person, Sort::Object])]);
    let domain = Domain::from([
        ("e".into(), Sort::Person),
        ("common".into(), Sort::Object),
        (names[0].0.into(), Sort::Object),
        (names[0].1.into(), Sort::Object),
        (names[1].0.into(), Sort::Object),
        (names[1].1.into(), Sort::Object),
    ]);
    let templates = names
        .iter()
        .enumerate()
        .map(|(i, (assumption, result))| Template {
            source_id: 10 + i as u64,
            variables: vec![],
            head: pattern(result),
            body: vec![pattern("common"), pattern(assumption)],
        })
        .collect::<Vec<_>>();
    let grounded = ground(&schema, &domain, &templates, G).unwrap();
    TypedKnowledge::admit(
        Admission {
            version,
            schema,
            domain,
            templates,
            facts,
            grounded,
        },
        G,
        8,
    )
    .unwrap()
}

fn record(query: &Atom, scope: &str, status: Status) -> Record {
    Record {
        proposition_id: query.as_text(),
        atom: query.clone(),
        source: "synthetic-branch".into(),
        evidence: "branch-local-ground-proof".into(),
        dependencies: BTreeSet::new(), // The independently selected theory has no axioms.
        scope: scope.into(),
        observed_at: 0,
        version: 1,
        expiry: "withdrawal".into(),
        status,
    }
}

#[test]
fn opposed_hypotheses_lose_shared_support_without_becoming_current_claims() {
    // Values left/right stand for mutually exclusive answers to one fixture
    // choice. They are distinct positive atoms, not kernel-imposed negation.
    let names = [("h_left", "q_left"), ("h_right", "q_right")];
    let c = atom("common");
    let h = names.map(|(assumption, _)| atom(assumption));
    let q = names.map(|(_, result)| atom(result));
    let rules = (0..2)
        .map(|i| Rule::new(q[i].clone(), vec![c.clone(), h[i].clone()]).unwrap())
        .collect();
    let owner = TrustedKernel::bootstrap().unwrap();
    let theory = owner.theory(BTreeSet::new(), rules).unwrap();
    let original = typed(11, BTreeSet::from([c.clone()]), names);
    let branches = h
        .clone()
        .map(|candidate| original.revise(&[Edit::Add(candidate)], 1).unwrap());
    let local = [0, 1].map(|i| {
        let k = &branches[i];
        let Outcome::Candidate(ground) = derive(k.snapshot(), &q[i], L) else {
            panic!("expected a local proof");
        };
        let typed_proof = TypedProof {
            knowledge: Arc::clone(k),
            ground,
        };
        assert!(k.verify(&q[i], &typed_proof, L));
        assert!(!branches[1 - i].verify(&q[i], &typed_proof, L));
        assert!(matches!(
            derive(branches[1 - i].snapshot(), &q[i], L),
            Outcome::Nonderived
        ));
        assert!(matches!(
            derive(original.snapshot(), &q[i], L),
            Outcome::Nonderived
        ));
        let cert = admit(&owner, &theory, k.snapshot(), &q[i], &typed_proof.ground, L).unwrap();
        assert_eq!(cert.empirical(), &BTreeSet::from([c.clone(), h[i].clone()]));
        assert!(cert.axioms().is_empty() && cert.unapproved().next().is_none());
        assert_eq!(cert.verifier(), "ground::verify/v1");
        let conditional = Confidence::Proven(Arc::new(cert));
        assert!(!conditional.is_certain(&theory, k.snapshot()));
        let inferred = Claim::new(
            &theory,
            k.snapshot(),
            record(&q[i], names[i].0, Status::Inferred),
            conditional.clone(),
        )
        .expect("valid recorded scoped inference");
        assert!(matches!(
            inferred.current(&theory, k.snapshot()),
            Confidence::Unknown
        ));
        assert!(Claim::new(
            &theory,
            k.snapshot(),
            record(&q[i], names[i].0, Status::Verified),
            conditional.clone()
        )
        .is_none());
        let branch_gate = ProofGate::new(
            &owner,
            &theory,
            Arc::clone(k.snapshot()),
            "ground::verify/v1",
        );
        assert!(branch_gate
            .check(&owner, &q[i], &typed_proof.ground, L)
            .is_none());
        (typed_proof, conditional, inferred)
    });

    let real_after = original.revise(&[Edit::Delete(c.clone())], 1).unwrap();
    assert_eq!(real_after, typed(12, BTreeSet::new(), names));
    assert_eq!(original, typed(11, BTreeSet::from([c.clone()]), names));
    let real_gate = ProofGate::new(
        &owner,
        &theory,
        Arc::clone(real_after.snapshot()),
        "ground::verify/v1",
    );
    for i in 0..2 {
        let (proof, confidence, inferred) = &local[i];
        let branch_after = real_after.revise(&[Edit::Add(h[i].clone())], 1).unwrap();
        assert_eq!(
            branch_after,
            typed(13, BTreeSet::from([h[i].clone()]), names)
        );
        assert_eq!(
            branches[i],
            typed(12, BTreeSet::from([c.clone(), h[i].clone()]), names)
        );
        assert!(branches[i].verify(&q[i], proof, L)); // retained history, not current validity
        assert!(!branch_after.verify(&q[i], proof, L));
        assert!(!real_after.verify(&q[i], proof, L));
        assert!(matches!(
            admit(
                &owner,
                &theory,
                real_after.snapshot(),
                &q[i],
                &proof.ground,
                L
            ),
            Err(Reject::WrongSnapshot)
        ));
        assert!(real_gate.check(&owner, &q[i], &proof.ground, L).is_none());
        assert!(matches!(
            inferred.current(&theory, real_after.snapshot()),
            Confidence::Unknown
        ));
        assert!(Claim::new(
            &theory,
            real_after.snapshot(),
            record(&q[i], "real", Status::Verified),
            confidence.clone()
        )
        .is_none());
        assert!(matches!(
            derive(branch_after.snapshot(), &q[i], L),
            Outcome::Nonderived
        ));
        assert!(matches!(
            derive(real_after.snapshot(), &q[i], L),
            Outcome::Nonderived
        ));
        assert!(matches!(
            derive(branch_after.snapshot(), &q[i], Limits { fuel: 0, nodes: 0 }),
            Outcome::Unknown
        ));
        println!("r119\t{}\tlocal-checked/noncertain\tsibling-reject\trebased-nonderived\treal-verified-reject\tbudget-hold",
                 names[i].0);
    }
    println!("r119\timmutable-original-and-two-historical-branches");
}
