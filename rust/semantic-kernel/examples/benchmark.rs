//! Equal-workload pilot, release build; no default selection or performance gate.
use logistream_semantic_kernel::bounded;
use logistream_semantic_kernel::prepared::PreparedIndex;
use logistream_semantic_kernel::{
    derive, derive_indexed, verify, Atom, Limits, Mode, Outcome, Predicate, Rule, Snapshot,
};
use std::collections::BTreeSet;
use std::hint::black_box;
use std::sync::Arc;
use std::time::Instant;

fn atom(prefix: &str, n: usize) -> Atom {
    Atom::new(Predicate::Likes, &format!("{prefix}{n}"), "target").unwrap()
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    assert_eq!(args.len(), 6, "mode chain distractors hit|miss repeats");
    let mode = args[1].as_str();
    let n: usize = args[2].parse().unwrap();
    let noise: usize = args[3].parse().unwrap();
    let hit = match args[4].as_str() {
        "hit" => true,
        "miss" => false,
        _ => panic!("invalid query kind"),
    };
    let repeats: usize = args[5].parse().unwrap();
    assert!(n > 0 && n <= 1024 && noise <= 8192 && repeats > 0 && repeats <= 1000);
    let setup = Instant::now();
    let mut facts = BTreeSet::from([atom("chain", 0)]);
    let mut rules = Vec::new();
    // Distractors first. All are reachable but irrelevant to the chain query.
    for i in 0..noise {
        let seed = atom("seed", i);
        facts.insert(seed.clone());
        rules.push(Rule::new(atom("noise", i), vec![seed]).unwrap());
    }
    for i in 0..n {
        rules.push(Rule::new(atom("chain", i + 1), vec![atom("chain", i)]).unwrap());
    }
    let node_cap = facts.len() + rules.len();
    let ref_cap = rules.len();
    let s = Snapshot::new(0, facts, rules);
    let q = if hit {
        atom("chain", n)
    } else {
        atom("absent", 0)
    };
    let mut nodes = Vec::new();
    let mut refs = Vec::new();
    if mode == "bounded" {
        nodes.resize(node_cap, None);
        refs.resize(ref_cap, 0);
    }
    let scratch = bounded::workspace_bytes(nodes.len(), refs.len()).unwrap();
    let prepared = if matches!(mode, "prepared_all" | "prepared_demand") {
        Some(PreparedIndex::build(Arc::clone(&s), 1_000_000_000).unwrap())
    } else {
        None
    };
    let setup_ns = setup.elapsed().as_nanos();
    let limits = Limits {
        fuel: 1_000_000_000,
        nodes: node_cap,
    };
    let mut infer_ns = 0_u128;
    let mut verify_ns = 0_u128;
    let mut drop_ns = 0_u128;
    let mut proof_nodes = 0;
    for _ in 0..repeats {
        let start = Instant::now();
        if mode == "bounded" {
            let outcome = bounded::derive(&s, black_box(&q), &mut nodes, &mut refs, limits.fuel);
            infer_ns += start.elapsed().as_nanos();
            let start = Instant::now();
            match outcome {
                bounded::Outcome::Candidate(proof) => {
                    assert!(hit);
                    assert!(bounded::verify(&s, &q, &proof, limits.fuel));
                    proof_nodes += proof.nodes.len();
                    verify_ns += start.elapsed().as_nanos();
                }
                bounded::Outcome::Nonderived => assert!(!hit),
                bounded::Outcome::Unknown(reason) => panic!("unexpected exhaustion: {reason:?}"),
            }
        } else {
            let outcome = match mode {
                "scan" => derive(&s, black_box(&q), limits),
                "all" => derive_indexed(&s, black_box(&q), limits, Mode::All),
                "demand" => derive_indexed(&s, black_box(&q), limits, Mode::Demand),
                "prepared_all" => {
                    prepared
                        .as_ref()
                        .unwrap()
                        .derive(black_box(&q), limits, Mode::All)
                }
                "prepared_demand" => {
                    prepared
                        .as_ref()
                        .unwrap()
                        .derive(black_box(&q), limits, Mode::Demand)
                }
                _ => panic!("unknown mode"),
            };
            infer_ns += start.elapsed().as_nanos();
            let start = Instant::now();
            match outcome {
                Outcome::Candidate(proof) => {
                    assert!(hit);
                    assert!(verify(&s, &q, &proof, limits));
                    proof_nodes += proof.steps.len();
                    verify_ns += start.elapsed().as_nanos();
                    let start = Instant::now();
                    drop(proof);
                    drop_ns += start.elapsed().as_nanos();
                }
                Outcome::Nonderived => assert!(!hit),
                Outcome::Unknown => panic!("unexpected exhaustion"),
            }
        }
    }
    println!("{setup_ns}\t{infer_ns}\t{verify_ns}\t{drop_ns}\t{proof_nodes}\t{scratch}");
}
