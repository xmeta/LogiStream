//! Stage-1 counterexamples of docs/lean-admission-contract.md (L-IDs). Cases
//! that need a Lean kernel replay (L8, L14, L17, L21-L24) belong to stage 2.
use logistream_semantic_kernel::epistemic::{Theory, TrustedKernel};
use logistream_semantic_kernel::lean::*;
use logistream_semantic_kernel::{Atom, Predicate, Rule};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::OnceLock;

fn kernel() -> &'static TrustedKernel {
    static K: OnceLock<TrustedKernel> = OnceLock::new();
    K.get_or_init(|| TrustedKernel::bootstrap().unwrap())
}
fn at(p: Predicate, x: &str, y: &str) -> Atom {
    Atom::new(p, x, y).unwrap()
}
fn parent(x: &str, y: &str) -> Atom {
    at(Predicate::Parent, x, y)
}
fn ancestor(x: &str, y: &str) -> Atom {
    at(Predicate::Ancestor, x, y)
}
fn theory() -> Theory {
    let rule = Rule::new(ancestor("a", "b"), vec![parent("a", "b")]).unwrap();
    kernel()
        .theory([parent("a", "b")].into(), vec![rule])
        .unwrap()
}
const SHA: &str = "0000000000000000000000000000000000000000000000000000000000000000";
fn limits() -> Limits {
    Limits {
        wall_ms: 10_000,
        memory_bytes: 1 << 30,
        heartbeats: 200_000,
        output_bytes: 1 << 20,
    }
}
fn profile(t: &Theory, standard: &[&str]) -> LeanProfile {
    LeanProfile::new(
        kernel(),
        t,
        "leanprover/lean4:v4.0.0",
        SHA,
        BTreeMap::new(),
        standard,
        limits(),
    )
    .unwrap()
}
const ARTIFACT_MODULE: &str = "Proofs.Q";

fn module(t: &Theory, h: &[Atom]) -> String {
    generate(t, &ancestor("a", "b"), h).module().to_string()
}

fn artifact(t: &Theory) -> String {
    artifact_with(t, &[])
}

fn artifact_with(t: &Theory, h: &[Atom]) -> String {
    format!(
        "import {}\n\ntheorem Proofs.q : True := trivial\n",
        module(t, h)
    )
}

fn envelope(t: &Theory, q: &Atom, h: &[Atom], art: &str) -> LeanEnvelope {
    let g = generate(t, q, h);
    LeanEnvelope {
        theory: t.id().value(),
        toolchain: "leanprover/lean4:v4.0.0".into(),
        toolchain_sha256: SHA.into(),
        dependencies: BTreeMap::new(),
        prelude_sha256: sha256_hex(g.prelude().as_bytes()),
        statement: g.statement().to_string(),
        statement_sha256: sha256_hex(g.statement().as_bytes()),
        artifact_module: ARTIFACT_MODULE.into(),
        artifact_sha256: sha256_hex(art.as_bytes()),
        theorem: "Proofs.q".into(),
        check: "LogiStreamCheck.check".into(),
    }
}

fn report(axioms: &[&str]) -> String {
    let list: Vec<String> = axioms.iter().map(|a| format!("\"{a}\"")).collect();
    format!(
        "{{\"envelope\":\"@digest@\",\"check\":\"LogiStreamCheck.check\",\"status\":\"ok\",\"sorry\":false,\"axioms\":[{}],\"heartbeats\":10}}",
        list.join(",")
    )
}

fn judged(t: &Theory, p: &LeanProfile, h: &[Atom], rep: &str) -> AuditVerdict {
    let q = ancestor("a", "b");
    let art = artifact_with(t, h);
    let env = envelope(t, &q, h, &art);
    let checked = check_envelope(t, p, &q, h, &env, art.as_bytes()).unwrap();
    judge(
        &checked,
        &rep.replace("@digest@", checked.envelope_sha256()),
    )
}

