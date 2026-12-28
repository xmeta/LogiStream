use logistream_semantic_kernel::prepared::{
    verify_view, BorrowedOutcome, CacheError, ClosureCache, IndexError,
};
use logistream_semantic_kernel::{
    verify, Atom, Edit, Limits, Outcome, Predicate, Rule, Snapshot, Step,
};
use std::collections::BTreeSet;
use std::sync::Arc;

const FULL: Limits = Limits {
    fuel: 10_000_000,
    nodes: 4096,
};

fn atom(name: &str) -> Atom {
    Atom::new(Predicate::Likes, name, "target").unwrap()
}

fn numbered(prefix: &str, i: usize) -> Atom {
    atom(&format!("{prefix}{i}"))
}

fn ref_count(steps: &[Step]) -> usize {
    steps
        .iter()
        .map(|step| match step {
            Step::Fact(_) => 0,
            Step::Rule { premises, .. } => premises.len(),
        })
        .sum()
}

fn compare(
    cache: &ClosureCache,
    query: &Atom,
    derive_limits: Limits,
    verify_limits: Limits,
) -> Option<(usize, usize)> {
    match (
        cache.derive(query, derive_limits),
        cache.derive_view(query, derive_limits),
    ) {
        (Outcome::Candidate(owned), BorrowedOutcome::Candidate(view)) => {
            assert!(std::ptr::eq(view.snapshot(), cache.snapshot().as_ref()));
            assert_eq!(view.snapshot(), owned.snapshot.as_ref());
            assert_eq!(view.steps(), owned.steps.as_slice());
            assert_eq!(
                verify(cache.snapshot(), query, &owned, verify_limits),
                verify_view(cache.snapshot(), query, &view, verify_limits)
            );
            Some((view.steps().len(), ref_count(view.steps())))
        }
        (Outcome::Nonderived, BorrowedOutcome::Nonderived)
        | (Outcome::Unknown, BorrowedOutcome::Unknown) => None,
        (owned, borrowed) => panic!("different results: {owned:?}, {borrowed:?}"),
    }
}

