//! R60 of docs/evidence-revision-contract.md: the first query after a commit
//! does no work for evidence that the answer does not rest on.
//!
//! Alone in this binary, because it counts what the whole process allocates.
use logistream_semantic_kernel::{
    epistemic::{
        revision::{Change, Evidence, EvidenceBase, Hold, Verdict},
        TrustedKernel,
    },
    Atom, Limits, Predicate, Rule,
};
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
use std::sync::Arc;

struct Probe;
static BYTES: AtomicUsize = AtomicUsize::new(0);

// SAFETY: forwards every call unchanged to `System`. The counter is a
// non-allocating atomic and never unwinds.
unsafe impl GlobalAlloc for Probe {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        BYTES.fetch_add(layout.size(), Relaxed);
        // SAFETY: the caller upholds the contract of `GlobalAlloc`.
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        // SAFETY: the caller upholds the contract of `GlobalAlloc`.
        unsafe { System.dealloc(ptr, layout) }
    }
}

#[global_allocator]
static GLOBAL: Probe = Probe;

fn atom(x: &str) -> Atom {
    Atom::new(Predicate::Parent, x, "x").unwrap()
}

fn support(x: String) -> Change {
    Change::Support(Evidence {
        origin: x.clone(),
        atom: atom(&x),
        expires_at: None,
    })
}

#[test]
fn r60_unrelated_evidence_costs_a_query_nothing() {
    let kernel = TrustedKernel::bootstrap().expect("first bootstrap in this process");
    let rule = |head: &str, body: &str| Rule::new(atom(head), vec![atom(body)]).unwrap();
    // Bytes allocated by the first query of a revision with `unrelated`
    // supported atoms, and the kind of its answer.
    let first = |query: &str, unrelated: usize, fuel: usize, nodes: usize| {
        let rules = vec![rule("q", "a"), rule("c", "x")];
        let theory = Arc::new(kernel.theory([atom("x")].into(), rules).unwrap());
        let mut base = EvidenceBase::new(&kernel, theory);
        let many = (0..unrelated).map(|i| support(format!("u{i:05}")));
        let changes = many.chain([support("a".into())]).collect();
        assert!(base.revise(&kernel, 0, changes, 100_000).unwrap().settled);
        let query = atom(query);
        let before = BYTES.load(Relaxed);
        let answer = base.ask(&query, Limits { fuel, nodes });
        let bytes = BYTES.load(Relaxed) - before;
        let kind = match answer.verdict() {
            Verdict::Certain(_) => 'C',
            Verdict::Supported { .. } => 'S',
            Verdict::Unknown(Hold::Exhausted) => 'E',
            other => panic!("{other:?}"),
        };
        (kind, bytes)
    };
    for (query, fuel, nodes, kind) in [
        ("q", 0, 0, 'E'),
        ("q", 3, 1, 'E'),
        ("q", 3, 2, 'E'),
        ("q", 4, 2, 'S'),
        ("c", 0, 0, 'E'),
        ("c", 3, 2, 'C'),
    ] {
        let (few, many) = (
            first(query, 0, fuel, nodes),
            first(query, 10_000, fuel, nodes),
        );
        assert_eq!((few.0, many), (kind, few), "{query} {fuel} {nodes}");
    }
}
