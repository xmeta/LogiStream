use logistream_semantic_kernel::bounded::{verify_blocker, Exhaustion};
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
fn revision_blocker_checks_full_candidate_and_keeps_source_unchanged() {
    let atom = |name| Atom::new(Predicate::Parent, name, "target").unwrap();
    let (a, x, y, p, q) = (atom("a"), atom("x"), atom("y"), atom("p"), atom("q"));
    let rules = vec![
        Rule::new(q.clone(), vec![x.clone()]).unwrap(),
        Rule::new(q.clone(), vec![y.clone()]).unwrap(),
        Rule::new(p.clone(), vec![a.clone()]).unwrap(),
    ];
    let source = Snapshot::new(7, [a.clone(), x.clone(), y.clone()].into(), rules.clone());
    let before = snapshot_bytes(&source, W.bytes).unwrap();
    let Outcome::Candidate(source_proof) = derive(&source, &p, L) else {
        panic!("missing source proof of P");
    };
    let source_wire = encode(&source, &p, &source_proof, W).unwrap();

    // Both siblings are at version 8. Removing the first support is not
    // sufficient while the alternate support Y still exists.
    let sibling = source.revise(&[Edit::Delete(x.clone())], 1).unwrap();
    let Outcome::Candidate(alternate) = derive(&sibling, &q, L) else {
        panic!("alternate support was lost");
    };
    assert!(verify(&sibling, &q, &alternate, L));
    let candidate = source
        .revise(&[Edit::Delete(x.clone()), Edit::Delete(y.clone())], 2)
        .unwrap();
    let Outcome::Candidate(retained) = derive(&candidate, &p, L) else {
        panic!("required positive P was lost");
    };
    let retained_wire = encode(&candidate, &p, &retained, W).unwrap();
    assert!(decode_verified(&candidate, &p, &retained_wire, W).is_ok());
    assert_eq!(
        decode_verified(&sibling, &p, &retained_wire, W).unwrap_err(),
        WireError::WrongSnapshot
    );
    assert_eq!(
        decode_verified(&candidate, &p, &source_wire, W).unwrap_err(),
        WireError::WrongSnapshot
    );

    let valid = [q.clone(), x.clone(), y.clone()].into();
    // One query, three set members, all three rules, two inspected premises.
    let exact = Limits { fuel: 9, nodes: 3 };
    assert_eq!(verify_blocker(&candidate, &q, &valid, exact), Ok(true));
    assert_eq!(
        verify_blocker(&candidate, &q, &valid, Limits { fuel: 8, ..exact }),
        Err(Exhaustion::Fuel)
    );
    assert_eq!(
        verify_blocker(&candidate, &q, &valid, Limits { nodes: 2, ..exact }),
        Err(Exhaustion::Nodes)
    );
    assert_eq!(verify_blocker(&sibling, &q, &valid, L), Ok(false));
    assert_eq!(
        verify_blocker(&candidate, &q, &[x.clone(), y].into(), L),
        Ok(false)
    );
    assert_eq!(
        verify_blocker(&candidate, &q, &[q.clone(), x].into(), L),
        Ok(false)
    );

    // Same facts/version but a different rule set: the new producer must
    // be inspected too. This witness cannot authorize a supplied snapshot.
    let mut new_rules = rules;
    new_rules.push(Rule::new(q.clone(), vec![a.clone()]).unwrap());
    let different_rules = Snapshot::new(8, [a].into(), new_rules);
    assert_eq!(verify_blocker(&different_rules, &q, &valid, L), Ok(false));
    assert_eq!(snapshot_bytes(&source, W.bytes).unwrap(), before);
    assert!(decode_verified(&source, &p, &source_wire, W).is_ok());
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