#[test]
fn all_small_budget_boundaries_and_full_prefix() {
    let (a, b, c, d, e, f, g) = (
        atom("a"),
        atom("b"),
        atom("c"),
        atom("d"),
        atom("e"),
        atom("f"),
        atom("g"),
    );
    let rules = vec![
        Rule::new(c.clone(), vec![a.clone(), a.clone()]).unwrap(),
        Rule::new(c.clone(), vec![b.clone()]).unwrap(),
        Rule::new(d.clone(), vec![c.clone()]).unwrap(),
        Rule::new(c.clone(), vec![d.clone()]).unwrap(),
        Rule::new(f.clone(), vec![e.clone()]).unwrap(),
    ];
    let facts = BTreeSet::from([a.clone(), b.clone(), e.clone()]);
    let reordered = Snapshot::new(0, facts.clone(), rules.iter().rev().cloned().collect());
    let initial = Snapshot::new(0, facts, rules);
    let (mut cache, _) = ClosureCache::build(initial, FULL.fuel, FULL).unwrap();
    assert_eq!(
        cache.rebind(reordered, FULL.fuel, FULL).unwrap_err(),
        CacheError::Index(IndexError::RulesChanged)
    );
    assert!(compare(&cache, &d, FULL, FULL).is_some());
    for revision in 0..=5 {
        for q in [&a, &b, &c, &d, &e, &f, &g] {
            if let Some((n, r)) = compare(&cache, q, FULL, FULL) {
                let need = 1 + n + r;
                for fuel in 0..=need + 1 {
                    for nodes in 0..=n + 1 {
                        let limits = Limits { fuel, nodes };
                        let got = compare(&cache, q, limits, FULL);
                        if fuel >= need && nodes >= n {
                            assert_eq!(got, Some((n, r)));
                            assert!(matches!(
                                cache.derive_view(q, limits),
                                BorrowedOutcome::Candidate(_)
                            ));
                        } else {
                            assert!(got.is_none());
                            assert!(matches!(
                                cache.derive_view(q, limits),
                                BorrowedOutcome::Unknown
                            ));
                        }
                    }
                }
                let Outcome::Candidate(owned) = cache.derive(q, FULL) else {
                    panic!("missing owned prefix");
                };
                let BorrowedOutcome::Candidate(view) = cache.derive_view(q, FULL) else {
                    panic!("missing borrowed prefix");
                };
                for fuel in 0..=n + r + 1 {
                    for nodes in 0..=n + 1 {
                        let limits = Limits { fuel, nodes };
                        let expected = fuel >= n + r && nodes >= n;
                        assert_eq!(verify(cache.snapshot(), q, &owned, limits), expected);
                        assert_eq!(verify_view(cache.snapshot(), q, &view, limits), expected);
                    }
                }
                assert!(!verify_view(cache.snapshot(), &g, &view, FULL));
            } else {
                for nodes in [0, 1, FULL.nodes] {
                    assert!(matches!(
                        cache.derive_view(q, Limits { fuel: 0, nodes }),
                        BorrowedOutcome::Unknown
                    ));
                    let limits = Limits { fuel: 1, nodes };
                    assert!(matches!(
                        cache.derive_view(q, limits),
                        BorrowedOutcome::Nonderived
                    ));
                    assert!(matches!(cache.derive(q, limits), Outcome::Nonderived));
                }
            }
        }
        if revision == 5 {
            break;
        }
        let edit = match revision {
            0 => Edit::Delete(a.clone()),
            1 => Edit::Delete(b.clone()),
            2 => Edit::Add(a.clone()),
            3 => Edit::Delete(e.clone()),
            _ => Edit::Add(e.clone()),
        };
        let next = cache.snapshot().revise(&[edit], 1).unwrap();
        cache = cache.rebind(next, FULL.fuel, FULL).unwrap().0;
        if revision == 1 {
            // Neither member of the cycle has any remaining root support.
            assert!(matches!(
                cache.derive_view(&c, FULL),
                BorrowedOutcome::Nonderived
            ));
            assert!(matches!(
                cache.derive_view(&d, FULL),
                BorrowedOutcome::Nonderived
            ));
        }
    }
}

