use logistream_semantic_kernel::typed::{
    decode_typed, encode_typed, ground, Admission, Domain, GroundLimits, Pattern, Schema, Sort,
    Template, Term, TypedKnowledge, TypedProof, TypedRevisionError,
};
use logistream_semantic_kernel::wire::{self, WireError, WireLimits};
use logistream_semantic_kernel::{derive, Atom, Edit, Limits, Outcome, Predicate, RevisionError};
use std::collections::BTreeSet;
use std::sync::Arc;

const G: GroundLimits = GroundLimits {
    fuel: 10_000,
    rules: 100,
};
const L: Limits = Limits {
    fuel: 100,
    nodes: 10,
};
const W: WireLimits = WireLimits {
    bytes: 16_384,
    nodes: 10,
    references: 10,
    fuel: 100,
};

fn a() -> Atom {
    Atom::new(Predicate::Parent, "a", "b").unwrap()
}

fn q() -> Atom {
    Atom::new(Predicate::Ancestor, "a", "b").unwrap()
}

fn build(version: u64, source: u64, extra_domain: bool, extra_schema: bool) -> Arc<TypedKnowledge> {
    let mut schema = Schema::from([
        (Predicate::Parent, [Sort::Person; 2]),
        (Predicate::Ancestor, [Sort::Person; 2]),
    ]);
    let mut domain = Domain::from([
        ("a".into(), Sort::Person),
        ("b".into(), Sort::Person),
        ("o".into(), Sort::Object),
    ]);
    if extra_domain {
        domain.insert("p".into(), Sort::Object);
    }
    if extra_schema {
        schema.insert(Predicate::Likes, [Sort::Person, Sort::Object]);
    }
    let templates = vec![Template {
        source_id: source,
        variables: vec![Sort::Person; 2],
        head: Pattern {
            predicate: Predicate::Ancestor,
            args: [Term::Variable(0), Term::Variable(1)],
        },
        body: vec![Pattern {
            predicate: Predicate::Parent,
            args: [Term::Variable(0), Term::Variable(1)],
        }],
    }];
    let grounded = ground(&schema, &domain, &templates, G).unwrap();
    TypedKnowledge::admit(
        Admission {
            version,
            schema,
            domain,
            templates,
            facts: BTreeSet::from([a()]),
            grounded,
        },
        G,
        1,
    )
    .unwrap()
}

fn prove(k: &Arc<TypedKnowledge>) -> TypedProof {
    let Outcome::Candidate(ground) = derive(k.snapshot(), &q(), L) else {
        panic!("expected proof");
    };
    TypedProof {
        knowledge: Arc::clone(k),
        ground,
    }
}

#[test]
fn typed_roundtrip_and_context_mismatch() {
    let k = build(1, 11, false, false);
    let proof = prove(&k);
    let bytes = encode_typed(&k, &q(), &proof, W).unwrap();
    let same = build(1, 11, false, false);
    let parsed = decode_typed(&same, &q(), &bytes, W).unwrap();
    assert!(same.verify(&q(), &parsed, L));
    assert_eq!(parsed.ground.steps, proof.ground.steps);
    assert_eq!(encode_typed(&same, &q(), &parsed, W).unwrap(), bytes);
    for other in [
        build(1, 12, false, false),
        build(1, 11, true, false),
        build(1, 11, false, true),
        build(2, 11, false, false),
    ] {
        assert!(matches!(
            decode_typed(&other, &q(), &bytes, W),
            Err(WireError::WrongSnapshot)
        ));
        assert_eq!(
            encode_typed(&other, &q(), &proof, W),
            Err(WireError::WrongSnapshot)
        );
    }
    let raw = wire::encode(k.snapshot(), &q(), &proof.ground, W).unwrap();
    assert!(decode_typed(&k, &q(), &raw, W).is_err());
    assert!(wire::decode_verified(k.snapshot(), &q(), &bytes, W).is_err());
    assert!(decode_typed(&k, &a(), &bytes, W).is_err());
}

