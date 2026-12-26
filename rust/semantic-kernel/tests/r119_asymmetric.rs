//! Test-only #119 fixed asymmetric branch, not a runtime trust boundary.
use logistream_semantic_kernel::epistemic::{admit, revalidation::ProofGate, TrustedKernel};
use logistream_semantic_kernel::typed::{
    ground, Admission, Domain, GroundLimits, Pattern, Schema, Sort, Template, Term, TypedKnowledge,
    TypedProof,
};
use logistream_semantic_kernel::{derive, Atom, Edit, Limits, Outcome, Predicate, Rule};
use std::{collections::BTreeSet, sync::Arc};
const G: GroundLimits = GroundLimits {
    fuel: 256,
    rules: 2,
};
const L: Limits = Limits { fuel: 64, nodes: 8 };
fn atom(x: &str) -> Atom {
    Atom::new(Predicate::Likes, "e", x).unwrap()
}
fn pat(x: &str) -> Pattern {
    Pattern {
        predicate: Predicate::Likes,
        args: [Term::Constant("e".into()), Term::Constant(x.into())],
    }
}
fn knowledge(version: u64, xs: &[&str]) -> Arc<TypedKnowledge> {
    let schema = Schema::from([(Predicate::Likes, [Sort::Person, Sort::Object])]);
    let mut domain = Domain::from([("e".into(), Sort::Person)]);
    for x in ["c_l", "c_r", "h_l", "h_r", "q"] {
        domain.insert(x.into(), Sort::Object);
    }
    let templates = [("c_l", "h_l"), ("c_r", "h_r")]
        .iter()
        .enumerate()
        .map(|(i, (c, h))| Template {
            source_id: 10 + i as u64,
            variables: vec![],
            head: pat("q"),
            body: vec![pat(c), pat(h)],
        })
        .collect::<Vec<_>>();
    let grounded = ground(&schema, &domain, &templates, G).unwrap();
    TypedKnowledge::admit(
        Admission {
            version,
            schema,
            domain,
            templates,
            facts: xs.iter().map(|x| atom(x)).collect(),
            grounded,
        },
        G,
        8,
    )
    .unwrap()
}
#[derive(Clone, Copy, PartialEq, Eq)]
struct Scope {
    world: &'static str,
    branch: &'static str,
    epoch: &'static str,
    profile: &'static str,
}
fn permits(expected: Scope, offered: Scope, k: &TypedKnowledge, q: &Atom, p: &TypedProof) -> bool {
    expected.world == "Hypothetical" && expected == offered && k.verify(q, p, L)
}
#[test]
fn fixed_nine_contexts_and_thirty_six_receipts() {
    let q = atom("q");
    let owner = TrustedKernel::bootstrap().unwrap();
    let rules = [("c_l", "h_l"), ("c_r", "h_r")]
        .iter()
        .map(|(c, h)| Rule::new(q.clone(), vec![atom(c), atom(h)]).unwrap())
        .collect();
    let theory = owner.theory(BTreeSet::new(), rules).unwrap();
    type ContextRow = (
        &'static str,
        &'static str,
        u64,
        &'static [&'static str],
        Option<u64>,
        &'static [&'static str],
    );
    let rows: [ContextRow; 9] = [
        ("E0", "Reality", 11, &["c_l", "c_r"], None, &[]),
        (
            "E0",
            "L",
            12,
            &["c_l", "c_r", "h_l"],
            Some(10),
            &["c_l", "h_l"],
        ),
        (
            "E0",
            "R",
            12,
            &["c_l", "c_r", "h_r"],
            Some(11),
            &["c_r", "h_r"],
        ),
        ("E1-L", "Reality", 12, &["c_r"], None, &[]),
        ("E1-L", "L", 13, &["c_r", "h_l"], None, &[]),
        ("E1-L", "R", 13, &["c_r", "h_r"], Some(11), &["c_r", "h_r"]),
        ("E1-R", "Reality", 12, &["c_l"], None, &[]),
        ("E1-R", "L", 13, &["c_l", "h_l"], Some(10), &["c_l", "h_l"]),
        ("E1-R", "R", 13, &["c_l", "h_r"], None, &[]),
    ];
    let contexts = rows
        .iter()
        .map(|(epoch, branch, version, facts, _, _)| {
            (
                Scope {
                    world: if *branch == "Reality" {
                        "Reality"
                    } else {
                        "Hypothetical"
                    },
                    branch,
                    epoch,
                    profile: "finite-119-v1",
                },
                knowledge(*version, facts),
            )
        })
        .collect::<Vec<_>>();
    let base = &contexts[0].1;
    let left = base.revise(&[Edit::Delete(atom("c_l"))], 1).unwrap();
    let right = base.revise(&[Edit::Delete(atom("c_r"))], 1).unwrap();
    for (start, real) in [(0, Arc::clone(base)), (3, left), (6, right)] {
        assert_eq!(real, contexts[start].1);
        for (offset, leaf) in [(1, "h_l"), (2, "h_r")] {
            assert_eq!(
                real.revise(&[Edit::Add(atom(leaf))], 1).unwrap(),
                contexts[start + offset].1
            );
        }
    }
    let winners = [1, 2, 5, 7];
    let mut tickets = Vec::new();
    for (i, (scope, k)) in contexts.iter().enumerate() {
        match derive(k.snapshot(), &q, L) {
            Outcome::Candidate(ground) => {
                assert!(winners.contains(&i));
                let p = TypedProof {
                    knowledge: Arc::clone(k),
                    ground,
                };
                assert!(k.verify(&q, &p, L));
                let Some(logistream_semantic_kernel::Step::Rule { rule, .. }) =
                    p.ground.steps.last()
                else {
                    panic!("missing rule")
                };
                assert_eq!(Some(k.origins()[*rule].0), rows[i].4);
                let cert = admit(&owner, &theory, k.snapshot(), &q, &p.ground, L).unwrap();
                assert_eq!(
                    *cert.empirical(),
                    rows[i].5.iter().map(|v| atom(v)).collect::<BTreeSet<_>>()
                );
                assert!(cert.axioms().is_empty());
                let gate = ProofGate::new(
                    &owner,
                    &theory,
                    Arc::clone(k.snapshot()),
                    "ground::verify/v1",
                );
                assert!(gate.check(&owner, &q, &p.ground, L).is_none());
                tickets.push((*scope, p));
            }
            Outcome::Nonderived => assert!(!winners.contains(&i)),
            _ => panic!("unexpected UNKNOWN at full cap"),
        }
    }
    assert_eq!(tickets.len(), 4);
    for (i, (scope, k)) in contexts.iter().enumerate() {
        for (j, (offered, p)) in tickets.iter().enumerate() {
            assert_eq!(
                permits(*scope, *offered, k, &q, p),
                i == winners[j],
                "matrix cell {i},{j}"
            );
        }
    }
    let (scope, p) = &tickets[2];
    let same = knowledge(13, &["c_r", "h_r"]);
    assert!(
        same.verify(&q, p, L),
        "typed proof is structurally scoped, not handle-authenticated"
    );
    assert!(permits(*scope, *scope, &same, &q, p));
    for changed in [
        Scope {
            world: "Reality",
            ..*scope
        },
        Scope {
            branch: "untrusted",
            ..*scope
        },
        Scope {
            epoch: "OTHER",
            ..*scope
        },
        Scope {
            profile: "OTHER",
            ..*scope
        },
    ] {
        assert!(!permits(changed, *scope, &same, &q, p));
    }
    assert!(matches!(
        derive(same.snapshot(), &q, Limits { fuel: 0, nodes: 0 }),
        Outcome::Unknown
    ));
}