#[test]
fn structural_binding_old_cache_and_rebind_failures() {
    let (a, b) = (atom("a"), atom("b"));
    let rule = Rule::new(b.clone(), vec![a.clone()]).unwrap();
    let facts = BTreeSet::from([a.clone()]);
    let s = Snapshot::new(5, facts.clone(), vec![rule.clone()]);
    let (cache, _) = ClosureCache::build(Arc::clone(&s), FULL.fuel, FULL).unwrap();
    let Outcome::Candidate(owned) = cache.derive(&b, FULL) else {
        panic!("missing owned proof");
    };
    let BorrowedOutcome::Candidate(view) = cache.derive_view(&b, FULL) else {
        panic!("missing view");
    };
    // Structural equality, not pointer identity, is the old verifier contract.
    let equal = Snapshot::new(5, facts, vec![rule.clone()]);
    assert!(!Arc::ptr_eq(&s, &equal));
    assert!(verify(&equal, &b, &owned, FULL));
    assert!(verify_view(&equal, &b, &view, FULL));
    let same_version_different = Snapshot::new(5, BTreeSet::new(), vec![rule]);
    assert!(!verify(&same_version_different, &b, &owned, FULL));
    assert!(!verify_view(&same_version_different, &b, &view, FULL));
    assert_eq!(view.steps(), owned.steps.as_slice());

    let removed = s.revise(&[Edit::Delete(a.clone())], 1).unwrap();
    assert_eq!(
        cache.rebind(Arc::clone(&removed), 0, FULL).unwrap_err(),
        CacheError::Index(IndexError::Exhausted)
    );
    assert_eq!(
        cache
            .rebind(
                Arc::clone(&removed),
                FULL.fuel,
                Limits {
                    fuel: 0,
                    nodes: FULL.nodes,
                },
            )
            .unwrap_err(),
        CacheError::Exhausted
    );
    assert_eq!(
        cache
            .rebind(
                Arc::clone(&s),
                FULL.fuel,
                Limits {
                    fuel: FULL.fuel,
                    nodes: 1,
                },
            )
            .unwrap_err(),
        CacheError::Exhausted
    );
    let changed_rules = Snapshot::new(5, BTreeSet::from([a.clone()]), vec![]);
    assert_eq!(
        cache.rebind(changed_rules, FULL.fuel, FULL).unwrap_err(),
        CacheError::Index(IndexError::RulesChanged)
    );
    let changed_body = Snapshot::new(
        5,
        BTreeSet::from([a.clone()]),
        vec![Rule::new(b.clone(), vec![b.clone()]).unwrap()],
    );
    assert_eq!(
        cache.rebind(changed_body, FULL.fuel, FULL).unwrap_err(),
        CacheError::Index(IndexError::RulesChanged)
    );
    let (next, _) = cache.rebind(removed, FULL.fuel, FULL).unwrap();
    assert!(matches!(
        next.derive_view(&b, FULL),
        BorrowedOutcome::Nonderived
    ));
    assert!(verify_view(cache.snapshot(), &b, &view, FULL));
    assert!(!verify_view(next.snapshot(), &b, &view, FULL));

    let restored = next.snapshot().revise(&[Edit::Add(a)], 1).unwrap();
    let (rebuilt, _) = next.rebind(restored, FULL.fuel, FULL).unwrap();
    // Version changed even though fact/rule contents reverted (ABA).
    assert!(!verify_view(rebuilt.snapshot(), &b, &view, FULL));
    let BorrowedOutcome::Candidate(fresh) = rebuilt.derive_view(&b, FULL) else {
        panic!("missing restored proof");
    };
    assert!(verify_view(rebuilt.snapshot(), &b, &fresh, FULL));
    assert!(verify_view(cache.snapshot(), &b, &view, FULL));
    assert_eq!(view.steps(), owned.steps.as_slice());

    {
        // The complete cache can retain different valid witness prefixes for
        // equal final snapshots. The view must not canonicalize or rederive.
        let (a, z, q) = (atom("a"), atom("z"), atom("q"));
        let rules = vec![Rule::new(q.clone(), vec![a.clone()]).unwrap()];
        let history = |first: &Atom, added: &Atom, rules: &[Rule]| {
            let facts = BTreeSet::from([(*first).clone()]);
            let initial = Snapshot::new(0, facts, rules.to_vec());
            let (cache, _) = ClosureCache::build(initial, FULL.fuel, FULL).unwrap();
            let final_snapshot = cache
                .snapshot()
                .revise(&[Edit::Add((*added).clone())], 1)
                .unwrap();
            cache.rebind(final_snapshot, FULL.fuel, FULL).unwrap().0
        };
        let a_first = history(&a, &z, &rules);
        let z_first = history(&z, &a, &rules);
        let facts = BTreeSet::from([a.clone(), z.clone()]);
        let final_snapshot = Snapshot::new(1, facts, rules);
        let (fresh, _) = ClosureCache::build(Arc::clone(&final_snapshot), FULL.fuel, FULL).unwrap();
        assert_eq!(a_first.snapshot(), fresh.snapshot());
        assert_eq!(z_first.snapshot(), fresh.snapshot());
        assert!(!Arc::ptr_eq(a_first.snapshot(), z_first.snapshot()));
        let prefixes = [
            vec![
                Step::Fact(a.clone()),
                Step::Rule {
                    atom: q.clone(),
                    rule: 0,
                    premises: vec![0],
                },
            ],
            vec![
                Step::Fact(z.clone()),
                Step::Fact(a.clone()),
                Step::Rule {
                    atom: q.clone(),
                    rule: 0,
                    premises: vec![1],
                },
            ],
            vec![
                Step::Fact(a.clone()),
                Step::Fact(z.clone()),
                Step::Rule {
                    atom: q.clone(),
                    rule: 0,
                    premises: vec![0],
                },
            ],
        ];
        let caps = [
            (Limits { fuel: 5, nodes: 2 }, [true, false, false]),
            (Limits { fuel: 4, nodes: 3 }, [true, false, false]),
            (Limits { fuel: 5, nodes: 3 }, [true, true, true]),
        ];
        for (i, (cache, prefix)) in [&a_first, &z_first, &fresh]
            .into_iter()
            .zip(&prefixes)
            .enumerate()
        {
            assert_eq!(
                (prefix.len(), ref_count(prefix)),
                [(2, 1), (3, 1), (3, 1)][i]
            );
            for (limits, succeeds) in caps {
                match (cache.derive(&q, limits), cache.derive_view(&q, limits)) {
                    (Outcome::Candidate(owned), BorrowedOutcome::Candidate(view)) => {
                        assert!(succeeds[i]);
                        assert_eq!(owned.steps.as_slice(), prefix.as_slice());
                        assert_eq!(view.steps(), prefix.as_slice());
                        assert!(verify(&final_snapshot, &q, &owned, limits));
                        assert!(verify_view(&final_snapshot, &q, &view, limits));
                    }
                    (Outcome::Unknown, BorrowedOutcome::Unknown) => assert!(!succeeds[i]),
                    (owned, borrowed) => panic!("different results: {owned:?}, {borrowed:?}"),
                }
            }
        }

        // The same final facts can also retain different original rule IDs.
        // Both alternatives verify; the view preserves each cache's witness.
        let b = atom("b");
        let alternate = vec![
            Rule::new(q.clone(), vec![a.clone()]).unwrap(),
            Rule::new(q.clone(), vec![b.clone()]).unwrap(),
        ];
        let from_a = history(&a, &b, &alternate);
        let from_b = history(&b, &a, &alternate);
        let facts = BTreeSet::from([a.clone(), b.clone()]);
        let final_alternate = Snapshot::new(1, facts, alternate);
        assert_eq!(from_a.snapshot().as_ref(), final_alternate.as_ref());
        assert_eq!(from_b.snapshot().as_ref(), final_alternate.as_ref());
        for (rule, (cache, fact)) in [(&from_a, a), (&from_b, b)].into_iter().enumerate() {
            let expected = [
                Step::Fact(fact),
                Step::Rule {
                    atom: q.clone(),
                    rule,
                    premises: vec![0],
                },
            ];
            let Outcome::Candidate(owned) = cache.derive(&q, FULL) else {
                panic!("missing alternative owned proof");
            };
            let BorrowedOutcome::Candidate(view) = cache.derive_view(&q, FULL) else {
                panic!("missing alternative view");
            };
            assert_eq!(owned.steps.as_slice(), expected.as_slice());
            assert_eq!(view.steps(), expected.as_slice());
            assert!(verify(&final_alternate, &q, &owned, FULL));
            assert!(verify_view(&final_alternate, &q, &view, FULL));
        }
    }
}