#[test]
fn strict_envelope_and_limits() {
    let k = build(1, 11, false, false);
    let proof = prove(&k);
    let bytes = encode_typed(&k, &q(), &proof, W).unwrap();
    let exact = WireLimits {
        bytes: bytes.len(),
        nodes: 2,
        references: 1,
        fuel: 3,
    };
    assert_eq!(encode_typed(&k, &q(), &proof, exact).unwrap(), bytes);
    assert!(decode_typed(&k, &q(), &bytes, exact).is_ok());
    for limit in [
        WireLimits {
            bytes: exact.bytes - 1,
            ..exact
        },
        WireLimits { nodes: 1, ..exact },
        WireLimits {
            references: 0,
            ..exact
        },
        WireLimits { fuel: 2, ..exact },
    ] {
        assert!(encode_typed(&k, &q(), &proof, limit).is_err());
        assert!(decode_typed(&k, &q(), &bytes, limit).is_err());
    }
    for end in 0..bytes.len() {
        assert!(decode_typed(&k, &q(), &bytes[..end], W).is_err());
    }
    let mut trailing = bytes.clone();
    trailing.push(0);
    assert!(decode_typed(&k, &q(), &trailing, W).is_err());
    let mut bad = bytes.clone();
    bad[5..13].copy_from_slice(&u64::MAX.to_be_bytes());
    assert!(decode_typed(&k, &q(), &bad, W).is_err());
    let mut bad = bytes.clone();
    bad[13] ^= 1;
    assert!(decode_typed(&k, &q(), &bad, W).is_err());
    let mut bad = bytes;
    bad[4] = 2;
    assert!(decode_typed(&k, &q(), &bad, W).is_err());
}

#[test]
fn typed_revision_atomicity_and_stale_proof() {
    let k = build(1, 11, false, false);
    let proof = prove(&k);
    let bytes = encode_typed(&k, &q(), &proof, W).unwrap();
    let invalid = Atom::new(Predicate::Parent, "a", "o").unwrap();
    assert_eq!(
        k.revise(&[Edit::Delete(a()), Edit::Add(invalid)], 2)
            .unwrap_err(),
        TypedRevisionError::InvalidFact
    );
    assert_eq!(
        k.revise(&[Edit::Delete(a()), Edit::Delete(a())], 2)
            .unwrap_err(),
        TypedRevisionError::Ground(RevisionError::MissingFact)
    );
    assert_eq!(
        k.revise(&[Edit::Delete(a())], 0).unwrap_err(),
        TypedRevisionError::Ground(RevisionError::Exhausted)
    );
    assert_eq!(
        k.revise(&[], 1).unwrap_err(),
        TypedRevisionError::Ground(RevisionError::Empty)
    );
    assert!(k.verify(&q(), &proof, L));
    let deleted = k.revise(&[Edit::Delete(a())], 1).unwrap();
    assert!(matches!(
        derive(deleted.snapshot(), &q(), L),
        Outcome::Nonderived
    ));
    assert!(!deleted.verify(&q(), &proof, L));
    assert!(decode_typed(&deleted, &q(), &bytes, W).is_err());
    let restored = deleted.revise(&[Edit::Add(a())], 1).unwrap();
    assert_eq!(restored.origins(), k.origins());
    assert!(restored.verify(&q(), &prove(&restored), L));
    assert!(decode_typed(&restored, &q(), &bytes, W).is_err());
    let noop = k.revise(&[Edit::Add(a())], 1).unwrap();
    assert!(decode_typed(&noop, &q(), &bytes, W).is_err());
    let max = build(u64::MAX, 11, false, false);
    assert_eq!(
        max.revise(&[Edit::Add(a())], 1).unwrap_err(),
        TypedRevisionError::Ground(RevisionError::VersionOverflow)
    );
}
