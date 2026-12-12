//! Independent truth-assignment oracle, not a second forward-chaining algorithm.
use logistream_semantic_kernel::bounded;
use logistream_semantic_kernel::prepared::{ClosureCache, PreparedIndex};
use logistream_semantic_kernel::{
    derive, derive_indexed, verify, Atom, Edit, Limits, Mode, Outcome, Predicate, Rule, Snapshot,
};
use std::collections::BTreeSet;
use std::sync::Arc;

const N: usize = 8;
const SYSTEMS: usize = 1024;
const FULL: Limits = Limits {
    fuel: 100_000,
    nodes: N,
};

struct Rng(u64);

impl Rng {
    fn next(&mut self, n: usize) -> usize {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 % n as u64) as usize
    }
}

fn atom(i: usize) -> Atom {
    let predicate = [
        Predicate::Ancestor,
        Predicate::Likes,
        Predicate::Parent,
        Predicate::Prami,
    ][i / 2];
    Atom::new(predicate, if i % 2 == 0 { "a" } else { "b" }, "target").unwrap()
}

fn bit(i: usize) -> u16 {
    1 << i
}

fn model_intersection(facts: u16, rules: &[(usize, Vec<usize>)]) -> u16 {
    let all = (1 << N) - 1;
    let mut intersection = all;
    let mut count = 0;
    for assignment in 0..=all {
        if assignment & facts != facts {
            continue;
        }
        if rules.iter().all(|(head, body)| {
            body.iter().any(|i| assignment & bit(*i) == 0) || assignment & bit(*head) != 0
        }) {
            intersection &= assignment;
            count += 1;
        }
    }
    assert!(count > 0, "positive Horn always has the all-true model");
    intersection
}

#[test]
fn general_horn_six_modes_against_model_intersection() {
    let mut rng = Rng(20261212);
    let mut counts = [[0_usize; 3]; 6];
    for case in 0..SYSTEMS {
        let fact_mask = rng.next(1 << N) as u16;
        let rule_count = rng.next(25);
        let mut raw = Vec::new();
        for _ in 0..rule_count {
            let head = rng.next(N);
            let arity = 1 + rng.next(4);
            let body = (0..arity).map(|_| rng.next(N)).collect();
            raw.push((head, body));
        }
        let expected = model_intersection(fact_mask, &raw);
        let facts = (0..N)
            .filter(|i| fact_mask & bit(*i) != 0)
            .map(atom)
            .collect::<BTreeSet<_>>();
        let rules = raw
            .iter()
            .map(|(head, body)| {
                Rule::new(atom(*head), body.iter().copied().map(atom).collect()).unwrap()
            })
            .collect();
        let snapshot = Snapshot::new(case as u64, facts, rules);
        let prepared = PreparedIndex::build(Arc::clone(&snapshot), FULL.fuel).unwrap();
        for i in 0..N {
            let query = atom(i);
            let entailed = expected & bit(i) != 0;
            let limited = Limits {
                fuel: rng.next(80),
                nodes: rng.next(N + 1),
            };
            let ref_cap = rng.next(4 * N + 1);
            let mut nodes = [None; N];
            let mut refs = [0; 4 * N];
            for (limits, references, complete) in [(FULL, 4 * N, true), (limited, ref_cap, false)] {
                for (mode, outcome) in [
                    derive(&snapshot, &query, limits),
                    derive_indexed(&snapshot, &query, limits, Mode::All),
                    derive_indexed(&snapshot, &query, limits, Mode::Demand),
                    prepared.derive(&query, limits, Mode::All),
                    prepared.derive(&query, limits, Mode::Demand),
                ]
                .into_iter()
                .enumerate()
                {
                    let status = match outcome {
                        Outcome::Candidate(proof) => {
                            assert!(entailed, "false positive: {case}/{i}/{mode}");
                            assert!(verify(&snapshot, &query, &proof, FULL));
                            0
                        }
                        Outcome::Nonderived => {
                            assert!(!entailed, "false nonderived: {case}/{i}/{mode}");
                            1
                        }
                        Outcome::Unknown => {
                            assert!(!complete, "unexpected exhaustion: {case}/{i}/{mode}");
                            2
                        }
                    };
                    counts[mode][status] += 1;
                }
                let status = match bounded::derive(
                    &snapshot,
                    &query,
                    &mut nodes[..limits.nodes],
                    &mut refs[..references],
                    limits.fuel,
                ) {
                    bounded::Outcome::Candidate(proof) => {
                        assert!(entailed, "false positive: {case}/{i}/bounded");
                        assert!(bounded::verify(&snapshot, &query, &proof, FULL.fuel));
                        0
                    }
                    bounded::Outcome::Nonderived => {
                        assert!(!entailed, "false nonderived: {case}/{i}/bounded");
                        1
                    }
                    bounded::Outcome::Unknown(_) => {
                        assert!(!complete, "unexpected exhaustion: {case}/{i}/bounded");
                        2
                    }
                };
                counts[5][status] += 1;
            }
        }
    }
    for row in counts {
        assert_eq!(row.iter().sum::<usize>(), SYSTEMS * N * 2);
        assert!(row.iter().all(|count| *count > 0));
    }
    println!(
        "GENERAL_HORN seed=20261212 systems={SYSTEMS} queries={} evaluations={} counts={counts:?}",
        SYSTEMS * N,
        SYSTEMS * N * 12
    );
}

