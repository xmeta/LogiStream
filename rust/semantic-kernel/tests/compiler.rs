use logistream_semantic_kernel::compiler::{
    compile, Answer, CommitError, CompileError, EditKind, Format,
};
use logistream_semantic_kernel::typed::{
    ground, Admission, Domain, GroundLimits, Pattern, Schema, Sort, Template, Term, TypedKnowledge,
    TypedRevisionError,
};
use logistream_semantic_kernel::{Atom, Limits, Predicate, RevisionError};
use std::collections::BTreeSet;
use std::sync::Arc;

const G: GroundLimits = GroundLimits {
    fuel: 10_000,
    rules: 100,
};
const L: Limits = Limits {
    fuel: 1000,
    nodes: 100,
};

fn atom(p: Predicate, x: &str, y: &str) -> Atom {
    Atom::new(p, x, y).unwrap()
}

fn context(with_prami: bool, fact: bool) -> Arc<TypedKnowledge> {
    use Predicate::{Ancestor, Likes, Parent, Prami};
    use Sort::{Object, Person};
    let mut schema = Schema::from([
        (Ancestor, [Person; 2]),
        (Likes, [Person, Object]),
        (Parent, [Person; 2]),
    ]);
    if with_prami {
        schema.insert(Prami, [Person; 2]);
    }
    let domain = Domain::from([
        ("a".into(), Person),
        ("b".into(), Person),
        ("c".into(), Person),
        ("o".into(), Object),
    ]);
    let pattern = |predicate| Pattern {
        predicate,
        args: [Term::Variable(0), Term::Variable(1)],
    };
    let templates = vec![Template {
        source_id: 1,
        variables: vec![Person; 2],
        head: pattern(Ancestor),
        body: vec![pattern(Parent)],
    }];
    let grounded = ground(&schema, &domain, &templates, G).unwrap();
    let mut facts = BTreeSet::from([atom(Parent, "a", "b")]);
    if fact {
        facts.insert(atom(Prami, "a", "b"));
    }
    TypedKnowledge::admit(
        Admission {
            version: 0,
            schema,
            domain,
            templates,
            facts,
            grounded,
        },
        G,
        100,
    )
    .unwrap()
}

#[test]
fn structured_and_controlled_agree_on_ordered_pairs() {
    let k = context(true, true);
    let mut queries = 0;
    for x in ["a", "b", "c"] {
        for y in ["a", "b", "c"] {
            let expected = atom(Predicate::Prami, x, y);
            for (format, source) in [
                (Format::Structured, format!("prami({x},{y})")),
                (Format::ControlledLojban, format!("la .{x}. prami la .{y}.")),
                (
                    Format::ControlledLojban,
                    format!("la .{y}. se prami la .{x}."),
                ),
            ] {
                let compiled = compile(&k, format, &source, source.len()).unwrap();
                assert_eq!(compiled.atom(), &expected);
                assert_eq!(compiled.source(), source);
                assert_eq!(compiled.format(), format);
                match compiled.evaluate(&k, L, L) {
                    Answer::Verified(proof) => {
                        assert_eq!((x, y), ("a", "b"));
                        assert!(k.verify(&expected, &proof, L));
                    }
                    Answer::Nonderived => assert_ne!((x, y), ("a", "b")),
                    Answer::Unknown => panic!("unexpected exhaustion"),
                }
                queries += 1;
            }
        }
    }
    assert_eq!(queries, 27);
    println!("COMPILER_PAIRS cases={queries}");
}

#[test]
fn raw_atom_compilation_and_caller_proof_check_have_different_inputs() {
    use Predicate::Prami;

    let base = context(true, true);
    let format = Format::ControlledLojban;
    let forward = "la .a. prami la .b.";
    let converse = "la .a. se prami la .b.";
    let a = atom(Prami, "a", "b");
    let b = atom(Prami, "b", "a");
    // Both targets are facts in this synthetic context; the answer status
    // alone cannot tell which target was selected.
    let k = base
        .revise(&[logistream_semantic_kernel::Edit::Add(b.clone())], 1)
        .unwrap();

    for (source, expected) in [(forward, &a), (converse, &b)] {
        // Change only the complete positive atom's source.
        let compiled = compile(&k, format, source, 100).unwrap();
        assert_eq!((compiled.source(), compiled.format()), (source, format));
        assert_eq!(compiled.atom(), expected);
        let Answer::Verified(proof) = compiled.evaluate(&k, L, L) else {
            panic!("both synthetic targets must be provable");
        };
        // Hold source and proof fixed; change only the caller's typed Atom.
        // verify does not receive or parse the source.
        for caller in [&a, &b] {
            assert_eq!(k.verify(caller, &proof, L), caller == expected);
        }
    }

    // This is not a question parser: adding the interrogative marker does
    // not produce an Atom, even though the caller can check the bare Atom.
    assert_eq!(
        compile(&k, format, "xu la .a. prami la .b.", 100).unwrap_err(),
        CompileError::Syntax
    );
}

