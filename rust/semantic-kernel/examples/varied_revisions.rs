//! #69: paired Prepared Demand control. No kernel changes or timed CI gates.
use logistream_semantic_kernel::prepared::PreparedIndex;
use logistream_semantic_kernel::{
    verify, Atom, Edit, Limits, Mode, Outcome, Predicate, Rule, Snapshot, Step,
};
use std::collections::BTreeSet;
use std::time::Instant;

const L: Limits = Limits {
    fuel: 100_000,
    nodes: 512,
};
const SEEDS: [u32; 4] = [461, 523, 677, 821];
const N: usize = 72;

fn atom(i: usize) -> Atom {
    Atom::new(Predicate::Likes, &format!("n{i}"), "z").unwrap()
}

type Edge = (usize, Vec<usize>);
fn graph(mut seed: u32) -> Vec<Edge> {
    let mut pick = || {
        seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
        (seed >> 29) as usize
    };
    let mut edges = Vec::new();
    for h in 8..N {
        let base = (h / 8 - 1) * 8;
        let a = pick();
        let b = (a + 1 + pick() % 7) % 8;
        edges.push((h, vec![base + a, base + b]));
        if h % 3 == 0 {
            edges.push((h, vec![base + pick()]));
        }
        if h % 4 < 2 {
            edges.push((h, vec![h ^ 1]));
        }
    }
    edges
}

// Integer full saturation, independent of atom lowering and prepared traversal.
fn oracle(edges: &[Edge], facts: &BTreeSet<usize>) -> [bool; N] {
    let mut known = [false; N];
    for &f in facts {
        known[f] = true;
    }
    loop {
        let prev = known;
        for (h, body) in edges {
            if body.iter().all(|&b| prev[b]) {
                known[*h] = true;
            }
        }
        if known == prev {
            return known;
        }
    }
}

#[derive(Default)]
struct Report {
    builds: usize,
    rebinds: usize,
    hits: usize,
    positives: usize,
    times: Vec<u128>,
    prepare: Vec<u128>,
    evidence: Vec<Option<Vec<Step>>>,
}

fn run(reuse: bool, width: usize, audit: bool) -> Report {
    assert!(matches!(width, 1 | 8));
    let mut report = Report::default();
    for seed in SEEDS {
        let edges = graph(seed);
        let mut facts: BTreeSet<_> = (0..8).collect();
        let rules: Vec<_> = edges
            .iter()
            .map(|(h, b)| Rule::new(atom(*h), b.iter().copied().map(atom).collect()).unwrap())
            .collect();
        let mut initial = Some((facts.iter().copied().map(atom).collect(), rules));
        let mut snap: Option<std::sync::Arc<Snapshot>> = None;
        let mut index: Option<PreparedIndex> = None;
        for stage in 0..=8 {
            let key = (seed as usize + stage % 4) % 8;
            let change = if stage == 0 {
                None
            } else if stage <= 4 {
                assert!(facts.remove(&key));
                Some(Edit::Delete(atom(key)))
            } else {
                assert!(facts.insert(key));
                Some(Edit::Add(atom(key)))
            };
            let expected = oracle(&edges, &facts);
            for slot in 0..width {
                let id = 8 * (1 + (seed as usize + stage + slot) % 8)
                    + (seed as usize + 3 * stage + slot) % 8;
                let q = atom(id);
                let start = Instant::now();
                if slot == 0 {
                    snap = Some(if let Some((f, r)) = initial.take() {
                        Snapshot::new(0, f, r)
                    } else {
                        snap.as_ref()
                            .unwrap()
                            .revise(std::slice::from_ref(change.as_ref().unwrap()), 1)
                            .unwrap()
                    });
                }
                let s = snap.as_ref().unwrap();
                let prep = Instant::now();
                if !reuse || slot == 0 {
                    index = Some(if let Some(old) = &index {
                        report.rebinds += 1;
                        old.rebind(s.clone(), L.fuel).unwrap()
                    } else {
                        report.builds += 1;
                        PreparedIndex::build(s.clone(), L.fuel).unwrap()
                    });
                } else {
                    report.hits += 1;
                }
                let prepare_ns = prep.elapsed().as_nanos();
                let outcome = index.as_ref().unwrap().derive(&q, L, Mode::Demand);
                let positive = match &outcome {
                    Outcome::Candidate(p) => {
                        assert!(verify(s, &q, p, L));
                        true
                    }
                    Outcome::Nonderived => false,
                    Outcome::Unknown => panic!("unexpected exhaustion"),
                };
                if audit {
                    report.evidence.push(match &outcome {
                        Outcome::Candidate(p) => Some(p.steps.clone()),
                        _ => None,
                    });
                }
                drop(outcome);
                if !reuse || (stage == 8 && slot + 1 == width) {
                    drop(index.take());
                }
                if stage == 8 && slot + 1 == width {
                    drop(snap.take());
                }
                let elapsed = start.elapsed().as_nanos();
                assert_eq!(positive, expected[id]);
                report.positives += usize::from(positive);
                report.times.push(elapsed);
                report.prepare.push(prepare_ns);
            }
        }
    }
    report
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    let reuse = match args[1].as_str() {
        "reuse" => true,
        "rebuild" => false,
        _ => panic!("expected reuse or rebuild"),
    };
    let r = run(reuse, args[2].parse().unwrap(), false);
    let status = std::fs::read_to_string("/proc/self/status").unwrap();
    let rss: usize = status
        .lines()
        .find_map(|s| s.strip_prefix("VmHWM:"))
        .unwrap()
        .split_whitespace()
        .next()
        .unwrap()
        .parse()
        .unwrap();
    println!(
        r#"{{"builds":{},"rebinds":{},"hits":{},"positive":{},"rss_kib":{},"ns":{:?},"prepare_ns":{:?}}}"#,
        r.builds, r.rebinds, r.hits, r.positives, rss, r.times, r.prepare
    );
}

#[cfg(test)]
mod tests {
    use super::*;
    use logistream_semantic_kernel::prepared::IndexError;

    #[test]
    fn paired() {
        for width in [1, 8] {
            let a = run(false, width, true);
            let b = run(true, width, true);
            assert_eq!(a.evidence, b.evidence);
            assert_eq!(a.builds, 36 * width);
            assert_eq!((b.builds, b.rebinds, b.hits), (4, 32, 36 * (width - 1)));
            assert!(a.positives > 0 && a.positives < a.evidence.len());
        }
    }

    #[test]
    fn reject_stale() {
        let rules = vec![
            Rule::new(atom(1), vec![atom(0)]).unwrap(),
            Rule::new(atom(2), vec![atom(1)]).unwrap(),
        ];
        let s = Snapshot::new(0, BTreeSet::from([atom(0)]), rules.clone());
        let i = PreparedIndex::build(s.clone(), L.fuel).unwrap();
        let Outcome::Candidate(p) = i.derive(&atom(2), L, Mode::Demand) else {
            panic!()
        };
        assert!(verify(&s, &atom(2), &p, L));
        assert!(!verify(&s, &atom(1), &p, L));
        let changed = s.revise(&[Edit::Add(atom(3))], 1).unwrap();
        assert!(!verify(&changed, &atom(2), &p, L));
        let reversed = Snapshot::new(
            0,
            BTreeSet::from([atom(0)]),
            rules.into_iter().rev().collect(),
        );
        assert!(!verify(&reversed, &atom(2), &p, L));
        assert_eq!(
            i.rebind(reversed, L.fuel).unwrap_err(),
            IndexError::RulesChanged
        );
    }
}
