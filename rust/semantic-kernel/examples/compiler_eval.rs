//! Local evaluation bridge. Receives inputs only, never reference labels.
use logistream_semantic_kernel::compiler::{compile, Answer, Format};
use logistream_semantic_kernel::typed::{
    ground, Admission, Domain, GroundLimits, Pattern, Schema, Sort, Template, Term, TypedKnowledge,
};
use logistream_semantic_kernel::{Atom, Limits, Predicate};
use std::collections::BTreeSet;
use std::io::{self, BufRead};
use std::sync::Arc;

fn context(name: &str) -> Arc<TypedKnowledge> {
    use Predicate::{Ancestor, Likes, Parent, Prami};
    use Sort::{Object, Person};
    let mut schema = Schema::from([
        (Ancestor, [Person; 2]),
        (Parent, [Person; 2]),
        (Likes, [Person, Object]),
    ]);
    let mut facts = BTreeSet::from([Atom::new(Parent, "a", "b").unwrap()]);
    match name {
        "symmetric" => {
            schema.insert(Prami, [Person; 2]);
            facts.insert(Atom::new(Prami, "a", "b").unwrap());
        }
        "asymmetric" => {
            schema.insert(Prami, [Person, Object]);
            facts.insert(Atom::new(Prami, "b", "o").unwrap());
        }
        "missing" => {}
        _ => panic!("unknown context"),
    }
    let domain = Domain::from([
        ("a".into(), Person),
        ("b".into(), Person),
        ("c".into(), Person),
        ("o".into(), Object),
        ("long_name_123".into(), Person),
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
    let g = GroundLimits {
        fuel: 10_000,
        rules: 100,
    };
    let grounded = ground(&schema, &domain, &templates, g).unwrap();
    TypedKnowledge::admit(
        Admission {
            version: 0,
            schema,
            domain,
            templates,
            facts,
            grounded,
        },
        g,
        100,
    )
    .unwrap()
}

fn decode(text: &str) -> String {
    if text == "-" {
        return String::new();
    }
    assert!(text.is_ascii() && text.len() % 2 == 0 && text.len() <= 8192);
    let bytes = (0..text.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&text[i..i + 2], 16).unwrap())
        .collect();
    String::from_utf8(bytes).unwrap()
}

fn main() {
    let contexts = [
        context("symmetric"),
        context("asymmetric"),
        context("missing"),
    ];
    let limits = Limits {
        fuel: 1000,
        nodes: 100,
    };
    for line in io::stdin().lock().lines() {
        let line = line.unwrap();
        let fields: Vec<_> = line.split_ascii_whitespace().collect();
        assert_eq!(fields.len(), 3);
        let k = match fields[0] {
            "symmetric" => &contexts[0],
            "asymmetric" => &contexts[1],
            "missing" => &contexts[2],
            _ => panic!("unknown context"),
        };
        let format = match fields[1] {
            "S" => Format::Structured,
            "C" => Format::ControlledLojban,
            _ => panic!("unknown format"),
        };
        match compile(k, format, &decode(fields[2]), 256) {
            Err(error) => println!("REJECT\t{error:?}"),
            Ok(candidate) => {
                let status = match candidate.evaluate(k, limits, limits) {
                    Answer::Verified(proof) => {
                        assert!(k.verify(candidate.atom(), &proof, limits));
                        "VERIFIED"
                    }
                    Answer::Nonderived => "NONDERIVED",
                    Answer::Unknown => "UNKNOWN",
                };
                println!("ACCEPT\t{}\t{status}", candidate.atom().as_text());
            }
        }
    }
}