#[test]
fn a_checked_premise_does_not_type_the_caller_or_its_rule() {
    use logistream_semantic_kernel::typed::{check_lowering, GroundError};
    use Predicate::{Likes, Prami};
    use Sort::{Object, Person};

    // Rename the two people in tests/test_faithfulness_attribution_dev.py
    // to a and b. This compiler fixture accepts the premise, but Likes
    // takes a Person and an Object here, not two people.
    let k = context(true, true);
    let p = compile(&k, Format::ControlledLojban, "la .a. prami la .b.", 100).unwrap();
    assert_eq!(p.atom(), &atom(Prami, "a", "b"));
    assert!(matches!(p.evaluate(&k, L, L), Answer::Verified(_)));
    assert_eq!(
        compile(&k, Format::Structured, "likes(a,b)", 100).unwrap_err(),
        CompileError::TypeMismatch
    );

    // Isolate the one ground rule likes(a,b) <- prami(a,b). Change only
    // the second sort of Likes; do not assume a cross-language mapping.
    let domain = Domain::from([
        ("a".into(), Person),
        ("b".into(), Person),
        ("o".into(), Object),
    ]);
    let schema = |s| Schema::from([(Prami, [Person; 2]), (Likes, [Person, s])]);
    let pair = |predicate| Pattern {
        predicate,
        args: [Term::Constant("a".into()), Term::Constant("b".into())],
    };
    let rule = [Template {
        source_id: 1,
        variables: vec![],
        head: pair(Likes),
        body: vec![pair(Prami)],
    }];
    let lowered = ground(&schema(Person), &domain, &rule, G).unwrap();
    assert_eq!(lowered.rules.len(), 1);
    let check = |s| check_lowering(&schema(s), &domain, &rule, &lowered, G);
    assert_eq!(check(Person), Ok(()));
    assert_eq!(check(Object), Err(GroundError::Invalid));
    assert_eq!(
        ground(&schema(Object), &domain, &rule, G),
        Err(GroundError::Invalid)
    );
}

#[test]
fn strict_rejection_and_byte_boundaries() {
    let k = context(true, true);
    use CompileError::{
        MissingSignature, Syntax, TypeMismatch, UnknownConstant, UnsupportedPredicate,
    };
    use Format::{ControlledLojban as C, Structured as S};
    let cases = [
        (S, "", Syntax),
        (S, "prami(a,b) ", Syntax),
        (S, " prami(a,b)", Syntax),
        (S, "prami(a,b)\n", Syntax),
        (S, "prami(a,b)\0", Syntax),
        (S, "prami(a,b,c)", Syntax),
        (S, "prami(a)", Syntax),
        (S, "prami(a, b)", Syntax),
        (S, "prami(あ,b)", Syntax),
        (S, "prami(A,b)", Syntax),
        (S, "prami(a,b)likes(a,o)", Syntax),
        (S, "unknown(a,b)", UnsupportedPredicate),
        (S, "prami(z,b)", UnknownConstant),
        (S, "likes(o,a)", TypeMismatch),
        (S, "prami(a,o)", TypeMismatch),
        (C, "la .a. prami la .b. ", Syntax),
        (C, "la .a. prami la .b.\n", Syntax),
        (C, "la .a. prami la .b. .i", Syntax),
        (C, "la .a. na prami la .b.", Syntax),
        (C, "la .a. se se prami la .b.", Syntax),
        (C, "la .a. prami", Syntax),
        (C, "la .a.  prami la .b.", Syntax),
        (C, "la .a. tavla la .b.", UnsupportedPredicate),
        (C, "la .z. prami la .b.", UnknownConstant),
        (C, "la .o. se prami la .a.", TypeMismatch),
        (C, "prami(a,b)", Syntax),
        (S, "la .a. prami la .b.", Syntax),
    ];
    for (format, text, error) in cases {
        assert_eq!(compile(&k, format, text, 100).unwrap_err(), error);
    }
    let absent = context(false, false);
    assert_eq!(
        compile(&absent, S, "prami(a,b)", 100).unwrap_err(),
        MissingSignature
    );
    for (format, text) in [(S, "prami(a,b)"), (C, "la .a. prami la .b.")] {
        assert!(compile(&k, format, text, text.len()).is_ok());
        assert_eq!(
            compile(&k, format, text, text.len() - 1).unwrap_err(),
            CompileError::InputLimit
        );
    }
    assert_eq!(
        compile(&k, S, "あ", 2).unwrap_err(),
        CompileError::InputLimit
    );
    println!(
        "COMPILER_REJECT cases={} plus byte boundaries",
        cases.len() + 1
    );
}

