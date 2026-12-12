//! Standalone test instrument only. The production library forbids unsafe code.
use logistream_semantic_kernel::bounded::{
    derive, derive_with_byte_limit, verify, verify_with_byte_limit, workspace_bytes, CompactProof,
    Exhaustion, Outcome,
};
use logistream_semantic_kernel::{Atom, Predicate, Rule, Snapshot};
use std::alloc::{GlobalAlloc, Layout, System};
use std::collections::BTreeSet;
use std::hint::black_box;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering::Relaxed};

struct Probe;

static ACTIVE: AtomicBool = AtomicBool::new(false);
static ALLOC: AtomicUsize = AtomicUsize::new(0);
static ZEROED: AtomicUsize = AtomicUsize::new(0);
static REALLOC: AtomicUsize = AtomicUsize::new(0);
static DEALLOC: AtomicUsize = AtomicUsize::new(0);

fn count(counter: &AtomicUsize) {
    if ACTIVE.load(Relaxed) {
        counter.fetch_add(1, Relaxed);
    }
}

// SAFETY: every allocation operation forwards unchanged arguments and return
// values to System. The counters are non-allocating atomics and never unwind.
// This wrapper is confined to the standalone probe binary, not the library.
unsafe impl GlobalAlloc for Probe {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        count(&ALLOC);
        // SAFETY: caller upholds GlobalAlloc's contract.
        unsafe { System.alloc(layout) }
    }

    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        count(&ZEROED);
        // SAFETY: caller upholds GlobalAlloc's contract.
        unsafe { System.alloc_zeroed(layout) }
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, size: usize) -> *mut u8 {
        count(&REALLOC);
        // SAFETY: caller upholds GlobalAlloc's contract.
        unsafe { System.realloc(ptr, layout, size) }
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        count(&DEALLOC);
        // SAFETY: caller upholds GlobalAlloc's contract.
        unsafe { System.dealloc(ptr, layout) }
    }
}

#[global_allocator]
static GLOBAL: Probe = Probe;

fn begin() {
    assert!(!ACTIVE.load(Relaxed));
    for counter in [&ALLOC, &ZEROED, &REALLOC, &DEALLOC] {
        counter.store(0, Relaxed);
    }
    ACTIVE.store(true, Relaxed);
}

fn end() -> [usize; 4] {
    ACTIVE.store(false, Relaxed);
    [
        ALLOC.load(Relaxed),
        ZEROED.load(Relaxed),
        REALLOC.load(Relaxed),
        DEALLOC.load(Relaxed),
    ]
}

fn zero(label: &str, counts: [usize; 4]) {
    assert_eq!(counts, [0; 4], "{label}");
    println!("ALLOC_PROBE {label} {counts:?}");
}

fn main() {
    // Single-threaded positive control: retain an observable allocation.
    begin();
    let mut control = Vec::with_capacity(black_box(32));
    control.push(black_box(7_u8));
    black_box(control.as_ptr());
    drop(control);
    let observed = end();
    assert!(observed[0] > 0 && observed[3] > 0, "probe inactive");
    println!("ALLOC_CONTROL {observed:?}");

    let a = Atom::new(Predicate::Parent, "a", "b").unwrap();
    let q = Atom::new(Predicate::Ancestor, "a", "b").unwrap();
    let miss = Atom::new(Predicate::Ancestor, "b", "a").unwrap();
    let snapshot = Snapshot::new(
        1,
        BTreeSet::from([a.clone()]),
        vec![Rule::new(q.clone(), vec![a.clone(), a]).unwrap()],
    );
    let mut slots = [None; 2];
    let mut refs = [0; 2];
    begin();
    let result = black_box(derive(&snapshot, &q, &mut slots, &mut refs, 100));
    let measured = end();
    zero("candidate", measured);
    let Outcome::Candidate(proof) = result else {
        panic!("expected candidate");
    };
    begin();
    let accepted = black_box(verify(&snapshot, &q, &proof, 100));
    let measured = end();
    assert!(accepted);
    zero("verify_valid", measured);
    let forged = CompactProof {
        snapshot: &snapshot,
        nodes: proof.nodes,
        references: &[0, 1],
    };
    begin();
    let accepted = black_box(verify(&snapshot, &q, &forged, 100));
    let measured = end();
    assert!(!accepted);
    zero("verify_invalid", measured);
    begin();
    let accepted = black_box(verify(&snapshot, &q, &proof, 0));
    let measured = end();
    assert!(!accepted);
    zero("verify_exhausted", measured);

    begin();
    let result = black_box(derive(&snapshot, &miss, &mut slots, &mut refs, 100));
    let measured = end();
    assert!(matches!(result, Outcome::Nonderived));
    zero("nonderived", measured);
    for (label, n, r, fuel, reason) in [
        ("fuel", 2, 2, 0, Exhaustion::Fuel),
        ("nodes", 1, 2, 100, Exhaustion::Nodes),
        ("references", 2, 1, 100, Exhaustion::References),
    ] {
        begin();
        let result = black_box(derive(&snapshot, &q, &mut slots[..n], &mut refs[..r], fuel));
        let measured = end();
        assert!(matches!(result, Outcome::Unknown(actual) if actual == reason));
        zero(label, measured);
    }
    println!("PASS allocation probe: eight measured paths, no global allocator calls");
    let bytes = workspace_bytes(slots.len(), refs.len()).unwrap();
    begin();
    let result = black_box(derive_with_byte_limit(
        &snapshot,
        &q,
        &mut slots,
        &mut refs,
        100,
        bytes - 1,
    ));
    let measured = end();
    assert!(matches!(result, Outcome::Unknown(Exhaustion::Bytes)));
    zero("byte_cap_rejection", measured);
    begin();
    let result = black_box(derive_with_byte_limit(
        &snapshot, &q, &mut slots, &mut refs, 100, bytes,
    ));
    let measured = end();
    zero("byte_cap_candidate", measured);
    let Outcome::Candidate(proof) = result else {
        panic!("expected byte-capped candidate");
    };
    for (label, cap, expected) in [
        ("byte_cap_verify_valid", bytes, true),
        ("byte_cap_verify_reject", bytes - 1, false),
    ] {
        begin();
        let accepted = black_box(verify_with_byte_limit(&snapshot, &q, &proof, 100, cap));
        let measured = end();
        assert_eq!(accepted, expected);
        zero(label, measured);
    }
    println!("PASS byte cap probe: four additional paths, no global allocator calls");
}
