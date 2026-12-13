use logistream_semantic_kernel::{
    epistemic::{
        revalidation::{Decision::*, ProofGate},
        TrustedKernel,
    },
    Atom, Limits, Predicate, Proof, Rule, Snapshot, Step,
};
use std::sync::{Arc, OnceLock};

const VERSION: &str = "ground::verify/v1";
const EXACT: Limits = Limits { nodes: 2, fuel: 3 };

fn kernel() -> &'static TrustedKernel {
    static K: OnceLock<TrustedKernel> = OnceLock::new();
    K.get_or_init(|| TrustedKernel::bootstrap().unwrap())
}

fn atom(x: &str) -> Atom {
    Atom::new(Predicate::Parent, x, "x").unwrap()
}

fn rule(x: &str) -> Rule {
    Rule::new(atom("q"), vec![atom(x)]).unwrap()
}

fn snapshot() -> Arc<Snapshot> {
    Snapshot::new(7, [atom("a"), atom("b")].into(), vec![rule("a"), rule("b")])
}

fn via(s: &Arc<Snapshot>, leaf: &str, rule: usize) -> Proof {
    Proof {
        snapshot: Arc::clone(s),
        steps: vec![
            Step::Fact(atom(leaf)),
            Step::Rule {
                atom: atom("q"),
                rule,
                premises: vec![0],
            },
        ],
    }
}

#[test]
fn unsupported_then_restored_and_distinct_owners() {
    let k = kernel();
    let t = k.theory([atom("a")].into(), vec![rule("a")]).unwrap();
    let s = snapshot();
    let q = atom("q");
    let p = via(&s, "a", 0);
    let mut gate = ProofGate::new(k, &t, s.clone(), VERSION);
    let other = ProofGate::new(k, &t, s.clone(), VERSION);
    let old = gate.check(k, &q, &p, EXACT).unwrap();
    assert_eq!(gate.current(&q, &old), Current);
    assert_eq!(gate.current(&atom("a"), &old), Unknown);
    assert_eq!(other.current(&q, &old), Unknown);
    gate.select(k, &t, s.clone(), "ground::verify/v2");
    assert_eq!(gate.current(&q, &old), Unknown);
    assert!(gate.check(k, &q, &p, EXACT).is_none());
    gate.select(k, &t, s, VERSION);
    assert_eq!(gate.current(&q, &old), Unknown);
    let fresh = gate.check(k, &q, &p, EXACT).unwrap();
    assert_eq!(gate.current(&q, &fresh), Current);
    assert_eq!(gate.current(&q, &old), Unknown);
}

#[test]
fn registered_rules_change_without_fact_withdrawal() {
    let k = kernel();
    let t1 = k
        .theory([atom("a"), atom("b")].into(), vec![rule("a")])
        .unwrap();
    let t2 = k
        .theory([atom("a"), atom("b")].into(), vec![rule("b")])
        .unwrap();
    let t3 = k.theory([atom("a")].into(), vec![rule("b")]).unwrap();
    let s = snapshot();
    let q = atom("q");
    let a = via(&s, "a", 0);
    let b = via(&s, "b", 1);
    let mut gate = ProofGate::new(k, &t1, s.clone(), VERSION);
    let old = gate.check(k, &q, &a, EXACT).unwrap();
    assert!(gate.check(k, &q, &b, EXACT).is_none());
    gate.select(k, &t2, s.clone(), VERSION);
    assert_eq!(gate.current(&q, &old), Unknown);
    assert!(gate.check(k, &q, &a, EXACT).is_none());
    assert!(gate.check(k, &q, &b, Limits { fuel: 2, ..EXACT }).is_none());
    let replacement = gate.check(k, &q, &b, EXACT).unwrap();
    assert_eq!(gate.current(&q, &replacement), Current);
    gate.select(k, &t3, s, VERSION);
    assert_eq!(gate.current(&q, &replacement), Unknown);
    assert!(gate.check(k, &q, &b, EXACT).is_none());
}

#[test]
fn changed_ground_rules_with_equal_version_need_a_new_proof() {
    let k = kernel();
    let t = k
        .theory([atom("a"), atom("b")].into(), vec![rule("a"), rule("b")])
        .unwrap();
    let s = snapshot();
    let q = atom("q");
    let p = via(&s, "a", 0);
    let mut gate = ProofGate::new(k, &t, s, VERSION);
    let old = gate.check(k, &q, &p, EXACT).unwrap();
    let new = Snapshot::new(7, [atom("a"), atom("b")].into(), vec![rule("b")]);
    gate.select(k, &t, new.clone(), VERSION);
    assert_eq!(gate.current(&q, &old), Unknown);
    assert!(gate.check(k, &q, &p, EXACT).is_none());
    assert!(gate.check(k, &q, &via(&new, "a", 0), EXACT).is_none());
    assert!(gate
        .check(k, &atom("b"), &via(&new, "b", 0), EXACT)
        .is_none());
    let fresh = gate.check(k, &q, &via(&new, "b", 0), EXACT).unwrap();
    assert_eq!(gate.current(&q, &fresh), Current);
}