#[test]
fn explicit_revision_is_atomic_and_context_bound() {
    let k = context(true, false);
    let text = "la .b. se prami la .a.";
    let compiled = compile(&k, Format::ControlledLojban, text, 100).unwrap();
    assert!(matches!(compiled.evaluate(&k, L, L), Answer::Nonderived));
    assert_eq!(
        compiled.commit(&k, EditKind::Delete, 1).unwrap_err(),
        CommitError::Revision(TypedRevisionError::Ground(RevisionError::MissingFact))
    );
    assert_eq!(
        compiled.commit(&k, EditKind::Add, 0).unwrap_err(),
        CommitError::Revision(TypedRevisionError::Ground(RevisionError::Exhausted))
    );
    let other = context(true, true);
    assert_eq!(
        compiled.commit(&other, EditKind::Add, 1).unwrap_err(),
        CommitError::WrongContext
    );
    assert!(matches!(compiled.evaluate(&other, L, L), Answer::Unknown));
    // Structural identity, not Arc pointer equality, is the trust contract.
    let equal = context(true, false);
    let added = compiled.commit(&equal, EditKind::Add, 1).unwrap();
    assert!(matches!(compiled.evaluate(&k, L, L), Answer::Nonderived));
    assert!(matches!(compiled.evaluate(&added, L, L), Answer::Unknown));
    let fresh = compile(&added, Format::Structured, "prami(a,b)", 100).unwrap();
    let Answer::Verified(proof) = fresh.evaluate(&added, L, L) else {
        panic!("expected verified result");
    };
    let removed = fresh.commit(&added, EditKind::Delete, 1).unwrap();
    assert!(!removed.verify(fresh.atom(), &proof, L));
    let fresh = compile(&removed, Format::Structured, "prami(a,b)", 100).unwrap();
    assert!(matches!(fresh.evaluate(&removed, L, L), Answer::Nonderived));
}

#[test]
fn downstream_rule_and_verifier_budget() {
    let k = context(true, false);
    let compiled = compile(&k, Format::Structured, "ancestor(a,b)", 100).unwrap();
    let Answer::Verified(proof) = compiled.evaluate(&k, L, L) else {
        panic!("expected rule proof");
    };
    assert!(k.verify(compiled.atom(), &proof, L));
    let no_fuel = Limits {
        fuel: 0,
        nodes: 100,
    };
    assert!(matches!(compiled.evaluate(&k, no_fuel, L), Answer::Unknown));
    assert!(matches!(compiled.evaluate(&k, L, no_fuel), Answer::Unknown));
    let likes = compile(&k, Format::Structured, "likes(a,o)", 100).unwrap();
    assert!(matches!(likes.evaluate(&k, L, L), Answer::Nonderived));
}

#[test]
fn stream_prefix_and_recovery() {
    use logistream_semantic_kernel::stream::{Decoder, Event};
    let k = context(true, false);
    let valid = b"parent(a,b)\n";
    for prefix in [
        b"\xff\n".as_slice(),
        "語\n".as_bytes(),
        b"parent(a,b)x\n",
        b"\n",
    ] {
        let input = [prefix, valid].concat();
        for split in 0..=input.len() {
            let mut d = Decoder::new(k.clone(), 7, Format::Structured, 11);
            let mut trace = vec![];
            for chunk in [&input[..split], &input[split..]] {
                for &b in chunk {
                    if let Some(e) = d.push(b) {
                        trace.push(match e {
                            Event::Reject => None,
                            Event::Propose(p) => Some(p.candidate().atom().clone()),
                        });
                    }
                    assert!(d.pending() <= 11);
                }
            }
            assert_eq!(trace, vec![None, Some(atom(Predicate::Parent, "a", "b"))]);
            assert!(d.finish().is_none());
        }
    }
    for cap in [0, 10, 11] {
        let mut d = Decoder::new(k.clone(), 7, Format::Structured, cap);
        for &b in &valid[..11] {
            assert!(d.push(b).is_none());
        }
        assert!(matches!(d.finish(), Some(Event::Reject)));
    }
}

