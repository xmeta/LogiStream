use logistream_semantic_kernel::typed::{
    check_lowering, ground, Admission, Domain, GroundError, GroundLimits, Grounded, Pattern,
    Schema, Sort, Template, Term, TypedKnowledge, TypedProof,
};
use logistream_semantic_kernel::{derive, Atom, Limits, Outcome, Predicate, Rule};
use std::collections::BTreeSet;
use std::sync::Arc;

const G: GroundLimits = GroundLimits {
    fuel: 10_000,
    rules: 100,
};
const L: Limits = Limits {
    fuel: 10_000,
    nodes: 100,
};

fn data() -> (Schema, Domain, Vec<Template>) {
    let schema = Schema::from([
        (Predicate::Parent, [Sort::Person; 2]),
        (Predicate::Ancestor, [Sort::Person; 2]),
    ]);
    let domain = Domain::from([
        ("a".into(), Sort::Person),
        ("b".into(), Sort::Person),
        ("o".into(), Sort::Object),
    ]);
    let template = Template {
        source_id: 11,
        variables: vec![Sort::Person; 2],
        head: Pattern {
            predicate: Predicate::Ancestor,
            args: [Term::Variable(0), Term::Variable(1)],
        },
        body: vec![Pattern {
            predicate: Predicate::Parent,
            args: [Term::Variable(0), Term::Variable(1)],
        }],
    };
    (schema, domain, vec![template])
}

#[test]
fn reject_forged_incomplete_or_duplicate_lowering() {
    let (schema, domain, templates) = data();
    let fresh = || ground(&schema, &domain, &templates, G).unwrap();
    let check = |g: &Grounded| check_lowering(&schema, &domain, &templates, g, G);
    assert_eq!(check(&fresh()), Ok(()));
    let mut g = fresh();
    g.rules.pop();
    g.origins.pop();
    assert_eq!(check(&g), Err(GroundError::Invalid));
    let mut g = fresh();
    g.rules[1] = g.rules[0].clone();
    g.origins[1] = g.origins[0].clone();
    assert_eq!(check(&g), Err(GroundError::Invalid));
    let mut g = fresh();
    g.origins[0].0 = 999;
    assert_eq!(check(&g), Err(GroundError::Invalid));
    let mut g = fresh();
    g.origins[0].1[0] = "o".into();
    assert_eq!(check(&g), Err(GroundError::Invalid));
    let mut g = fresh();
    g.origins[0].1[0] = "b".into();
    assert_eq!(check(&g), Err(GroundError::Invalid));
    let mut g = fresh();
    let q = Atom::new(Predicate::Ancestor, "a", "a").unwrap();
    let a = Atom::new(Predicate::Parent, "a", "a").unwrap();
    g.rules[0] = Rule::new(q, vec![a.clone(), a]).unwrap();
    assert_eq!(check(&g), Err(GroundError::Invalid));
    let mut g = fresh();
    g.rules.swap(0, 1);
    g.origins.swap(0, 1);
    assert_eq!(check(&g), Ok(()));
    assert_eq!(
        check_lowering(
            &schema,
            &domain,
            &templates,
            &g,
            GroundLimits {
                fuel: 0,
                rules: 100
            }
        ),
        Err(GroundError::Exhausted)
    );
}

#[test]
fn checked_context_binds_source_and_domain() {
    let (schema, domain, templates) = data();
    let a = Atom::new(Predicate::Parent, "a", "b").unwrap();
    let q = Atom::new(Predicate::Ancestor, "a", "b").unwrap();
    let build = |domain: Domain, templates: Vec<Template>, facts: BTreeSet<Atom>, fuel| {
        let grounded = ground(&schema, &domain, &templates, G).unwrap();
        TypedKnowledge::admit(
            Admission {
                version: 1,
                schema: schema.clone(),
                domain,
                templates,
                facts,
                grounded,
            },
            G,
            fuel,
        )
    };
    let facts = BTreeSet::from([a]);
    let k = build(domain.clone(), templates.clone(), facts.clone(), 1).unwrap();
    let Outcome::Candidate(ground) = derive(k.snapshot(), &q, L) else {
        panic!("expected candidate");
    };
    let proof = TypedProof {
        knowledge: Arc::clone(&k),
        ground,
    };
    assert!(k.verify(&q, &proof, L));
    let same = build(domain.clone(), templates.clone(), facts.clone(), 1).unwrap();
    assert!(same.verify(&q, &proof, L));
    let mut changed = templates.clone();
    changed[0].source_id = 12;
    let changed = build(domain.clone(), changed, facts.clone(), 1).unwrap();
    assert!(!changed.verify(&q, &proof, L));
    let mut extra = domain.clone();
    extra.insert("p".into(), Sort::Object);
    let changed = build(extra, templates.clone(), facts.clone(), 1).unwrap();
    assert!(!changed.verify(&q, &proof, L));
    let bad = Atom::new(Predicate::Parent, "a", "o").unwrap();
    assert_eq!(
        build(domain.clone(), templates.clone(), BTreeSet::from([bad]), 1).unwrap_err(),
        GroundError::Invalid
    );
    assert_eq!(
        build(domain, templates, facts, 0).unwrap_err(),
        GroundError::Exhausted
    );
}

#[test]
fn empty_domain_and_constant_only_rule() {
    let (schema, mut domain, templates) = data();
    domain.retain(|_, sort| *sort != Sort::Person);
    let g = ground(&schema, &domain, &templates, G).unwrap();
    assert!(g.rules.is_empty());
    assert_eq!(check_lowering(&schema, &domain, &templates, &g, G), Ok(()));
    let (schema, domain, mut templates) = data();
    let template = &mut templates[0];
    template.variables.clear();
    for pattern in std::iter::once(&mut template.head).chain(template.body.iter_mut()) {
        pattern.args = [Term::Constant("a".into()), Term::Constant("b".into())];
    }
    let g = ground(&schema, &domain, &templates, G).unwrap();
    assert_eq!(g.rules.len(), 1);
    assert_eq!(check_lowering(&schema, &domain, &templates, &g, G), Ok(()));
}