#[test]
fn incremental_revisions_against_model_intersection() {
    let mut rng = Rng(20261213);
    let mut queries = 0;
    let mut retained = 0;
    let mut invalidated = 0;
    for case in 0..256 {
        let mut mask = rng.next(1 << N) as u16;
        let mut raw = Vec::new();
        for _ in 0..rng.next(25) {
            let head = rng.next(N);
            let arity = 1 + rng.next(4);
            raw.push((head, (0..arity).map(|_| rng.next(N)).collect::<Vec<_>>()));
        }
        let facts = (0..N).filter(|i| mask & bit(*i) != 0).map(atom).collect();
        let rules = raw
            .iter()
            .map(|(head, body)| {
                Rule::new(atom(*head), body.iter().copied().map(atom).collect()).unwrap()
            })
            .collect();
        let snapshot = Snapshot::new(case, facts, rules);
        let (mut cache, _) = ClosureCache::build(snapshot, FULL.fuel, FULL).unwrap();
        for revision in 0..=16 {
            let expected = model_intersection(mask, &raw);
            for i in 0..N {
                let query = atom(i);
                let entailed = expected & bit(i) != 0;
                match cache.derive(&query, FULL) {
                    Outcome::Candidate(proof) => {
                        assert!(entailed);
                        assert!(verify(cache.snapshot(), &query, &proof, FULL));
                    }
                    Outcome::Nonderived => assert!(!entailed),
                    Outcome::Unknown => panic!("complete cache exhausted"),
                }
                assert!(matches!(
                    cache.derive(&query, Limits { fuel: 0, nodes: N }),
                    Outcome::Unknown
                ));
                queries += 1;
            }
            if revision == 16 {
                break;
            }
            let i = rng.next(N);
            let edit = if mask & bit(i) != 0 {
                Edit::Delete(atom(i))
            } else {
                Edit::Add(atom(i))
            };
            mask ^= bit(i);
            let next = cache.snapshot().revise(&[edit], 1).unwrap();
            let (updated, stats) = cache.rebind(next, FULL.fuel, FULL).unwrap();
            retained += stats.retained;
            invalidated += stats.invalidated;
            cache = updated;
        }
    }
    assert_eq!(queries, 256 * 17 * N);
    assert!(retained > 0 && invalidated > 0);
    println!("INCREMENTAL_HORN systems=256 revisions=4096 queries={queries} retained={retained} invalidated={invalidated}");
}

#[test]
fn incremental_arbitrary_fact_sets_same_version() {
    let mut rng = Rng(20261214);
    let mut queries = 0;
    for case in 0..128 {
        let mut raw = Vec::new();
        for _ in 0..rng.next(25) {
            let head = rng.next(N);
            let arity = 1 + rng.next(4);
            raw.push((head, (0..arity).map(|_| rng.next(N)).collect::<Vec<_>>()));
        }
        let rules: Vec<_> = raw
            .iter()
            .map(|(head, body)| {
                Rule::new(atom(*head), body.iter().copied().map(atom).collect()).unwrap()
            })
            .collect();
        let snapshot = |mask| {
            let facts = (0..N).filter(|i| mask & bit(*i) != 0).map(atom).collect();
            Snapshot::new(case, facts, rules.clone())
        };
        let (mut cache, _) = ClosureCache::build(snapshot(0), FULL.fuel, FULL).unwrap();
        for _ in 0..16 {
            let mask = rng.next(1 << N) as u16;
            let next = snapshot(mask);
            let (updated, _) = cache.rebind(next, FULL.fuel, FULL).unwrap();
            let expected = model_intersection(mask, &raw);
            for i in 0..N {
                let query = atom(i);
                match updated.derive(&query, FULL) {
                    Outcome::Candidate(proof) => {
                        assert_ne!(expected & bit(i), 0);
                        assert!(verify(updated.snapshot(), &query, &proof, FULL));
                    }
                    Outcome::Nonderived => assert_eq!(expected & bit(i), 0),
                    Outcome::Unknown => panic!("unexpected exhaustion"),
                }
                queries += 1;
            }
            cache = updated;
        }
    }
    assert_eq!(queries, 16384);
    println!("MULTIFACT_REBIND systems=128 rebinds=2048 queries={queries}");
}
