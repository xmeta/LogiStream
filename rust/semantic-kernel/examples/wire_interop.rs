//! Test-only transport; not a public untrusted-input service.
use logistream_semantic_kernel::typed::{
    decode_typed, encode_typed, ground, Admission, Domain, GroundLimits, Pattern, Schema, Sort,
    Template, Term, TypedKnowledge, TypedProof,
};
use logistream_semantic_kernel::wire::{self, WireLimits};
use logistream_semantic_kernel::{Atom, Predicate, Proof, Step};
use std::collections::BTreeSet;
use std::fmt::Write;
use std::io::{self, BufRead};
use std::sync::Arc;

const W: WireLimits = WireLimits {
    bytes: 16_384,
    nodes: 20,
    references: 20,
    fuel: 100,
};
const G: GroundLimits = GroundLimits {
    fuel: 10_000,
    rules: 100,
};

fn a(p: Predicate, x: &str, y: &str) -> Atom {
    Atom::new(p, x, y).unwrap()
}

fn constant(s: &str) -> Term {
    Term::Constant(s.into())
}

fn context(variant: &str) -> Arc<TypedKnowledge> {
    use Predicate::{Ancestor, Likes, Parent, Prami};
    use Sort::{Entity, Object, Person};
    let schema = Schema::from([
        (Ancestor, [Person; 2]),
        (Likes, [Person, Object]),
        (Parent, [Person; 2]),
        (Prami, [Entity; 2]),
    ]);
    let mut domain = Domain::from([
        ("a".into(), Person),
        ("b".into(), Person),
        ("e".into(), Entity),
        ("o".into(), Object),
    ]);
    if variant == "domain" {
        domain.insert("p".into(), Object);
    }
    let body = Pattern {
        predicate: Parent,
        args: [Term::Variable(0), constant("b")],
    };
    let first = Template {
        source_id: if variant == "source" { 13 } else { 11 },
        variables: vec![Person],
        head: Pattern {
            predicate: Likes,
            args: [Term::Variable(0), constant("o")],
        },
        body: vec![body.clone(), body],
    };
    let mut second = first.clone();
    second.source_id = 12;
    let mut templates = vec![
        first,
        second,
        Template {
            source_id: 22,
            variables: vec![],
            head: Pattern {
                predicate: Prami,
                args: [constant("e"), constant("e")],
            },
            body: vec![Pattern {
                predicate: Ancestor,
                args: [constant("a"), constant("b")],
            }],
        },
    ];
    let mut grounded = ground(&schema, &domain, &templates, G).unwrap();
    match variant {
        "templates" => templates.swap(0, 1),
        "origins" => grounded.origins.swap(0, 2),
        "rules" => {
            grounded.rules.swap(0, 1);
            grounded.origins.swap(0, 1);
        }
        _ => {}
    }
    let mut facts = BTreeSet::from([
        a(Ancestor, "a", "b"),
        a(Likes, "b", "o"),
        a(Parent, "a", "b"),
    ]);
    if variant == "facts" {
        facts.remove(&a(Likes, "b", "o"));
    }
    TypedKnowledge::admit(
        Admission {
            version: if variant == "version" { 8 } else { 7 },
            schema,
            domain,
            templates,
            facts,
            grounded,
        },
        G,
        10,
    )
    .unwrap()
}

fn query() -> Atom {
    a(Predicate::Likes, "a", "o")
}

fn fixture(k: &Arc<TypedKnowledge>) -> TypedProof {
    use Predicate::{Ancestor, Likes, Parent, Prami};
    TypedProof {
        knowledge: Arc::clone(k),
        ground: Proof {
            snapshot: Arc::clone(k.snapshot()),
            steps: vec![
                Step::Fact(a(Ancestor, "a", "b")),
                Step::Fact(a(Likes, "b", "o")),
                Step::Fact(a(Parent, "a", "b")),
                Step::Rule {
                    atom: a(Prami, "e", "e"),
                    rule: 4,
                    premises: vec![0],
                },
                Step::Rule {
                    atom: query(),
                    rule: 0,
                    premises: vec![2, 2],
                },
            ],
        },
    }
}

fn hex(bytes: &[u8]) -> String {
    let mut text = String::new();
    for byte in bytes {
        write!(&mut text, "{byte:02x}").unwrap();
    }
    text
}

fn unhex(s: &str) -> Vec<u8> {
    if s == "-" {
        return Vec::new();
    }
    assert!(s.is_ascii() && s.len() % 2 == 0 && s.len() <= 2 * W.bytes);
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap())
        .collect()
}

fn main() {
    let base = context("base");
    let proof = fixture(&base);
    let ground = wire::encode(base.snapshot(), &query(), &proof.ground, W).unwrap();
    let typed = encode_typed(&base, &query(), &proof, W).unwrap();
    println!("GROUND {}", hex(&ground));
    println!("TYPED {}", hex(&typed));
    let variants = [
        "base",
        "source",
        "domain",
        "templates",
        "origins",
        "rules",
        "facts",
        "version",
    ];
    let contexts: Vec<_> = variants.iter().map(|name| context(name)).collect();
    for line in io::stdin().lock().lines() {
        let line = line.unwrap();
        let fields: Vec<_> = line.split_whitespace().collect();
        assert_eq!(fields.len(), 8);
        let k = &contexts[variants.iter().position(|v| *v == fields[1]).unwrap()];
        let q = match fields[2] {
            "good" => query(),
            "wrong" => a(Predicate::Parent, "a", "b"),
            _ => panic!("unknown query"),
        };
        let limits = WireLimits {
            bytes: fields[3].parse().unwrap(),
            nodes: fields[4].parse().unwrap(),
            references: fields[5].parse().unwrap(),
            fuel: fields[6].parse().unwrap(),
        };
        let bytes = unhex(fields[7]);
        let accepted = match fields[0] {
            "ground" => wire::decode_verified(k.snapshot(), &q, &bytes, limits).is_ok(),
            "typed" => decode_typed(k, &q, &bytes, limits).is_ok(),
            _ => panic!("unknown kind"),
        };
        println!("{}", if accepted { "ACCEPT" } else { "REJECT" });
    }
}
