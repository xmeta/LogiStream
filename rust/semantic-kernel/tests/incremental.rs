use logistream_semantic_kernel::prepared::{CacheError, ClosureCache, IndexError};
use logistream_semantic_kernel::{verify, Atom, Edit, Limits, Outcome, Predicate, Rule, Snapshot};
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
fn alternate_support_cycle_and_stale_proof() {
    let (a, b, c, d) = (atom("a"), atom("b"), atom("c"), atom("d"));
    let rules = vec![
        Rule::new(c.clone(), vec![a.clone(), a.clone()]).unwrap(),
        Rule::new(c.clone(), vec![b.clone()]).unwrap(),
        Rule::new(d.clone(), vec![c.clone()]).unwrap(),
        Rule::new(c.clone(), vec![d.clone()]).unwrap(),
    ];
    let snapshot = Snapshot::new(0, BTreeSet::from([a.clone(), b.clone()]), rules);
    let (cache, _) = ClosureCache::build(Arc::clone(&snapshot), 100, L).unwrap();
    let Outcome::Candidate(old) = cache.derive(&d, L) else {
        panic!("missing initial proof");
    };
    let next = snapshot.revise(&[Edit::Delete(a.clone())], 1).unwrap();
    let (updated, stats) = cache.rebind(Arc::clone(&next), 100, L).unwrap();
    assert_eq!(stats.retained, 1);
    assert_eq!(stats.invalidated, 3);
    assert_eq!(stats.derived, 2);
    let Outcome::Candidate(proof) = updated.derive(&d, L) else {
        panic!("alternative support lost");
    };
    assert!(verify(&next, &d, &proof, L));
    assert!(!verify(&next, &d, &old, L));
    let empty = next.revise(&[Edit::Delete(b)], 1).unwrap();
    let (empty_cache, _) = updated.rebind(Arc::clone(&empty), 100, L).unwrap();
    assert!(matches!(empty_cache.derive(&c, L), Outcome::Nonderived));
    assert!(matches!(empty_cache.derive(&d, L), Outcome::Nonderived));
    let restored = empty.revise(&[Edit::Add(a)], 1).unwrap();
    let (restored_cache, _) = empty_cache.rebind(restored, 100, L).unwrap();
    let Outcome::Candidate(proof) = restored_cache.derive(&d, L) else {
        panic!("restore failed");
    };
    assert!(verify(restored_cache.snapshot(), &d, &proof, L));
    assert!(verify(&snapshot, &d, &old, L));
}

#[test]
fn failed_rebind_is_atomic_and_same_version_is_not_identity() {
    let a = atom("a");
    let b = atom("b");
    let rule = Rule::new(b.clone(), vec![a.clone()]).unwrap();
    let s = Snapshot::new(5, BTreeSet::from([a.clone()]), vec![rule.clone()]);
    let (cache, _) = ClosureCache::build(Arc::clone(&s), 10, L).unwrap();
    let next = Snapshot::new(5, BTreeSet::new(), vec![rule]);
    assert_eq!(
        cache.rebind(Arc::clone(&next), 0, L).unwrap_err(),
        CacheError::Index(IndexError::Exhausted)
    );
    assert_eq!(
        cache
            .rebind(Arc::clone(&next), 10, Limits { fuel: 0, nodes: 20 })
            .unwrap_err(),
        CacheError::Exhausted
    );
    assert_eq!(
        cache
            .rebind(
                Arc::clone(&s),
                10,
                Limits {
                    fuel: 100,
                    nodes: 1
                }
            )
            .unwrap_err(),
        CacheError::Exhausted
    );
    let changed = Snapshot::new(5, BTreeSet::from([a]), vec![]);
    assert_eq!(
        cache.rebind(changed, 10, L).unwrap_err(),
        CacheError::Index(IndexError::RulesChanged)
    );
    let (updated, _) = cache.rebind(next, 10, L).unwrap();
    assert!(matches!(updated.derive(&b, L), Outcome::Nonderived));
    let Outcome::Candidate(proof) = cache.derive(&b, L) else {
        panic!("old cache corrupted");
    };
    assert!(verify(&s, &b, &proof, L));
    assert!(!verify(updated.snapshot(), &b, &proof, L));
}
