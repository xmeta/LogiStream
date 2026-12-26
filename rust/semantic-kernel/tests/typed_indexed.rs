use logistream_semantic_kernel::typed::{
    fact, ground, Domain, GroundError, GroundLimits, Pattern, Schema, Sort, Template, Term,
};
use logistream_semantic_kernel::{
    derive_indexed, verify, Atom, Limits, Mode, Outcome, Predicate, Rule, Snapshot,
};
use std::collections::BTreeSet;

const L: Limits = Limits {
    fuel: 10_000,
    nodes: 100,
};
const G: GroundLimits = GroundLimits {
    fuel: 10_000,
    rules: 100,
};

fn pat(p: Predicate, x: usize, y: usize) -> Pattern {
    Pattern {
        predicate: p,
        args: [Term::Variable(x), Term::Variable(y)],
    }
}

#[test]
fn typed_lowering_and_provenance() {
    let domain = Domain::from([
        ("a".into(), Sort::Person),
        ("b".into(), Sort::Person),
        ("o".into(), Sort::Object),
    ]);
    let schema = Schema::from([
        (Predicate::Parent, [Sort::Person; 2]),
        (Predicate::Ancestor, [Sort::Person; 2]),
    ]);
    let template = Template {
        source_id: 17,
        variables: vec![Sort::Person; 2],
        head: pat(Predicate::Ancestor, 0, 1),
        body: vec![pat(Predicate::Parent, 0, 1)],
    };
    let grounded = ground(&schema, &domain, std::slice::from_ref(&template), G).unwrap();
    assert_eq!(grounded.rules.len(), 4);
    assert_eq!(grounded.origins[1], (17, vec!["a".into(), "b".into()]));
    let a = fact(&schema, &domain, Predicate::Parent, "a", "b").unwrap();
    let q = fact(&schema, &domain, Predicate::Ancestor, "a", "b").unwrap();
    assert!(fact(&schema, &domain, Predicate::Parent, "a", "o").is_err());
    let snapshot = Snapshot::new(0, BTreeSet::from([a]), grounded.rules);
    for mode in [Mode::All, Mode::Demand] {
        let Outcome::Candidate(proof) = derive_indexed(&snapshot, &q, L, mode) else {
            panic!("expected candidate");
        };
        assert!(verify(&snapshot, &q, &proof, L));
    }
    assert!(matches!(
        ground(
            &schema,
            &domain,
            std::slice::from_ref(&template),
            GroundLimits {
                fuel: 0,
                rules: 100
            }
        ),
        Err(GroundError::Exhausted)
    ));
    assert!(matches!(
        ground(
            &schema,
            &domain,
            std::slice::from_ref(&template),
            GroundLimits {
                fuel: 10_000,
                rules: 3
            }
        ),
        Err(GroundError::Exhausted)
    ));
    let mut bad = template.clone();
    bad.variables[0] = Sort::Object;
    assert!(matches!(
        ground(&schema, &domain, &[bad], G),
        Err(GroundError::Invalid)
    ));
    let mut bad = template.clone();
    bad.body = vec![pat(Predicate::Parent, 0, 0)];
    assert!(matches!(
        ground(&schema, &domain, &[bad], G),
        Err(GroundError::Invalid)
    ));
    assert!(matches!(
        ground(&schema, &domain, &[template.clone(), template], G),
        Err(GroundError::Invalid)
    ));
}

#[test]
fn indexed_cycles_repetition_and_budget() {
    let a = Atom::new(Predicate::Likes, "a", "b").unwrap();
    let b = Atom::new(Predicate::Likes, "b", "c").unwrap();
    let q = Atom::new(Predicate::Likes, "c", "a").unwrap();
    let rules = vec![
        Rule::new(b.clone(), vec![a.clone(), a.clone()]).unwrap(),
        Rule::new(a.clone(), vec![b.clone()]).unwrap(),
        Rule::new(q.clone(), vec![b]).unwrap(),
    ];
    let snapshot = Snapshot::new(1, BTreeSet::from([a]), rules.clone());
    let empty = Snapshot::new(2, BTreeSet::new(), rules);
    for mode in [Mode::All, Mode::Demand] {
        let Outcome::Candidate(proof) = derive_indexed(&snapshot, &q, L, mode) else {
            panic!("expected candidate");
        };
        assert!(verify(&snapshot, &q, &proof, L));
        assert!(!verify(&empty, &q, &proof, L));
        assert!(matches!(
            derive_indexed(&empty, &q, L, mode),
            Outcome::Nonderived
        ));
        for fuel in 0..5 {
            assert!(matches!(
                derive_indexed(&snapshot, &q, Limits { fuel, nodes: 100 }, mode),
                Outcome::Unknown
            ));
        }
        assert!(matches!(
            derive_indexed(
                &snapshot,
                &q,
                Limits {
                    fuel: 1000,
                    nodes: 1
                },
                mode
            ),
            Outcome::Unknown
        ));
    }
}