#[test]
fn revision_benchmark_fixture_all_existing_query_counts() {
    for local in [true, false] {
        for reuse in [true, false] {
            for queries in [1, 16] {
                let mut facts = BTreeSet::from([numbered("chain", 0)]);
                let mut rules = Vec::new();
                for i in 0..256 {
                    let seed = numbered("seed", i);
                    facts.insert(seed.clone());
                    rules.push(Rule::new(numbered("noise", i), vec![seed]).unwrap());
                }
                for i in 0..128 {
                    rules.push(
                        Rule::new(numbered("chain", i + 1), vec![numbered("chain", i)]).unwrap(),
                    );
                }
                let changed = if local {
                    numbered("seed", 0)
                } else {
                    numbered("chain", 0)
                };
                let targets = [
                    numbered("chain", 128),
                    numbered("noise", 0),
                    numbered("absent", 0),
                ];
                let stable = numbered("seed", 1);
                let (mut cache, _) =
                    ClosureCache::build(Snapshot::new(0, facts, rules), FULL.fuel, FULL).unwrap();
                for step in 0..12 {
                    let present = step % 2 == 1;
                    let edit = if present {
                        Edit::Add(changed.clone())
                    } else {
                        Edit::Delete(changed.clone())
                    };
                    let next = {
                        let BorrowedOutcome::Candidate(old_view) = cache.derive_view(&stable, FULL)
                        else {
                            panic!("missing old stable fact");
                        };
                        let snapshot = cache.snapshot().revise(&[edit], 1).unwrap();
                        let (next, _) = if reuse {
                            cache.rebind(snapshot, FULL.fuel, FULL).unwrap()
                        } else {
                            ClosureCache::build(snapshot, FULL.fuel, FULL).unwrap()
                        };
                        assert!(verify_view(cache.snapshot(), &stable, &old_view, FULL));
                        assert!(!verify_view(next.snapshot(), &stable, &old_view, FULL));
                        next
                    };
                    // The old owner is replaceable only after its scoped
                    // borrowed proof is no longer used.
                    cache = next;
                    for j in 0..queries {
                        let i = j % targets.len();
                        let expected = match i {
                            0 => local || present,
                            1 => !local || present,
                            _ => false,
                        };
                        let q = &targets[i];
                        let got = compare(&cache, q, FULL, FULL);
                        if expected {
                            let (n, r) = got.expect("missing full prefix");
                            let limits = Limits {
                                fuel: 1 + n + r,
                                nodes: n,
                            };
                            assert_eq!(compare(&cache, q, limits, FULL), Some((n, r)));
                            assert!(matches!(
                                cache.derive_view(
                                    q,
                                    Limits {
                                        fuel: n + r,
                                        nodes: n,
                                    }
                                ),
                                BorrowedOutcome::Unknown
                            ));
                            let BorrowedOutcome::Candidate(view) = cache.derive_view(q, limits)
                            else {
                                panic!("missing exact-budget prefix");
                            };
                            assert!(verify_view(cache.snapshot(), q, &view, FULL));
                        } else {
                            assert!(got.is_none());
                            assert!(matches!(
                                cache.derive_view(q, FULL),
                                BorrowedOutcome::Nonderived
                            ));
                        }
                    }
                }
            }
        }
    }
}