#[test]
fn stream_explicit_atomic_admission_and_replay() {
    use logistream_semantic_kernel::stream::{Checkpoint, Decoder, Event, Failure};
    use EditKind::{Add, Delete};
    let f = Format::Structured;
    let base = Checkpoint {
        knowledge: context(true, false),
        epoch: 7,
        position: 0,
    };
    let propose = |s: &Checkpoint| {
        let mut d = Decoder::new(s.knowledge.clone(), s.epoch, f, 11);
        match b"parent(b,c)\n".iter().find_map(|&b| d.push(b)) {
            Some(Event::Propose(p)) => p,
            _ => panic!(),
        }
    };
    let p = propose(&base);
    assert!(matches!(
        p.candidate().evaluate(&base.knowledge, L, L),
        Answer::Nonderived
    ));
    assert_eq!(base.admit(&[(Add, &p)], 0).unwrap_err(), Failure::Exhausted);
    assert_eq!(
        base.admit(&[(Add, &p), (Delete, &p), (Delete, &p)], 3)
            .unwrap_err(),
        Failure::Invalid
    );
    let changed = Checkpoint {
        epoch: 8,
        ..base.clone()
    };
    assert_eq!(changed.admit(&[(Add, &p)], 1).unwrap_err(), Failure::Stale);
    let next = base.admit(&[(Add, &p)], 1).unwrap();
    assert_eq!(next.admit(&[(Delete, &p)], 1).unwrap_err(), Failure::Stale);
    let q = propose(&next);
    let Answer::Verified(proof) = q.candidate().evaluate(&next.knowledge, L, L) else {
        panic!()
    };
    let last = next.admit(&[(Delete, &q)], 1).unwrap();
    assert!(!last.knowledge.verify(q.candidate().atom(), &proof, L));
    let records = [
        (1, 7, Add, f, "parent(b,c)"),
        (2, 7, Delete, f, "parent(b,c)"),
    ];
    assert_eq!(
        base.replay(2, &records, 2, 11).unwrap().knowledge,
        last.knowledge
    );
    assert_eq!(
        next.replay(2, &records[1..], 1, 11).unwrap().knowledge,
        last.knowledge
    );
    for partial in [&records[..1], &records[1..]] {
        assert_eq!(
            base.replay(2, partial, 2, 11).unwrap_err(),
            Failure::MissingHistory
        );
    }
    assert_eq!(
        base.replay(2, &records, 1, 11).unwrap_err(),
        Failure::Exhausted
    );
    assert_eq!(
        base.replay(2, &records, 2, 10).unwrap_err(),
        Failure::Invalid
    );
}

#[test]
fn stream_matches_complete_frame_oracle() {
    use logistream_semantic_kernel::stream::{Decoder, Event};
    let k = context(true, false);
    let mut cases = 0;
    let mut bytes = 0;
    let mut peak = 0;
    for format in [Format::Structured, Format::ControlledLojban] {
        for cap in [0, 11, 24, 256] {
            let mut d = Decoder::new(k.clone(), 1, format, cap);
            for frame in [
                b"parent(a,b)".as_slice(),
                b"la .b. se prami la .a.",
                b"la .a. prami la .b.",
                b"parent(a,z)",
                b"parent(a,b)\r",
                b"",
                b"\xf0\x90",
                &[b'x'; 4096],
            ] {
                let oracle = std::str::from_utf8(frame)
                    .ok()
                    .and_then(|s| compile(&k, format, s, cap).ok());
                for &byte in frame {
                    assert!(d.push(byte).is_none());
                    assert!(d.pending() <= cap);
                    peak = peak.max(d.pending());
                }
                match (oracle, d.push(b'\n')) {
                    (Some(a), Some(Event::Propose(p))) => {
                        assert_eq!(a.atom(), p.candidate().atom())
                    }
                    (None, Some(Event::Reject)) => {}
                    _ => panic!("frame mismatch"),
                }
                cases += 1;
                bytes += frame.len() + 1;
            }
        }
    }
    println!(
        "LF comparison: {cases} frames, {bytes} bytes, {peak} peak pending bytes, zero spills"
    );
}
