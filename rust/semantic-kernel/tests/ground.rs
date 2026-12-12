use logistream_semantic_kernel::{
    derive, verify, Atom, Limits, Outcome, Predicate, Rule, Snapshot, Step,
};
use std::collections::BTreeSet;

const LIMITS: Limits = Limits {
    fuel: 100_000,
    nodes: 100,
};
const DOMAIN: [&str; 3] = ["a", "b", "c"];

fn atom(p: Predicate, x: usize, y: usize) -> Atom {
    Atom::new(p, DOMAIN[x], DOMAIN[y]).unwrap()
}

fn rules() -> Vec<Rule> {
    let mut rules = Vec::new();
    for x in 0..3 {
        for y in 0..3 {
            rules.push(
                Rule::new(
                    atom(Predicate::Ancestor, x, y),
                    vec![atom(Predicate::Parent, x, y)],
                )
                .unwrap(),
            );
            for z in 0..3 {
                rules.push(
                    Rule::new(
                        atom(Predicate::Ancestor, x, z),
                        vec![
                            atom(Predicate::Parent, x, y),
                            atom(Predicate::Ancestor, y, z),
                        ],
                    )
                    .unwrap(),
                );
            }
        }
    }
    rules
}

#[test]
fn exhaustive_positive_paths() {
    for mask in 0_u16..512 {
        let mut reach = [[false; 3]; 3];
        let mut facts = BTreeSet::new();
        for (x, row) in reach.iter_mut().enumerate() {
            for (y, cell) in row.iter_mut().enumerate() {
                if mask & (1 << (3 * x + y)) != 0 {
                    *cell = true;
                    facts.insert(atom(Predicate::Parent, x, y));
                }
            }
        }
        // Independent transitive-closure oracle; no reflexive initialization.
        for k in 0..3 {
            let pivot = reach[k];
            for row in &mut reach {
                if row[k] {
                    for (cell, through) in row.iter_mut().zip(pivot) {
                        *cell |= through;
                    }
                }
            }
        }
        let snapshot = Snapshot::new(u64::from(mask), facts, rules());
        for (x, row) in reach.iter().enumerate() {
            for (y, reachable) in row.iter().enumerate() {
                let q = atom(Predicate::Ancestor, x, y);
                match derive(&snapshot, &q, LIMITS) {
                    Outcome::Candidate(proof) => {
                        assert!(*reachable);
                        assert!(verify(&snapshot, &q, &proof, LIMITS));
                    }
                    Outcome::Nonderived => assert!(!*reachable),
                    Outcome::Unknown => panic!("unexpected exhaustion"),
                }
            }
        }
    }
}

#[test]
fn forged_stale_and_exhausted() {
    let a = atom(Predicate::Parent, 0, 1);
    let q = atom(Predicate::Ancestor, 0, 1);
    let s = Snapshot::new(1, BTreeSet::from([a.clone()]), rules());
    let Outcome::Candidate(proof) = derive(&s, &q, LIMITS) else {
        panic!("expected candidate");
    };
    assert!(verify(&s, &q, &proof, LIMITS));
    let stale = Snapshot::new(2, BTreeSet::from([a]), rules());
    let changed = Snapshot::new(1, BTreeSet::new(), rules());
    assert!(!verify(&stale, &q, &proof, LIMITS));
    assert!(!verify(&changed, &q, &proof, LIMITS));
    let mut forged = proof.clone();
    forged.steps = vec![Step::Fact(q.clone())];
    assert!(!verify(&s, &q, &forged, LIMITS));
    let mut forged = proof.clone();
    let last = forged.steps.len() - 1;
    if let Step::Rule { premises, .. } = &mut forged.steps[last] {
        premises[0] = last;
    }
    assert!(!verify(&s, &q, &forged, LIMITS));
    for limit in [
        Limits {
            fuel: 0,
            nodes: 100,
        },
        Limits {
            fuel: 100,
            nodes: 0,
        },
    ] {
        assert!(matches!(derive(&s, &q, limit), Outcome::Unknown));
        assert!(!verify(&s, &q, &proof, limit));
    }
}

#[test]
fn repeated_premises_and_validation() {
    let a = atom(Predicate::Likes, 0, 1);
    let q = atom(Predicate::Likes, 1, 2);
    assert!(Atom::new(Predicate::Likes, "A", "b").is_err());
    assert!(Rule::new(q.clone(), vec![]).is_err());
    let rule = Rule::new(q.clone(), vec![a.clone(), a.clone()]).unwrap();
    let snapshot = Snapshot::new(0, BTreeSet::from([a]), vec![rule]);
    let Outcome::Candidate(proof) = derive(&snapshot, &q, LIMITS) else {
        panic!("expected candidate");
    };
    assert!(verify(&snapshot, &q, &proof, LIMITS));
    let mut forged = proof;
    if let Step::Rule { premises, .. } = &mut forged.steps[1] {
        premises.pop();
    }
    assert!(!verify(&snapshot, &q, &forged, LIMITS));
}