#[test]
fn owned_wire_materialization_is_not_a_borrowed_wire_shortcut() {
    use logistream_semantic_kernel::wire::{encode, WireLimits};

    let (a, b) = (atom("a"), atom("b"));
    let snapshot = Snapshot::new(
        1,
        BTreeSet::from([a.clone()]),
        vec![Rule::new(b.clone(), vec![a.clone(), a]).unwrap()],
    );
    let (cache, _) = ClosureCache::build(snapshot, FULL.fuel, FULL).unwrap();
    let Outcome::Candidate(owned) = cache.derive(&b, FULL) else {
        panic!("missing owned proof");
    };
    let BorrowedOutcome::Candidate(view) = cache.derive_view(&b, FULL) else {
        panic!("missing view");
    };
    // A consumer requiring wire must materialize the entire original prefix.
    // The pilot deliberately supplies no materialization or serialization API.
    let materialized = logistream_semantic_kernel::Proof {
        snapshot: Arc::clone(cache.snapshot()),
        steps: view.steps().to_vec(),
    };
    let limits = WireLimits {
        bytes: 4096,
        nodes: 10,
        references: 10,
        fuel: 100,
    };
    let expected = encode(cache.snapshot(), &b, &owned, limits).unwrap();
    assert_eq!(
        encode(cache.snapshot(), &b, &materialized, limits).unwrap(),
        expected
    );
    for bytes in [expected.len() - 1, expected.len(), expected.len() + 1] {
        let boundary = WireLimits { bytes, ..limits };
        assert_eq!(
            encode(cache.snapshot(), &b, &owned, boundary),
            encode(cache.snapshot(), &b, &materialized, boundary)
        );
    }
}
