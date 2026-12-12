use logistream_semantic_kernel::bounded::{
    derive, verify, workspace_bytes, CompactProof, Exhaustion, Node, Outcome,
};
use logistream_semantic_kernel::{Atom, Predicate, Rule, Snapshot};
use std::collections::BTreeSet;
use std::mem::size_of;

const D: [&str; 3] = ["a", "b", "c"];
const FUEL: usize = 100_000;

fn atom(p: Predicate, x: usize, y: usize) -> Atom {
    Atom::new(p, D[x], D[y]).unwrap()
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
fn exhaustive_fixed_workspace() {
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
        let mut nodes = [None; 18];
        let mut refs = [0; 18];
        for (x, row) in reach.iter().enumerate() {
            for (y, reachable) in row.iter().enumerate() {
                let q = atom(Predicate::Ancestor, x, y);
                match derive(&snapshot, &q, &mut nodes, &mut refs, FUEL) {
                    Outcome::Candidate(proof) => {
                        assert!(*reachable);
                        assert!(verify(&snapshot, &q, &proof, FUEL));
                    }
                    Outcome::Nonderived => assert!(!*reachable),
                    Outcome::Unknown(reason) => panic!("unexpected exhaustion: {reason:?}"),
                }
            }
        }
    }
}

#[test]
fn exact_capacity_and_fuel_boundaries() {
    let a = atom(Predicate::Parent, 0, 1);
    let q = atom(Predicate::Ancestor, 0, 1);
    let snapshot = Snapshot::new(
        1,
        BTreeSet::from([a.clone()]),
        vec![Rule::new(q.clone(), vec![a.clone(), a]).unwrap()],
    );
    let mut nodes = [None; 2];
    let mut refs = [0; 2];
    assert_eq!(
        workspace_bytes(nodes.len(), refs.len()),
        Some(size_of::<[Option<Node<'_>>; 2]>() + size_of::<[usize; 2]>())
    );
    assert_eq!(workspace_bytes(usize::MAX, 1), None);
    assert!(matches!(
        derive(&snapshot, &q, &mut nodes[..1], &mut refs, FUEL),
        Outcome::Unknown(Exhaustion::Nodes)
    ));
    assert!(matches!(
        derive(&snapshot, &q, &mut nodes, &mut refs[..1], FUEL),
        Outcome::Unknown(Exhaustion::References)
    ));
    // 1 seed + 1 rule + 1 head comparison + 4 (premise/lookups) twice.
    for fuel in 0..11 {
        assert!(matches!(
            derive(&snapshot, &q, &mut nodes, &mut refs, fuel),
            Outcome::Unknown(Exhaustion::Fuel)
        ));
    }
    let Outcome::Candidate(proof) = derive(&snapshot, &q, &mut nodes, &mut refs, 11) else {
        panic!("expected proof at exact fuel");
    };
    assert_eq!(proof.references, &[0, 0]);
    assert!(!verify(&snapshot, &q, &proof, 3));
    assert!(verify(&snapshot, &q, &proof, 4));
}

#[test]
fn forged_compact_proofs_and_stale_instances() {
    let a = atom(Predicate::Parent, 0, 1);
    let q = atom(Predicate::Ancestor, 0, 1);
    let rule = Rule::new(q.clone(), vec![a.clone(), a.clone()]).unwrap();
    let snapshot = Snapshot::new(1, BTreeSet::from([a.clone()]), vec![rule.clone()]);
    let same = Snapshot::new(1, BTreeSet::from([a]), vec![rule]);
    let mut nodes = [None; 2];
    let mut refs = [0; 2];
    let Outcome::Candidate(proof) = derive(&snapshot, &q, &mut nodes, &mut refs, FUEL) else {
        panic!("expected candidate");
    };
    assert!(!verify(&same, &q, &proof, FUEL));
    let bad = CompactProof {
        snapshot: &snapshot,
        nodes: proof.nodes,
        references: &[0, 1],
    };
    assert!(!verify(&snapshot, &q, &bad, FUEL));
    let bad = CompactProof {
        snapshot: &snapshot,
        nodes: proof.nodes,
        references: &[0, 0, 0],
    };
    assert!(!verify(&snapshot, &q, &bad, FUEL));
    let bad_nodes = [
        proof.nodes[0],
        Some(Node::Rule {
            atom: &q,
            rule: 0,
            start: usize::MAX,
            len: 2,
        }),
    ];
    let bad = CompactProof {
        snapshot: &snapshot,
        nodes: &bad_nodes,
        references: proof.references,
    };
    assert!(!verify(&snapshot, &q, &bad, FUEL));
    let bad = CompactProof {
        snapshot: &snapshot,
        nodes: &[Some(Node::Fact(&q))],
        references: &[],
    };
    assert!(!verify(&snapshot, &q, &bad, FUEL));
}

#[test]
fn explicit_byte_budget_is_checked_before_writes() {
    use logistream_semantic_kernel::bounded::{derive_with_byte_limit, verify_with_byte_limit};
    let a = atom(Predicate::Parent, 0, 1);
    let q = atom(Predicate::Ancestor, 0, 1);
    let miss = atom(Predicate::Ancestor, 1, 0);
    let snapshot = Snapshot::new(
        1,
        BTreeSet::from([a.clone()]),
        vec![Rule::new(q.clone(), vec![a.clone(), a]).unwrap()],
    );
    let mut nodes = [None; 2];
    let mut refs = [usize::MAX; 2];
    let bytes = workspace_bytes(2, 2).unwrap();
    for query in [&q, &miss] {
        assert!(matches!(
            derive_with_byte_limit(&snapshot, query, &mut nodes, &mut refs, FUEL, bytes - 1),
            Outcome::Unknown(Exhaustion::Bytes)
        ));
        assert!(nodes.iter().all(Option::is_none));
        assert_eq!(refs, [usize::MAX; 2]);
    }
    let Outcome::Candidate(proof) =
        derive_with_byte_limit(&snapshot, &q, &mut nodes, &mut refs, FUEL, bytes)
    else {
        panic!("exact byte cap should succeed");
    };
    assert!(verify_with_byte_limit(&snapshot, &q, &proof, FUEL, bytes));
    assert!(!verify_with_byte_limit(
        &snapshot,
        &q,
        &proof,
        FUEL,
        bytes - 1
    ));
    assert!(!verify_with_byte_limit(
        &snapshot, &miss, &proof, FUEL, bytes
    ));
    assert!(matches!(
        derive_with_byte_limit(&snapshot, &q, &mut nodes, &mut refs, 0, bytes),
        Outcome::Unknown(Exhaustion::Fuel)
    ));
    let empty = Snapshot::new(0, BTreeSet::new(), vec![]);
    assert!(matches!(
        derive_with_byte_limit(&empty, &q, &mut [], &mut [], 0, 0),
        Outcome::Nonderived
    ));
}
