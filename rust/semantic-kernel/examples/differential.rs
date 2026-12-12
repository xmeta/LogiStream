use logistream_semantic_kernel::bounded;
use logistream_semantic_kernel::{
    derive, derive_indexed, verify, Atom, Limits, Mode, Outcome, Predicate, Rule, Snapshot, Step,
};
use std::collections::BTreeSet;

const L: Limits = Limits {
    fuel: 100_000,
    nodes: 100,
};
const D: [&str; 3] = ["a", "b", "c"];

fn atom(p: Predicate, x: usize, y: usize) -> Atom {
    Atom::new(p, D[x], D[y]).unwrap()
}

fn rules() -> Vec<Rule> {
    let mut rules = Vec::new();
    // Exactly Python ancestor_rules ordering, so proof rule IDs are portable here.
    for x in 0..3 {
        for y in 0..3 {
            rules.push(
                Rule::new(
                    atom(Predicate::Ancestor, x, y),
                    vec![atom(Predicate::Parent, x, y)],
                )
                .unwrap(),
            );
        }
    }
    for x in 0..3 {
        for y in 0..3 {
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

fn main() {
    for mask in 0_u16..512 {
        let mut facts = BTreeSet::new();
        for x in 0..3 {
            for y in 0..3 {
                if mask & (1 << (3 * x + y)) != 0 {
                    facts.insert(atom(Predicate::Parent, x, y));
                }
            }
        }
        let s = Snapshot::new(u64::from(mask), facts, rules());
        let mut slots = [None; 18];
        let mut refs = [0; 18];
        for x in 0..3 {
            for y in 0..3 {
                let q = atom(Predicate::Ancestor, x, y);
                for (mode, result) in [
                    ("scan", derive(&s, &q, L)),
                    ("all", derive_indexed(&s, &q, L, Mode::All)),
                    ("demand", derive_indexed(&s, &q, L, Mode::Demand)),
                ] {
                    match result {
                        Outcome::Candidate(proof) => {
                            assert!(verify(&s, &q, &proof, L));
                            let mut nodes = Vec::new();
                            for step in proof.steps {
                                let (a, rule, refs) = match step {
                                    Step::Fact(a) => (a, "-1".to_string(), Vec::new()),
                                    Step::Rule {
                                        atom,
                                        rule,
                                        premises,
                                    } => (atom, rule.to_string(), premises),
                                };
                                nodes.push(format!(
                                    "{}:{}:{}",
                                    a.as_text(),
                                    rule,
                                    refs.iter()
                                        .map(usize::to_string)
                                        .collect::<Vec<_>>()
                                        .join(",")
                                ));
                            }
                            println!("{mask}\t{x}\t{y}\t{mode}\tPROVED\t{}", nodes.join(";"));
                        }
                        Outcome::Nonderived => {
                            println!("{mask}\t{x}\t{y}\t{mode}\tNONDERIVED\t");
                        }
                        Outcome::Unknown => panic!("unexpected exhaustion"),
                    }
                }
                match bounded::derive(&s, &q, &mut slots, &mut refs, L.fuel) {
                    bounded::Outcome::Candidate(proof) => {
                        assert!(bounded::verify(&s, &q, &proof, L.fuel));
                        let mut nodes = Vec::new();
                        for node in proof.nodes {
                            let (atom, rule, refs) = match node.unwrap() {
                                bounded::Node::Fact(atom) => (atom, "-1".to_string(), &[][..]),
                                bounded::Node::Rule {
                                    atom,
                                    rule,
                                    start,
                                    len,
                                } => (
                                    atom,
                                    rule.to_string(),
                                    &proof.references[start..start + len],
                                ),
                            };
                            nodes.push(format!(
                                "{}:{}:{}",
                                atom.as_text(),
                                rule,
                                refs.iter()
                                    .map(usize::to_string)
                                    .collect::<Vec<_>>()
                                    .join(",")
                            ));
                        }
                        println!("{mask}\t{x}\t{y}\tbounded\tPROVED\t{}", nodes.join(";"));
                    }
                    bounded::Outcome::Nonderived => {
                        println!("{mask}\t{x}\t{y}\tbounded\tNONDERIVED\t");
                    }
                    bounded::Outcome::Unknown(reason) => {
                        panic!("unexpected exhaustion: {reason:?}")
                    }
                }
            }
        }
    }
}
