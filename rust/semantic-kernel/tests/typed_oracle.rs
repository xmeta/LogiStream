//! Finite model oracle over independently constructed typed rule instances.
use logistream_semantic_kernel::typed::{
    check_lowering, decode_typed, encode_typed, ground, Admission, Domain, GroundError,
    GroundLimits, Grounded, Pattern, Schema, Sort, Template, Term, TypedKnowledge, TypedProof,
};
use logistream_semantic_kernel::wire::WireLimits;
use logistream_semantic_kernel::{derive, Atom, Edit, Limits, Outcome, Predicate, Rule};
use std::collections::BTreeSet;
use std::sync::Arc;

const G: GroundLimits = GroundLimits {
    fuel: 100_000,
    rules: 100,
};
const L: Limits = Limits {
    fuel: 100_000,
    nodes: 100,
};
const W: WireLimits = WireLimits {
    bytes: 65_536,
    nodes: 100,
    references: 1000,
    fuel: 100_000,
};
const PEOPLE: [&str; 2] = ["a", "b"];
const OBJECTS: [&str; 2] = ["o", "p"];
const N: usize = 13;

fn atom(p: Predicate, x: &str, y: &str) -> Atom {
    Atom::new(p, x, y).unwrap()
}

fn pat(p: Predicate, x: usize, y: usize) -> Pattern {
    Pattern {
        predicate: p,
        args: [Term::Variable(x), Term::Variable(y)],
    }
}

fn constant(s: &str) -> Term {
    Term::Constant(s.into())
}

fn fixture() -> (Schema, Domain, Vec<Template>, Vec<Atom>) {
    use Predicate::{Ancestor, Likes, Parent, Prami};
    use Sort::{Entity, Object, Person};
    let schema = Schema::from([
        (Ancestor, [Person; 2]),
        (Parent, [Person; 2]),
        (Likes, [Person, Object]),
        (Prami, [Entity; 2]),
    ]);
    let domain = Domain::from([
        ("a".into(), Person),
        ("b".into(), Person),
        ("e".into(), Entity),
        ("o".into(), Object),
        ("p".into(), Object),
    ]);
    let templates = vec![
        Template {
            source_id: 11,
            variables: vec![Person; 2],
            head: pat(Ancestor, 0, 1),
            body: vec![pat(Parent, 0, 1)],
        },
        Template {
            source_id: 12,
            variables: vec![Person; 3],
            head: pat(Ancestor, 0, 2),
            body: vec![pat(Parent, 0, 1), pat(Ancestor, 1, 2)],
        },
        Template {
            source_id: 13,
            variables: vec![Person, Person, Object],
            head: pat(Likes, 0, 2),
            body: vec![pat(Ancestor, 0, 1), pat(Likes, 1, 2)],
        },
        Template {
            source_id: 14,
            variables: vec![],
            head: Pattern {
                predicate: Prami,
                args: [constant("e"), constant("e")],
            },
            body: vec![Pattern {
                predicate: Likes,
                args: [constant("a"), constant("o")],
            }],
        },
        Template {
            source_id: 15,
            variables: vec![Person],
            head: Pattern {
                predicate: Likes,
                args: [Term::Variable(0), constant("p")],
            },
            body: vec![
                Pattern {
                    predicate: Likes,
                    args: [Term::Variable(0), constant("o")],
                },
                Pattern {
                    predicate: Likes,
                    args: [Term::Variable(0), constant("o")],
                },
            ],
        },
    ];
    let mut universe = Vec::new();
    for p in [Ancestor, Parent, Likes] {
        for x in PEOPLE {
            for y in if p == Likes { OBJECTS } else { PEOPLE } {
                universe.push(atom(p, x, y));
            }
        }
    }
    universe.push(atom(Prami, "e", "e"));
    (schema, domain, templates, universe)
}

fn explicit_instances(templates: &[Template], universe: &[Atom]) -> (Grounded, Vec<(u16, u16)>) {
    use Predicate::{Ancestor, Likes, Parent, Prami};
    let mut expected = Grounded {
        rules: Vec::new(),
        origins: Vec::new(),
    };
    let mut clauses = Vec::new();
    let mask = |a: &Atom| 1_u16 << universe.iter().position(|x| x == a).unwrap();
    for t in templates {
        let mut emit = |bindings: &[&str], head: Atom, body: Vec<Atom>| {
            clauses.push((mask(&head), body.iter().fold(0, |m, a| m | mask(a))));
            expected.rules.push(Rule::new(head, body).unwrap());
            expected
                .origins
                .push((t.source_id, bindings.iter().map(|s| (*s).into()).collect()));
        };
        // Source-specific explicit products; no traversal of production patterns.
        match t.source_id {
            11 => {
                for x in PEOPLE {
                    for y in PEOPLE {
                        emit(&[x, y], atom(Ancestor, x, y), vec![atom(Parent, x, y)]);
                    }
                }
            }
            12 | 13 => {
                for x in PEOPLE {
                    for y in PEOPLE {
                        if t.source_id == 12 {
                            for z in PEOPLE {
                                emit(
                                    &[x, y, z],
                                    atom(Ancestor, x, z),
                                    vec![atom(Parent, x, y), atom(Ancestor, y, z)],
                                );
                            }
                        } else {
                            for z in OBJECTS {
                                emit(
                                    &[x, y, z],
                                    atom(Likes, x, z),
                                    vec![atom(Ancestor, x, y), atom(Likes, y, z)],
                                );
                            }
                        }
                    }
                }
            }
            14 => emit(&[], atom(Prami, "e", "e"), vec![atom(Likes, "a", "o")]),
            15 => {
                for x in PEOPLE {
                    emit(&[x], atom(Likes, x, "p"), vec![atom(Likes, x, "o"); 2]);
                }
            }
            _ => unreachable!(),
        }
    }
    (expected, clauses)
}

