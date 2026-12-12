use logistream_semantic_kernel::prepared::{IndexError, PreparedIndex};
use logistream_semantic_kernel::{
    verify, Atom, Edit, Limits, Mode, Outcome, Predicate, Rule, Snapshot,
};
use std::collections::BTreeSet;
use std::sync::Arc;

const L: Limits = Limits {
    fuel: 1000,
    nodes: 20,
};

fn atom(x: &str) -> Atom {
    Atom::new(Predicate::Likes, x, "target").unwrap()
}

#[test]
fn reusable_index_rebinds_facts_not_conclusions() {
    let a = atom("a");
    let b = atom("b");
    let q = atom("q");
    let rules = vec![
        Rule::new(b.clone(), vec![a.clone(), a.clone()]).unwrap(),
        Rule::new(q.clone(), vec![b.clone()]).unwrap(),
        Rule::new(a.clone(), vec![q.clone()]).unwrap(),
    ];
    let snapshot = Snapshot::new(0, BTreeSet::from([a.clone()]), rules.clone());
    assert_eq!(
        PreparedIndex::build(Arc::clone(&snapshot), 6).unwrap_err(),
        IndexError::Exhausted
    );
    let index = PreparedIndex::build(Arc::clone(&snapshot), 7).unwrap();
    let deleted = snapshot.revise(&[Edit::Delete(a.clone())], 1).unwrap();
    assert_eq!(
        index.rebind(Arc::clone(&deleted), 6).unwrap_err(),
        IndexError::Exhausted
    );
    let rebound = index.rebind(Arc::clone(&deleted), 7).unwrap();
    let restored = deleted.revise(&[Edit::Add(b)], 1).unwrap();
    let restored_index = rebound.rebind(Arc::clone(&restored), 7).unwrap();
    for mode in [Mode::All, Mode::Demand] {
        let Outcome::Candidate(proof) = index.derive(&q, L, mode) else {
            panic!("expected candidate");
        };
        assert!(verify(&snapshot, &q, &proof, L));
        assert!(!verify(&deleted, &q, &proof, L));
        assert!(matches!(rebound.derive(&q, L, mode), Outcome::Nonderived));
        let Outcome::Candidate(new_proof) = restored_index.derive(&q, L, mode) else {
            panic!("expected restored candidate");
        };
        assert!(verify(&restored, &q, &new_proof, L));
        assert!(!verify(&snapshot, &q, &new_proof, L));
        assert!(matches!(index.derive(&q, L, mode), Outcome::Candidate(_)));
    }
    let mut reordered = rules.clone();
    reordered.swap(0, 1);
    let other = Snapshot::new(0, BTreeSet::from([a.clone()]), reordered);
    assert_eq!(
        index.rebind(other, 100).unwrap_err(),
        IndexError::RulesChanged
    );
    let mut changed = rules;
    changed[0] = Rule::new(atom("b"), vec![a.clone(), q]).unwrap();
    let other = Snapshot::new(0, BTreeSet::from([a]), changed);
    assert_eq!(
        index.rebind(other, 100).unwrap_err(),
        IndexError::RulesChanged
    );
}

#[test]
fn empty_index_and_query_budgets() {
    let q = atom("q");
    let snapshot = Snapshot::new(0, BTreeSet::new(), vec![]);
    let index = PreparedIndex::build(Arc::clone(&snapshot), 0).unwrap();
    assert!(matches!(
        index.derive(&q, L, Mode::All),
        Outcome::Nonderived
    ));
    assert!(matches!(
        index.derive(&q, L, Mode::Demand),
        Outcome::Nonderived
    ));
    let added = snapshot.revise(&[Edit::Add(q.clone())], 1).unwrap();
    let index = index.rebind(added, 0).unwrap();
    for mode in [Mode::All, Mode::Demand] {
        assert!(matches!(
            index.derive(&q, Limits { fuel: 0, nodes: 20 }, mode),
            Outcome::Unknown
        ));
        assert!(matches!(
            index.derive(
                &q,
                Limits {
                    fuel: 100,
                    nodes: 0
                },
                mode
            ),
            Outcome::Unknown
        ));
        let Outcome::Candidate(proof) = index.derive(&q, L, mode) else {
            panic!("expected fact");
        };
        assert!(verify(index.snapshot(), &q, &proof, L));
    }
}