#[test]
fn sha256_vectors() {
    assert_eq!(
        sha256_hex(b""),
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    );
    assert_eq!(
        sha256_hex(b"abc"),
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    );
    assert_eq!(
        sha256_hex(b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"),
        "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
    );
}

#[test]
fn generated_prelude_and_statement_are_deterministic() {
    let t = theory();
    let g = generate(&t, &ancestor("a", "b"), &[parent("b", "c")]);
    let m = g.module().to_string();
    assert!(m.starts_with(&format!("LogiStream.T{}.U", t.id().value())));
    // Another constant universe never reuses the module name.
    assert_ne!(m, module(&t, &[]));
    assert_eq!(g, generate(&t, &ancestor("a", "b"), &[parent("b", "c")]));
    assert!(g.prelude().contains("  | c_a\n  | c_b\n  | c_c\n"));
    assert!(g
        .prelude()
        .contains(&format!("axiom ax_0 : {m}.parent {m}.C.c_a {m}.C.c_b\n")));
    assert!(g.prelude().contains(&format!(
        "axiom rule_0 : {m}.parent {m}.C.c_a {m}.C.c_b → {m}.ancestor {m}.C.c_a {m}.C.c_b\n"
    )));
    assert_eq!(
        g.statement(),
        format!("{m}.parent {m}.C.c_b {m}.C.c_c → {m}.ancestor {m}.C.c_a {m}.C.c_b")
    );
    let file = check_file(&g, ARTIFACT_MODULE, "Proofs.q", "LogiStreamCheck.check").unwrap();
    assert!(file.ends_with(&format!(
        "theorem LogiStreamCheck.check : {} := Proofs.q\n",
        g.statement()
    )));
    // Names are structured identifiers; no source fragment can be spliced in.
    assert!(check_file(&g, ARTIFACT_MODULE, "Proofs.q := sorry --", "c").is_none());
    // Keywords are not names: `theorem=sorry` must not produce `:= sorry`.
    for bad in ["sorry", "by", "fun", "_", "Proofs.sorry"] {
        assert!(
            check_file(&g, ARTIFACT_MODULE, bad, "C.check").is_none(),
            "{bad}"
        );
    }
}

#[test]
fn l1_l2_consistent_reports_are_not_admissions() {
    let t = theory();
    let p = profile(&t, &[]);
    let m = module(&t, &[]);
    let ax = format!("{m}.ax_0");
    let rule = format!("{m}.rule_0");
    let AuditVerdict::Consistent {
        axioms,
        empirical,
        rules,
        ..
    } = judged(&t, &p, &[], &report(&[&ax, &rule]))
    else {
        panic!("L1")
    };
    assert_eq!(axioms, BTreeSet::from([parent("a", "b")]));
    assert_eq!(rules, vec![(ancestor("a", "b"), vec![parent("a", "b")])]);
    assert!(empirical.is_empty());
    // L2: a hypothesis that is not a theory axiom stays an empirical premise.
    let h = [parent("b", "c")];
    let rule = format!("{}.rule_0", module(&t, &h));
    let AuditVerdict::Consistent { empirical, .. } = judged(&t, &p, &h, &report(&[&rule])) else {
        panic!("L2")
    };
    assert_eq!(empirical, BTreeSet::from([parent("b", "c")]));
}

#[test]
fn l2_l7_same_empirical_set_does_not_identify_the_statement() {
    let t = theory();
    let p = profile(&t, &[]);
    let q = ancestor("a", "b");
    let x = parent("b", "c");
    let y = parent("c", "b");
    let h = [x.clone(), y.clone()];
    // Same synthetic artifact, prelude, and recorded dependencies throughout.
    // This exercises record binding, not the Lean type of the artifact.
    let art = artifact_with(&t, &h);
    let env = envelope(&t, &q, &h, &art);
    let checked = check_envelope(&t, &p, &q, &h, &env, art.as_bytes()).unwrap();
    let original = report(&[]).replace("@digest@", checked.envelope_sha256());
    let timeout = original.replace(r#""status":"ok""#, r#""status":"timeout""#);
    let verdict = judge(&checked, &original);
    assert!(matches!(
        &verdict,
        AuditVerdict::Consistent { empirical, .. } if empirical == &BTreeSet::from(h.clone())
    ));
    assert_eq!(
        judge(&checked, &timeout),
        AuditVerdict::Rejected(LeanReject::Exhausted)
    );

    for changed in [
        vec![y.clone(), x.clone()],
        vec![x.clone(), y.clone(), x.clone()],
        vec![x, y, parent("a", "b")], // an axiom, not an empirical premise
    ] {
        assert_eq!(
            check_envelope(&t, &p, &q, &changed, &env, art.as_bytes()).err(),
            Some(LeanReject::Mismatch)
        );
        let fresh = envelope(&t, &q, &changed, &art);
        assert_eq!(fresh.prelude_sha256, env.prelude_sha256);
        let other = check_envelope(&t, &p, &q, &changed, &fresh, art.as_bytes()).unwrap();
        for stale in [&original, &timeout] {
            assert_eq!(
                judge(&other, stale),
                AuditVerdict::Rejected(LeanReject::Invalid)
            );
        }
        let rebound = report(&[]).replace("@digest@", other.envelope_sha256());
        assert_eq!(judge(&other, &rebound), verdict);
    }
}

#[test]
fn l3_l4_l6_forbidden_or_foreign_axioms() {
    let t = theory();
    let p = profile(&t, &[]);
    for bad in [
        "sorryAx",
        "Proofs.myAxiom",
        "Lean.ofReduceBool",
        "Lean.trustCompiler",
    ] {
        assert_eq!(
            judged(&t, &p, &[], &report(&[bad])),
            AuditVerdict::Rejected(LeanReject::Invalid),
            "{bad}"
        );
    }
    let sorry = report(&[]).replace("\"sorry\":false", "\"sorry\":true");
    assert_eq!(
        judged(&t, &p, &[], &sorry),
        AuditVerdict::Rejected(LeanReject::Invalid)
    );
    // Same prelude axiom name from another theory is foreign here.
    let other = theory();
    let foreign = format!("{}.ax_0", module(&other, &[]));
    assert_eq!(
        judged(&t, &p, &[], &report(&[&foreign])),
        AuditVerdict::Rejected(LeanReject::Invalid)
    );
}

#[test]
fn l5_standard_axioms_need_the_profile() {
    let t = theory();
    let strict = profile(&t, &[]);
    let classical = profile(&t, &["Classical.choice", "propext"]);
    let rep = report(&["Classical.choice"]);
    assert_eq!(
        judged(&t, &strict, &[], &rep),
        AuditVerdict::Rejected(LeanReject::Invalid)
    );
    let AuditVerdict::Consistent { standard, .. } = judged(&t, &classical, &[], &rep) else {
        panic!("L5")
    };
    assert_eq!(standard, BTreeSet::from(["Classical.choice".to_string()]));
    assert!(LeanProfile::new(
        kernel(),
        &t,
        "x",
        SHA,
        BTreeMap::new(),
        &["funext"],
        limits()
    )
    .is_none());
}

fn mismatch(t: &Theory, p: &LeanProfile, env: &LeanEnvelope, art: &str) -> bool {
    check_envelope(t, p, &ancestor("a", "b"), &[], env, art.as_bytes()).err()
        == Some(LeanReject::Mismatch)
}

#[test]
fn l7_l9_l10_l11_envelope_mismatches() {
    let t = theory();
    let p = profile(&t, &[]);
    let q = ancestor("a", "b");
    let art = artifact(&t);
    let good = envelope(&t, &q, &[], &art);
    assert!(check_envelope(&t, &p, &q, &[], &good, art.as_bytes()).is_ok());
    // L7: another statement, with or without a matching hash.
    let other = generate(&t, &ancestor("a", "c"), &[])
        .statement()
        .to_string();
    let mut e = good.clone();
    e.statement = other.clone();
    assert!(mismatch(&t, &p, &e, &art));
    e.statement_sha256 = sha256_hex(other.as_bytes());
    assert!(mismatch(&t, &p, &e, &art));
    // L9: toolchain name or hash.
    let mut e = good.clone();
    e.toolchain = "leanprover/lean4:v4.1.0".into();
    assert!(mismatch(&t, &p, &e, &art));
    let mut e = good.clone();
    e.toolchain_sha256 = SHA.replace('0', "1");
    assert!(mismatch(&t, &p, &e, &art));
    // L10: an extra dependency, or an import outside the profile.
    let mut e = good.clone();
    e.dependencies.insert("Mathlib".into(), SHA.into());
    assert!(mismatch(&t, &p, &e, &art));
    let m = module(&t, &[]);
    for extra in [
        format!("import Mathlib\n{art}"),
        format!("{art}import Mathlib\n"),
        format!("import\tMathlib\n{art}"),
        format!("import {m}\nimport\nMathlib\n"),
        format!("/- -/ import Mathlib\n{art}"),
        format!("public import Mathlib\n{art}"),
        format!("import {m} Mathlib\n"),
    ] {
        let mut e = good.clone();
        e.artifact_sha256 = sha256_hex(extra.as_bytes());
        assert!(mismatch(&t, &p, &e, &extra), "{extra}");
    }
    // Names inside the prelude namespace or an allowed dependency are refused.
    for (field, name) in [
        ("theorem", "LogiStream.q"),
        ("check", "LogiStream.T1.check"),
    ] {
        let mut e = good.clone();
        match field {
            "theorem" => e.theorem = name.into(),
            _ => e.check = name.into(),
        }
        assert!(mismatch(&t, &p, &e, &art), "{name}");
    }
    // L11: tampered artifact bytes.
    assert!(mismatch(&t, &p, &good, &format!("{art}-- x\n")));
}

#[test]
fn l12_limits_reject_without_partial_acceptance() {
    let t = theory();
    let p = profile(&t, &[]);
    for rep in [
        report(&[]).replace("\"status\":\"ok\"", "\"status\":\"timeout\""),
        report(&[]).replace("\"status\":\"ok\"", "\"status\":\"limit\""),
        report(&[]).replace("\"heartbeats\":10", "\"heartbeats\":200001"),
        // Exhausted wins over a simultaneous error.
        report(&[])
            .replace("\"heartbeats\":10", "\"heartbeats\":200001")
            .replace("\"status\":\"ok\"", "\"status\":\"error\""),
    ] {
        assert_eq!(
            judged(&t, &p, &[], &rep),
            AuditVerdict::Rejected(LeanReject::Exhausted)
        );
    }
}

#[test]
fn l13_wrong_or_recreated_theory() {
    let a = theory();
    let b = theory(); // same content, new ID
    let pa = profile(&a, &[]);
    let pb = profile(&b, &[]);
    let q = ancestor("a", "b");
    let art = artifact(&a);
    let env = envelope(&a, &q, &[], &art);
    assert_eq!(
        check_envelope(&b, &pb, &q, &[], &env, art.as_bytes()).err(),
        Some(LeanReject::WrongTheory)
    );
    assert_eq!(
        check_envelope(&b, &pa, &q, &[], &env, art.as_bytes()).err(),
        Some(LeanReject::WrongTheory)
    );
}

#[test]
fn l16_prelude_redeclaration_is_refused_in_stage1() {
    let t = theory();
    let p = profile(&t, &[]);
    let q = ancestor("a", "b");
    let m = module(&t, &[]);
    for body in [
        format!("namespace {m}\naxiom extra : False\nend {m}\n"),
        "namespace LogiStream\nnamespace T1\naxiom extra : False\nend T1\nend LogiStream\n".into(),
        format!("axiom {m}.extra : False\n"),
        "theorem _root_.LogiStream.x : True := trivial\n".into(),
    ] {
        let art = format!("{}{body}", artifact(&t));
        let env = envelope(&t, &q, &[], &art);
        assert_eq!(
            check_envelope(&t, &p, &q, &[], &env, art.as_bytes()).err(),
            Some(LeanReject::Mismatch),
            "{body}"
        );
    }
    // Referring to prelude names is allowed.
    let art = format!(
        "{}theorem Proofs.r : True := by exact trivial -- {m}.ax_0\n",
        artifact(&t)
    );
    let env = envelope(&t, &q, &[], &art);
    assert!(check_envelope(&t, &p, &q, &[], &env, art.as_bytes()).is_ok());
}

#[test]
fn l19_names_are_injective_and_keyword_free() {
    let rule = Rule::new(
        at(Predicate::Likes, "fun", "c_x"),
        vec![at(Predicate::Likes, "x", "fun")],
    )
    .unwrap();
    let t = kernel().theory(BTreeSet::new(), vec![rule]).unwrap();
    let g = generate(&t, &at(Predicate::Likes, "fun", "x"), &[]);
    for c in ["c_fun", "c_c_x", "c_x"] {
        assert_eq!(g.prelude().matches(&format!("  | {c}\n")).count(), 1, "{c}");
    }
    assert!(!g.prelude().contains("  | fun\n"));
}

#[test]
fn l20_malformed_reports() {
    let t = theory();
    let p = profile(&t, &[]);
    for rep in [
        String::new(),
        "{}".into(),
        report(&[]).replace("}", ",\"extra\":1}"),
        report(&[]).replace(
            "\"check\":\"LogiStreamCheck.check\"",
            "\"check\":\"Other.check\"",
        ),
        report(&[]).replace("\"status\":\"ok\"", "\"status\":\"error\""),
        report(&["Proofs.dup", "Proofs.dup"]),
        format!("{} trailing", report(&[])),
        "{\"check\":\"a\",\"check\":\"a\"}".into(),
        report(&[]).replace("10", "1.5"),
    ] {
        assert_eq!(
            judged(&t, &p, &[], &rep),
            AuditVerdict::Rejected(LeanReject::Invalid),
            "{rep}"
        );
    }
    assert!(parse_envelope("theory=1\ntheory=1").is_none());
    let form_feed = report(&[]).replacen('{', "{\u{c}", 1);
    assert_eq!(
        judged(&t, &p, &[], &form_feed),
        AuditVerdict::Rejected(LeanReject::Invalid)
    );
    assert!(parse_envelope("unknown=1").is_none());
}

#[test]
fn envelope_text_roundtrip() {
    let t = theory();
    let q = ancestor("a", "b");
    let art = artifact(&t);
    let env = envelope(&t, &q, &[], &art);
    let text = format!(
        "theory={}\ntoolchain={}\ntoolchain_sha256={}\ndependency=Std {SHA}\nprelude_sha256={}\nstatement={}\nstatement_sha256={}\nartifact_module={}\nartifact_sha256={}\ntheorem={}\ncheck={}\n",
        env.theory, env.toolchain, env.toolchain_sha256, env.prelude_sha256, env.statement,
        env.statement_sha256, env.artifact_module, env.artifact_sha256, env.theorem, env.check
    );
    let parsed = parse_envelope(&text).unwrap();
    assert_eq!(
        parsed.dependencies.get("Std").map(String::as_str),
        Some(SHA)
    );
    assert_eq!(parsed.statement, env.statement);
    assert!(parse_envelope(&text.replace("check=", "chk=")).is_none());
    let plus = text.replacen(
        &format!("theory={}", env.theory),
        &format!("theory=+{}", env.theory),
        1,
    );
    assert!(parse_envelope(&plus).is_none());
}

#[test]
fn audit_records_bind_the_envelope_and_policy() {
    let t = theory();
    let q = ancestor("a", "b");
    let art = artifact(&t);
    let env = envelope(&t, &q, &[], &art);
    let p = profile(&t, &[]);
    let checked = check_envelope(&t, &p, &q, &[], &env, art.as_bytes()).unwrap();
    let rep = report(&[]).replace("@digest@", checked.envelope_sha256());
    assert!(matches!(
        judge(&checked, &rep),
        AuditVerdict::Consistent { .. }
    ));
    let invalid = AuditVerdict::Rejected(LeanReject::Invalid);
    assert_eq!(
        judge(&checked, &rep.replace(checked.envelope_sha256(), "")),
        invalid
    );
    assert_eq!(
        judge(
            &checked,
            &report(&[]).replace(r#""envelope":"@digest@","#, "")
        ),
        invalid
    );
    let mut changed = env.clone();
    changed.theorem = "Proofs.other".into();
    let other = check_envelope(&t, &p, &q, &[], &changed, art.as_bytes()).unwrap();
    assert_eq!(judge(&other, &rep), invalid);
    let limited = LeanProfile::new(
        kernel(),
        &t,
        &env.toolchain,
        SHA,
        BTreeMap::new(),
        &[],
        Limits {
            heartbeats: 9,
            ..limits()
        },
    )
    .unwrap();
    let classical = profile(&t, &["Classical.choice"]);
    for other_profile in [&limited, &classical] {
        let other = check_envelope(&t, other_profile, &q, &[], &env, art.as_bytes()).unwrap();
        assert_eq!(judge(&other, &rep), invalid);
    }
    assert_eq!(
        judged(&t, &limited, &[], &report(&[])),
        AuditVerdict::Rejected(LeanReject::Exhausted)
    );
}

#[test]
fn artifacts_that_run_code_while_compiled_are_refused() {
    let t = theory();
    let p = profile(&t, &[]);
    let q = ancestor("a", "b");
    let m = module(&t, &[]);
    for body in [
        "#eval IO.println \"x\"",
        "#eval! (pure () : IO Unit)",
        "macro \"x\" : term => `(trivial)",
        "theorem Proofs.q : True := by native_decide",
        "theorem Proofs.q : True := by decide +native",
        "theorem Proofs.q : True := Lean.ofReduceBool _ _ rfl",
        "set_option maxHeartbeats 0 in",
        "@[implemented_by f] def g : Nat := 0",
        "unsafe def f : Nat := 0",
        "initialize pure ()",
        "notation \"x\" => True",
        "-- #eval inside a comment is refused too",
        // No separator is needed before or after these tokens.
        "#evalIO.println \"x\"",
        "def n := 1macro \"x\" : term => `(True)",
        r#"def c : Char := '\n'macro "x" : term => `(True)"#,
        r"def c : Char := '\x41'set_option maxHeartbeats 0",
        // Terms that elaboration evaluates as a tactic's syntax.
        "theorem Proofs.r (h : autoParam True s) : True := h",
        "def s : Lean.Syntax := .missing",
        // The option of `decide +native`, set by position.
        "theorem Proofs.r : True := by decide (config := ⟨false, true, false, false⟩)",
        // Escaped names, which can hold spaces, line breaks and `✝`.
        "axiom «Proofs.x\n✝» : False",
        "theorem Proofs.«r» : True := trivial",
        // Other commands that extend the syntax or run code.
        "binder_predicate x \" ≻ \" y:term => `($x > $y)",
        "simproc f (_ + _) := fun _ => pure .continue",
        "theorem Proofs.r : True := by run_tac pure ()",
        "def s := include_str \"/etc/passwd\"",
        "def s := by_elab pure (Lean.mkNatLit 0)",
    ] {
        let art = format!("import {m}\n\n{body}\ntheorem Proofs.q : True := trivial\n");
        let env = envelope(&t, &q, &[], &art);
        assert_eq!(
            check_envelope(&t, &p, &q, &[], &env, art.as_bytes()).err(),
            Some(LeanReject::Mismatch),
            "{body}"
        );
    }
    // Words that only contain a listed word are names, not commands.
    let art = format!("import {m}\n\ntheorem Proofs.macros_ok : True := trivial\ntheorem Proofs.q : True := trivial\n");
    let env = envelope(&t, &q, &[], &art);
    assert!(check_envelope(&t, &p, &q, &[], &env, art.as_bytes()).is_ok());
}

#[test]
fn attributes_are_limited_to_the_allow_list() {
    let t = theory();
    let p = profile(&t, &[]);
    let q = ancestor("a", "b");
    let m = module(&t, &[]);
    let check = |body: &str| {
        let art = format!("import {m}\n\n{body}\ntheorem Proofs.q : True := trivial\n");
        let env = envelope(&t, &q, &[], &art);
        check_envelope(&t, &p, &q, &[], &env, art.as_bytes()).err()
    };
    for body in [
        "@[simp] theorem Proofs.r : True := trivial",
        "@[ local simp , reducible ] def Proofs.r : Nat := 0",
        "@[scoped simp] theorem Proofs.r : True := trivial",
        "attribute [simp] Proofs.r",
        "attribute\n  [local simp, irreducible] Proofs.r",
        "theorem Proofs.attribute_ok : True := trivial",
    ] {
        assert_eq!(check(body), None, "{body}");
    }
    for body in [
        // Attributes that change compiled code, syntax or tactics.
        "@[implemented_by f] def g : Nat := 0",
        "@[extern \"f\"] def g : Nat := 0",
        "@[csimp] theorem h : @f = @g := rfl",
        "@[export f] def g : Nat := 0",
        "@[init f] opaque g : Nat",
        "@[term_elab x] def g : Nat := 0",
        "@[tactic x] def g : Nat := 0",
        "@[app_unexpander f] def g : Nat := 0",
        "@[inline] def g : Nat := 0",
        // One the toolchain does not know, and one in second place.
        "@[no_such_attribute] def g : Nat := 0",
        "@[simp, csimp] theorem h : @f = @g := rfl",
        // Forms outside the strict grammar: arguments, erasure, comments,
        // nested brackets, escapes, an empty or unclosed list.
        "@[simp high] theorem h : True := trivial",
        "@[simp ←] theorem h : True := trivial",
        "@[local] theorem h : True := trivial",
        "@[local scoped simp] theorem h : True := trivial",
        "@[/- ] -/ csimp] theorem h : True := trivial",
        "@[«simp»] theorem h : True := trivial",
        "@[simp,] theorem h : True := trivial",
        "@[] theorem h : True := trivial",
        "-- @[simp",
        "attribute [-simp] f",
        "attribute [csimp] f",
        "attribute [simp, csimp] f",
        "attribute /- -/ [simp] f",
        "def n := 1attribute [csimp] f",
        r"def c : Char := '\n'attribute [csimp] f",
        // Commands that set an attribute without the attribute syntax.
        "seal f",
        "unif_hint (a b : Nat) where |- a ≟ b",
    ] {
        assert_eq!(check(body), Some(LeanReject::Mismatch), "{body}");
    }
}

#[test]
fn reserved_roots_and_unenforceable_limits_are_refused() {
    let t = theory();
    let p = profile(&t, &[]);
    let q = ancestor("a", "b");
    let art = artifact(&t);
    for (field, name) in [
        ("artifact_module", "Init.Evil"),
        ("artifact_module", "Lean"),
        ("theorem", "Std.q"),
        ("check", "Lake.check"),
    ] {
        let mut env = envelope(&t, &q, &[], &art);
        match field {
            "artifact_module" => env.artifact_module = name.into(),
            "theorem" => env.theorem = name.into(),
            _ => env.check = name.into(),
        }
        assert_eq!(
            check_envelope(&t, &p, &q, &[], &env, art.as_bytes()).err(),
            Some(LeanReject::Mismatch),
            "{name}"
        );
    }
    for bad in [
        Limits {
            heartbeats: 0,
            ..limits()
        },
        Limits {
            wall_ms: 0,
            ..limits()
        },
        Limits {
            memory_bytes: (1 << 20) - 1,
            ..limits()
        },
        Limits {
            output_bytes: 0,
            ..limits()
        },
    ] {
        let p = LeanProfile::new(
            kernel(),
            &t,
            "leanprover/lean4:v4.0.0",
            SHA,
            BTreeMap::new(),
            &[],
            bad.clone(),
        );
        assert!(p.is_none(), "{bad:?}");
    }
}