fn model_intersection(facts: u16, clauses: &[(u16, u16)]) -> u16 {
    let all = (1 << N) - 1;
    let mut intersection = all;
    for assignment in 0..=all {
        if assignment & facts == facts
            && clauses
                .iter()
                .all(|&(head, body)| assignment & body != body || assignment & head != 0)
        {
            intersection &= assignment;
        }
    }
    intersection
}

#[test]
fn typed_admission_revision_and_proofs_against_finite_models() {
    let (schema, domain, templates, universe) = fixture();
    assert_eq!(universe.len(), N);
    let mut seed = 20261215_u64;
    let mut checks = 0;
    let mut positive = 0;
    let mut negative = 0;
    for case in 0..64_u64 {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        let mut mask = (seed as u16) & ((1 << N) - 1);
        let mut selected: Vec<_> = templates
            .iter()
            .enumerate()
            .filter(|(i, _)| case & (1 << i) != 0)
            .map(|(_, t)| t.clone())
            .collect();
        if case & 32 != 0 {
            selected.reverse();
        }
        let (expected, clauses) = explicit_instances(&selected, &universe);
        let actual = ground(&schema, &domain, &selected, G).unwrap();
        assert_eq!(actual, expected);
        assert_eq!(
            check_lowering(&schema, &domain, &selected, &expected, G),
            Ok(())
        );
        if !actual.rules.is_empty() {
            let mut forged = Grounded {
                rules: actual.rules.clone(),
                origins: actual.origins.clone(),
            };
            forged.origins[0].0 = u64::MAX;
            assert_eq!(
                check_lowering(&schema, &domain, &selected, &forged, G),
                Err(GroundError::Invalid)
            );
        }
        let facts = universe
            .iter()
            .enumerate()
            .filter(|(i, _)| mask & (1 << i) != 0)
            .map(|(_, a)| a.clone())
            .collect::<BTreeSet<_>>();
        let mut k = TypedKnowledge::admit(
            Admission {
                version: case,
                schema: schema.clone(),
                domain: domain.clone(),
                templates: selected,
                facts,
                grounded: actual,
            },
            G,
            N,
        )
        .unwrap();
        for revision in 0..2 {
            let truth = model_intersection(mask, &clauses);
            for (i, q) in universe.iter().enumerate() {
                match derive(k.snapshot(), q, L) {
                    Outcome::Candidate(ground) => {
                        assert_ne!(truth & (1 << i), 0);
                        let proof = TypedProof {
                            knowledge: Arc::clone(&k),
                            ground,
                        };
                        assert!(k.verify(q, &proof, L));
                        let bytes = encode_typed(&k, q, &proof, W).unwrap();
                        let decoded = decode_typed(&k, q, &bytes, W).unwrap();
                        assert!(k.verify(q, &decoded, L));
                        positive += 1;
                    }
                    Outcome::Nonderived => {
                        assert_eq!(truth & (1 << i), 0);
                        negative += 1;
                    }
                    Outcome::Unknown => panic!("ample budget exhausted"),
                }
                checks += 1;
            }
            if revision == 0 {
                // Toggle two distinct facts in one transaction.
                let i = (case as usize) % N;
                let j = (i + 1) % N;
                let edits: Vec<_> = [i, j]
                    .into_iter()
                    .map(|i| {
                        let edit = if mask & (1 << i) == 0 {
                            Edit::Add(universe[i].clone())
                        } else {
                            Edit::Delete(universe[i].clone())
                        };
                        mask ^= 1 << i;
                        edit
                    })
                    .collect();
                k = k.revise(&edits, 2).unwrap();
            }
        }
    }
    assert_eq!(checks, 64 * 2 * N);
    assert!(positive > 0 && negative > 0);
    println!("TYPED_ORACLE systems=64 revisions=64 queries={checks} positive={positive} negative={negative}");
}

#[test]
fn typed_cartesian_overflow_and_empty_sort() {
    use Predicate::{Likes, Parent};
    use Sort::{Object, Person};
    let schema = Schema::from([(Parent, [Person; 2]), (Likes, [Person, Object])]);
    let domain = Domain::from([("a".into(), Person), ("b".into(), Person)]);
    let n = usize::BITS as usize + 1;
    let mut template = Template {
        source_id: 1,
        variables: vec![Person; n],
        head: pat(Parent, 0, 0),
        body: (0..n).map(|i| pat(Parent, i, i)).collect(),
    };
    let empty = Grounded {
        rules: vec![],
        origins: vec![],
    };
    assert_eq!(
        check_lowering(
            &schema,
            &domain,
            &[template.clone()],
            &empty,
            GroundLimits {
                fuel: G.fuel,
                rules: usize::MAX
            },
        ),
        Err(GroundError::Exhausted)
    );
    assert_eq!(
        ground(
            &schema,
            &domain,
            &[template.clone()],
            GroundLimits {
                fuel: G.fuel,
                rules: 1
            }
        ),
        Err(GroundError::Exhausted)
    );
    template.variables.push(Object);
    template.body.push(pat(Likes, 0, n));
    assert_eq!(
        ground(&schema, &domain, &[template.clone()], G).unwrap(),
        empty
    );
    assert_eq!(
        check_lowering(&schema, &domain, &[template], &empty, G),
        Ok(())
    );
}
