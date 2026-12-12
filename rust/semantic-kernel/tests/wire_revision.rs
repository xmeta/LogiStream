use logistream_semantic_kernel::wire::{
    decode_verified, encode, snapshot_bytes, WireError, WireLimits,
};
use logistream_semantic_kernel::{
    derive, verify, Atom, Edit, Limits, Outcome, Predicate, RevisionError, Rule, Snapshot,
};
use std::collections::BTreeSet;

const L: Limits = Limits {
    fuel: 100,
    nodes: 10,
};
const W: WireLimits = WireLimits {
    bytes: 4096,
    nodes: 10,
    references: 10,
    fuel: 100,
};

fn data() -> (Atom, Atom, Rule) {
    let a = Atom::new(Predicate::Parent, "a", "b").unwrap();
    let q = Atom::new(Predicate::Ancestor, "a", "b").unwrap();
    let rule = Rule::new(q.clone(), vec![a.clone(), a.clone()]).unwrap();
    (a, q, rule)
}

#[test]
fn revision_atomicity_and_staleness() {
    let (a, q, rule) = data();
    let s = Snapshot::new(7, BTreeSet::from([a.clone()]), vec![rule.clone()]);
    let Outcome::Candidate(proof) = derive(&s, &q, L) else {
        panic!("expected proof");
    };
    let wire = encode(&s, &q, &proof, W).unwrap();
    let before = snapshot_bytes(&s, W.bytes).unwrap();
    let edits = [Edit::Delete(a.clone()), Edit::Delete(a.clone())];
    assert_eq!(s.revise(&edits, 2).unwrap_err(), RevisionError::MissingFact);
    assert_eq!(s.revise(&edits, 1).unwrap_err(), RevisionError::Exhausted);
    assert_eq!(s.revise(&[], 2).unwrap_err(), RevisionError::Empty);
    assert_eq!(snapshot_bytes(&s, W.bytes).unwrap(), before);
    let deleted = s.revise(&[Edit::Delete(a.clone())], 1).unwrap();
    assert!(matches!(derive(&deleted, &q, L), Outcome::Nonderived));
    assert!(!verify(&deleted, &q, &proof, L));
    assert_eq!(
        decode_verified(&deleted, &q, &wire, W).unwrap_err(),
        WireError::WrongSnapshot
    );
    let restored = deleted.revise(&[Edit::Add(a.clone())], 1).unwrap();
    assert!(!verify(&restored, &q, &proof, L));
    assert!(decode_verified(&s, &q, &wire, W).is_ok());
    let max = Snapshot::new(u64::MAX, BTreeSet::from([a.clone()]), vec![rule]);
    assert_eq!(
        max.revise(&[Edit::Add(a)], 1).unwrap_err(),
        RevisionError::VersionOverflow
    );
}

#[test]
fn canonical_content_and_roundtrip() {
    let (a, q, rule) = data();
    let other = Atom::new(Predicate::Likes, "b", "a").unwrap();
    let s = Snapshot::new(
        7,
        BTreeSet::from([a.clone(), other.clone()]),
        vec![rule.clone()],
    );
    let same = Snapshot::new(7, BTreeSet::from([other, a.clone()]), vec![rule.clone()]);
    assert_eq!(
        snapshot_bytes(&s, W.bytes).unwrap(),
        snapshot_bytes(&same, W.bytes).unwrap()
    );
    let Outcome::Candidate(proof) = derive(&s, &q, L) else {
        panic!("expected proof");
    };
    let bytes = encode(&s, &q, &proof, W).unwrap();
    let parsed = decode_verified(&same, &q, &bytes, W).unwrap();
    assert_eq!(parsed.steps, proof.steps);
    assert_eq!(encode(&same, &q, &parsed, W).unwrap(), bytes);
    let wrong = Snapshot::new(7, BTreeSet::from([a.clone()]), vec![rule]);
    assert!(decode_verified(&wrong, &q, &bytes, W).is_err());
    assert!(decode_verified(&same, &a, &bytes, W).is_err());
    let mut trailing = bytes.clone();
    trailing.push(0);
    assert!(decode_verified(&same, &q, &trailing, W).is_err());
    for end in 0..bytes.len() {
        assert!(decode_verified(&same, &q, &bytes[..end], W).is_err());
    }
}

#[test]
fn malformed_lengths_and_budget_boundaries() {
    let (a, q, rule) = data();
    let s = Snapshot::new(0, BTreeSet::from([a]), vec![rule]);
    let Outcome::Candidate(proof) = derive(&s, &q, L) else {
        panic!("expected proof");
    };
    let bytes = encode(&s, &q, &proof, W).unwrap();
    let exact = WireLimits {
        bytes: bytes.len(),
        nodes: 2,
        references: 2,
        fuel: 4,
    };
    assert_eq!(encode(&s, &q, &proof, exact).unwrap(), bytes);
    assert!(decode_verified(&s, &q, &bytes, exact).is_ok());
    for limit in [
        WireLimits {
            bytes: exact.bytes - 1,
            ..exact
        },
        WireLimits { nodes: 1, ..exact },
        WireLimits {
            references: 1,
            ..exact
        },
        WireLimits { fuel: 3, ..exact },
    ] {
        assert!(encode(&s, &q, &proof, limit).is_err());
        assert!(decode_verified(&s, &q, &bytes, limit).is_err());
    }
    let mut bad = bytes.clone();
    bad[5..13].copy_from_slice(&u64::MAX.to_be_bytes());
    assert!(decode_verified(&s, &q, &bad, W).is_err());
    let offset = 13 + snapshot_bytes(&s, W.bytes).unwrap().len();
    let mut bad = bytes.clone();
    bad[offset..offset + 8].copy_from_slice(&u64::MAX.to_be_bytes());
    assert!(decode_verified(&s, &q, &bad, W).is_err());
    let mut bad = bytes.clone();
    let end = bad.len();
    bad[end - 8..].copy_from_slice(&1_u64.to_be_bytes());
    assert!(decode_verified(&s, &q, &bad, W).is_err());
    let mut bad = bytes.clone();
    bad[4] = 2;
    assert!(decode_verified(&s, &q, &bad, W).is_err());
}
