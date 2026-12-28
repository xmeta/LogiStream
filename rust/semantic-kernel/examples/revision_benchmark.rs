//! End-to-end revision workload: no timing thresholds or mode selection.
use logistream_semantic_kernel::prepared::{
    verify_view, BorrowedOutcome, ClosureCache, PreparedIndex, UpdateStats,
};
use logistream_semantic_kernel::{
    verify, Atom, Edit, Limits, Mode, Outcome, Predicate, Rule, Snapshot,
};
use std::collections::BTreeSet;
use std::hint::black_box;
use std::sync::Arc;
use std::time::Instant;

const L: Limits = Limits {
    fuel: 10_000_000,
    nodes: 4096,
};
const UPDATES: usize = 12;

fn atom(prefix: &str, i: usize) -> Atom {
    Atom::new(Predicate::Likes, &format!("{prefix}{i}"), "target").unwrap()
}

enum Engine {
    Prepared(PreparedIndex, Mode),
    Closure(ClosureCache, bool),
}

impl Engine {
    fn build(mode: &str, snapshot: Arc<Snapshot>) -> Self {
        match mode {
            "prepared_all" => {
                Self::Prepared(PreparedIndex::build(snapshot, L.fuel).unwrap(), Mode::All)
            }
            "prepared_demand" => Self::Prepared(
                PreparedIndex::build(snapshot, L.fuel).unwrap(),
                Mode::Demand,
            ),
            "rebuild" | "incremental" => Self::Closure(
                ClosureCache::build(snapshot, L.fuel, L).unwrap().0,
                mode == "incremental",
            ),
            _ => panic!("unknown mode"),
        }
    }

    fn snapshot(&self) -> &Arc<Snapshot> {
        match self {
            Self::Prepared(index, _) => index.snapshot(),
            Self::Closure(cache, _) => cache.snapshot(),
        }
    }

    fn update(&self, snapshot: Arc<Snapshot>) -> (Self, UpdateStats) {
        match self {
            Self::Prepared(index, mode) => (
                Self::Prepared(index.rebind(snapshot, L.fuel).unwrap(), *mode),
                UpdateStats::default(),
            ),
            Self::Closure(cache, reuse) => {
                let (next, stats) = if *reuse {
                    cache.rebind(snapshot, L.fuel, L).unwrap()
                } else {
                    ClosureCache::build(snapshot, L.fuel, L).unwrap()
                };
                (Self::Closure(next, *reuse), stats)
            }
        }
    }

    fn derive(&self, q: &Atom) -> Outcome {
        match self {
            Self::Prepared(index, mode) => index.derive(q, L, *mode),
            Self::Closure(cache, _) => cache.derive(q, L),
        }
    }
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    assert_eq!(args.len(), 4, "mode local|global queries_per_revision");
    let mode = &args[1];
    let local = match args[2].as_str() {
        "local" => true,
        "global" => false,
        _ => panic!("unknown update"),
    };
    let queries: usize = args[3].parse().unwrap();
    assert!(matches!(queries, 1 | 16));
    // Explicit opt-in; the existing four modes and Python runner stay owned.
    // This immediate-use pilot does not retain proofs or serialize them.
    let (engine_mode, borrowed) = match mode.as_str() {
        "incremental_view" => ("incremental", true),
        "rebuild_view" => ("rebuild", true),
        _ => (mode.as_str(), false),
    };
    let start = Instant::now();
    let mut facts = BTreeSet::from([atom("chain", 0)]);
    let mut rules = Vec::new();
    for i in 0..256 {
        let seed = atom("seed", i);
        facts.insert(seed.clone());
        rules.push(Rule::new(atom("noise", i), vec![seed]).unwrap());
    }
    for i in 0..128 {
        rules.push(Rule::new(atom("chain", i + 1), vec![atom("chain", i)]).unwrap());
    }
    let changed = if local {
        atom("seed", 0)
    } else {
        atom("chain", 0)
    };
    let targets = [atom("chain", 128), atom("noise", 0), atom("absent", 0)];
    let mut engine = Engine::build(engine_mode, Snapshot::new(0, facts, rules));
    let setup_ns = start.elapsed().as_nanos();
    let (mut update_ns, mut infer_ns, mut verify_ns, mut drop_ns) = (0, 0, 0, 0);
    let (mut retained, mut invalidated, mut rule_visits, mut proof_nodes, mut positives) =
        (0, 0, 0, 0, 0);
    for step in 0..UPDATES {
        let start = Instant::now();
        let present = step % 2 == 1;
        let edit = if present {
            Edit::Add(changed.clone())
        } else {
            Edit::Delete(changed.clone())
        };
        let snapshot = engine.snapshot().revise(&[edit], 1).unwrap();
        let (next, stats) = engine.update(snapshot);
        engine = next;
        update_ns += start.elapsed().as_nanos();
        retained += stats.retained;
        invalidated += stats.invalidated;
        rule_visits += stats.rule_visits;
        if borrowed {
            // Select outside the timed owned-query loop. Both view modes use
            // the exact same cache build/update path as their owned controls.
            let Engine::Closure(cache, _) = &engine else {
                unreachable!("borrowed mode requires a closure cache");
            };
            for j in 0..queries {
                let i = j % targets.len();
                let expected = match i {
                    0 => local || present,
                    1 => !local || present,
                    _ => false,
                };
                let q = &targets[i];
                let start = Instant::now();
                let result = cache.derive_view(black_box(q), L);
                infer_ns += start.elapsed().as_nanos();
                match result {
                    BorrowedOutcome::Candidate(proof) => {
                        let start = Instant::now();
                        assert!(expected);
                        assert!(verify_view(cache.snapshot(), q, &proof, L));
                        verify_ns += start.elapsed().as_nanos();
                        positives += 1;
                        proof_nodes += proof.steps().len();
                        let start = Instant::now();
                        {
                            // Release the temporary descriptor before the next
                            // query or revision; no owned proof is materialized.
                            let _view = proof;
                        }
                        drop_ns += start.elapsed().as_nanos();
                    }
                    BorrowedOutcome::Nonderived => assert!(!expected),
                    BorrowedOutcome::Unknown => panic!("unexpected budget exhaustion"),
                }
            }
            continue;
        }
        for j in 0..queries {
            let i = j % targets.len();
            let expected = match i {
                0 => local || present,
                1 => !local || present,
                _ => false,
            };
            let q = &targets[i];
            let start = Instant::now();
            let result = engine.derive(black_box(q));
            infer_ns += start.elapsed().as_nanos();
            match result {
                Outcome::Candidate(proof) => {
                    let start = Instant::now();
                    assert!(expected);
                    assert!(verify(engine.snapshot(), q, &proof, L));
                    verify_ns += start.elapsed().as_nanos();
                    positives += 1;
                    proof_nodes += proof.steps.len();
                    let start = Instant::now();
                    drop(proof);
                    drop_ns += start.elapsed().as_nanos();
                }
                Outcome::Nonderived => assert!(!expected),
                Outcome::Unknown => panic!("unexpected budget exhaustion"),
            }
        }
    }
    let start = Instant::now();
    drop(engine);
    let teardown_ns = start.elapsed().as_nanos();
    println!(
        "{setup_ns}\t{update_ns}\t{infer_ns}\t{verify_ns}\t{drop_ns}\t{teardown_ns}\t{positives}\t{proof_nodes}\t{retained}\t{invalidated}\t{rule_visits}"
    );
}
