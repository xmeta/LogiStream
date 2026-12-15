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

#[test]
fn a_blocker_cannot_establish_completeness_of_its_input_grounding() {
    use logistream_semantic_kernel::{bounded::verify_blocker, Snapshot};

    // Ancestor(x, b) <- Parent(x, y). Two possible witnesses per x.
    let (schema, domain, mut templates) = data();
    templates[0].head.args[1] = Term::Constant("b".into());
    let q = Atom::new(Predicate::Ancestor, "a", "b").unwrap();
    let facts = BTreeSet::from([Atom::new(Predicate::Parent, "a", "b").unwrap()]);
    let blocked = [q.clone(), Atom::new(Predicate::Parent, "a", "a").unwrap()].into();
    let lower = || ground(&schema, &domain, &templates, G).unwrap();
    let admit = |grounded| {
        TypedKnowledge::admit(
            Admission {
                version: 1,
                schema: schema.clone(),
                domain: domain.clone(),
                templates: templates.clone(),
                facts: facts.clone(),
                grounded,
            },
            G,
            1,
        )
    };

    let mut partial = lower();
    assert_eq!(partial.rules.len(), 4);
    let missing = partial
        .origins
        .iter()
        .position(|(id, binding)| *id == 11 && binding == &["a", "b"])
        .unwrap();
    partial.origins.remove(missing);
    partial.rules.remove(missing);

    // An internally valid cut for a different (truncated) ground problem.
    let raw = Snapshot::new(1, facts.clone(), partial.rules.clone());
    assert_eq!(verify_blocker(&raw, &q, &blocked, L), Ok(true));
    assert_eq!(admit(partial).unwrap_err(), GroundError::Invalid);

    let full = admit(lower()).unwrap();
    assert_eq!(verify_blocker(full.snapshot(), &q, &blocked, L), Ok(false));
    let Outcome::Candidate(ground) = derive(full.snapshot(), &q, L) else {
        panic!("the omitted binding provides a positive witness");
    };
    let proof = TypedProof {
        knowledge: Arc::clone(&full),
        ground,
    };
    assert!(full.verify(&q, &proof, L));
}

#[test]
fn a_same_size_grounding_must_preserve_repeated_argument_positions() {
    use logistream_semantic_kernel::{bounded::verify_blocker, verify, Snapshot};
    use Predicate::{Ancestor, Likes, Parent};
    use Term::{Constant, Variable};

    // Likes(x, o) <- Parent(x, y), Ancestor(y, y).
    let (mut schema, domain, mut templates) = data();
    schema.insert(Likes, [Sort::Person, Sort::Object]);
    templates[0].head = Pattern {
        predicate: Likes,
        args: [Variable(0), Constant("o".into())],
    };
    templates[0].body.push(Pattern {
        predicate: Ancestor,
        args: [Variable(1), Variable(1)],
    });

    // Bound binary control: bind x first, then probe both positions with y.
    let parents = [("a", "b")];
    let ancestors = BTreeSet::from([("b", "b")]);
    let witnesses: Vec<_> = parents
        .iter()
        .filter_map(|&(x, y)| (x == "a" && ancestors.contains(&(y, y))).then_some(y))
        .collect();
    assert_eq!(witnesses, ["b"]);
    let atom = |p, x: &str, y: &str| Atom::new(p, x, y).unwrap();
    let facts: BTreeSet<_> = parents
        .iter()
        .map(|&(x, y)| atom(Parent, x, y))
        .chain(ancestors.iter().map(|&(x, y)| atom(Ancestor, x, y)))
        .collect();
    let q = atom(Likes, "a", "o");
    let blocked = [q.clone(), atom(Parent, "a", "a"), atom(Ancestor, "b", "a")].into();
    let mut g = ground(&schema, &domain, &templates, G).unwrap();
    let check = |g: &Grounded| check_lowering(&schema, &domain, &templates, g, G);
    assert_eq!(g.rules.len(), 4);
    assert_eq!(check(&g), Ok(()));
    let full = Snapshot::new(1, facts.clone(), g.rules.clone());
    let Outcome::Candidate(proof) = derive(&full, &q, L) else {
        panic!("the bound witness must derive the query");
    };
    assert!(verify(&full, &q, &proof, L));
    assert_eq!(verify_blocker(&full, &q, &blocked, L), Ok(false));

    // Synthetic faulty specialization, not a production path. Keep every
    // origin, sort and body length; only the second y is replaced by x.
    let i = g
        .origins
        .iter()
        .position(|(id, b)| *id == 11 && b == &["a", "b"])
        .unwrap();
    let instance = |last: &str| {
        Rule::new(
            q.clone(),
            vec![atom(Parent, "a", "b"), atom(Ancestor, "b", last)],
        )
        .unwrap()
    };
    assert_eq!(g.rules[i], instance("b"));
    g.rules[i] = instance("a");
    assert_eq!(check(&g), Err(GroundError::Invalid));
    let raw = Snapshot::new(1, facts, g.rules);
    assert!(matches!(derive(&raw, &q, L), Outcome::Nonderived));
    assert_eq!(verify_blocker(&raw, &q, &blocked, L), Ok(true));
}
