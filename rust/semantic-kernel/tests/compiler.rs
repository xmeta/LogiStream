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
                (
                    Format::ControlledLojban,
                    format!("la .{x}. prami la .{y}."),
                ),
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
fn strict_rejection_and_byte_boundaries() {
    let k = context(true, true);
    use CompileError::{MissingSignature, Syntax, TypeMismatch, UnknownConstant, UnsupportedPredicate};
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
    println!("COMPILER_REJECT cases={} plus byte boundaries", cases.len() + 1);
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
    let no_fuel = Limits { fuel: 0, nodes: 100 };
    assert!(matches!(compiled.evaluate(&k, no_fuel, L), Answer::Unknown));
    assert!(matches!(compiled.evaluate(&k, L, no_fuel), Answer::Unknown));
    let likes = compile(&k, Format::Structured, "likes(a,o)", 100).unwrap();
    assert!(matches!(likes.evaluate(&k, L, L), Answer::Nonderived));
}
