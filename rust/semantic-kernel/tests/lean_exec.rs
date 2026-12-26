//! Stage-2a pairs of docs/lean-admission-contract.md, run on a real Lean
//! toolchain. Set `LOGISTREAM_LEAN_TOOLCHAIN` to the toolchain directory
//! (the one with `bin/lean`); without it every test returns early, unless
//! `LOGISTREAM_LEAN_REQUIRED=1` (CI), where a missing toolchain fails.
use logistream_semantic_kernel::epistemic::{Theory, TrustedKernel};
use logistream_semantic_kernel::lean::*;
use logistream_semantic_kernel::lean_exec::{
    execute, manifest_sha256, Execution, LeanTools, Outcome, Step,
};
use logistream_semantic_kernel::{Atom, Predicate, Rule};
use std::collections::{BTreeMap, BTreeSet};
use std::path::PathBuf;
use std::sync::OnceLock;

const TOOLCHAIN: &str = "leanprover/lean4:v4.36.0";

fn tools() -> Option<&'static LeanTools> {
    static T: OnceLock<Option<LeanTools>> = OnceLock::new();
    T.get_or_init(|| {
        let Some(root) = std::env::var_os("LOGISTREAM_LEAN_TOOLCHAIN") else {
            assert!(
                std::env::var("LOGISTREAM_LEAN_REQUIRED").as_deref() != Ok("1"),
                "LOGISTREAM_LEAN_TOOLCHAIN is required"
            );
            eprintln!("skipped: LOGISTREAM_LEAN_TOOLCHAIN is not set");
            return None;
        };
        let tools =
            LeanTools::locate(&PathBuf::from(root)).expect("toolchain matches the manifest");
        // The fingerprint is the pinned manifest's, not something read back
        // from the toolchain itself.
        assert_eq!(tools.fingerprint(), manifest_sha256());
        Some(tools)
    })
    .as_ref()
}

fn kernel() -> &'static TrustedKernel {
    static K: OnceLock<TrustedKernel> = OnceLock::new();
    K.get_or_init(|| TrustedKernel::bootstrap().unwrap())
}
fn parent(x: &str, y: &str) -> Atom {
    Atom::new(Predicate::Parent, x, y).unwrap()
}
fn ancestor(x: &str, y: &str) -> Atom {
    Atom::new(Predicate::Ancestor, x, y).unwrap()
}
fn likes(x: &str, y: &str) -> Atom {
    Atom::new(Predicate::Likes, x, y).unwrap()
}
/// Axiom `parent a b`, rule `parent a b → ancestor a b`.
fn theory() -> Theory {
    let rule = Rule::new(ancestor("a", "b"), vec![parent("a", "b")]).unwrap();
    kernel()
        .theory([parent("a", "b")].into(), vec![rule])
        .unwrap()
}
fn limits() -> Limits {
    Limits {
        wall_ms: 60_000,
        memory_bytes: 2 << 30,
        heartbeats: 200_000,
        output_bytes: 1 << 20,
    }
}
fn profile(t: &Theory, tools: &LeanTools, standard: &[&str], limits: Limits) -> LeanProfile {
    LeanProfile::new(
        kernel(),
        t,
        TOOLCHAIN,
        tools.fingerprint(),
        BTreeMap::new(),
        standard,
        limits,
    )
    .unwrap()
}

struct Case<'a> {
    query: Atom,
    hypotheses: Vec<Atom>,
    /// Artifact body after the import line; `@M` stands for the prelude module.
    body: &'a str,
    theorem: &'a str,
}

impl<'a> Case<'a> {
    fn new(body: &'a str) -> Self {
        Self {
            query: ancestor("a", "b"),
            hypotheses: vec![],
            body,
            theorem: "Proofs.q",
        }
    }
}

fn run_case(t: &Theory, p: &LeanProfile, tools: &LeanTools, c: &Case<'_>) -> Execution {
    try_case(t, p, tools, c).expect("envelope and preconditions")
}

fn try_case(
    t: &Theory,
    p: &LeanProfile,
    tools: &LeanTools,
    c: &Case<'_>,
) -> Result<Execution, LeanReject> {
    let g = generate(t, &c.query, &c.hypotheses);
    let m = g.module();
    let art = format!("import {m}\n\n{}\n", c.body.replace("@M", m));
    let env = LeanEnvelope {
        theory: t.id().value(),
        toolchain: TOOLCHAIN.into(),
        toolchain_sha256: tools.fingerprint().into(),
        dependencies: BTreeMap::new(),
        prelude_sha256: sha256_hex(g.prelude().as_bytes()),
        statement: g.statement().to_string(),
        statement_sha256: sha256_hex(g.statement().as_bytes()),
        artifact_module: "Proofs.Q".into(),
        artifact_sha256: sha256_hex(art.as_bytes()),
        theorem: c.theorem.into(),
        check: "LogiStreamCheck.check".into(),
    };
    let checked = check_envelope(t, p, &c.query, &c.hypotheses, &env, art.as_bytes())?;
    // Keep external Lean processes from competing across integration cases.
    // Acquire before execute so queueing is outside each step's wall budget.
    static LEAN_CASE: std::sync::Mutex<()> = std::sync::Mutex::new(());
    let _guard = LEAN_CASE.lock().unwrap_or_else(|e| e.into_inner());
    let run = execute(&checked, art.as_bytes(), tools).expect("io")?;
    for s in &run.steps {
        eprintln!(
            "{} {:?} {} ms attempts={} crashes={:?} {}",
            s.name,
            s.outcome,
            s.millis,
            s.attempts,
            s.crashes,
            s.output.trim()
        );
    }
    eprintln!("{}", run.report);
    Ok(run)
}

const PROOF: &str = "theorem Proofs.q : @M.ancestor .c_a .c_b := @M.rule_0 @M.ax_0";

fn step<'r>(run: &'r Execution, name: &str) -> &'r Step {
    run.steps
        .iter()
        .find(|s| s.name == name)
        .unwrap_or_else(|| panic!("no {name} step: {}", run.report))
}

/// `Invalid` because the recheck said `reason`, not because of a crash or
/// an earlier step.
fn invalid_at_verify(run: &Execution, reason: &str) {
    assert_eq!(run.verdict, AuditVerdict::Rejected(LeanReject::Invalid));
    assert_eq!(step(run, "replay").outcome, Outcome::Ok);
    assert!(step(run, "verify").output.contains(reason), "{reason}");
}

/// `Invalid` because the recheck listed the axiom `name`.
fn invalid_by_axiom(run: &Execution, name: &str) {
    assert_eq!(run.verdict, AuditVerdict::Rejected(LeanReject::Invalid));
    assert_eq!(step(run, "verify").outcome, Outcome::Ok);
    assert!(run.report.contains(&format!("\"{name}\"")), "{name}");
}

#[test]
fn l1_positive_and_l8_other_constant() {
    let Some(tools) = tools() else { return };
    let t = theory();
    let p = profile(&t, tools, &[], limits());
    let run = run_case(&t, &p, tools, &Case::new(PROOF));
    let AuditVerdict::Consistent {
        axioms,
        rules,
        standard,
        empirical,
    } = run.verdict
    else {
        panic!("L1: {}", run.report)
    };
    assert_eq!(axioms, BTreeSet::from([parent("a", "b")]));
    assert_eq!(rules, vec![(ancestor("a", "b"), vec![parent("a", "b")])]);
    assert!(standard.is_empty() && empirical.is_empty());
    assert!(run.steps.iter().all(|s| s.outcome == Outcome::Ok));
    // L8: the same proof text, but the theorem is about other constants.
    let other = "theorem Proofs.q : @M.parent .c_a .c_b := @M.ax_0";
    invalid_at_verify(&run_case(&t, &p, tools, &Case::new(other)), "type differs");
    // L8: the query is `ancestor b a`; a theorem for `ancestor a b` is not it.
    let mut swapped = Case::new(PROOF);
    swapped.query = ancestor("b", "a");
    invalid_at_verify(&run_case(&t, &p, tools, &swapped), "type differs");
}

#[test]
fn l2_conditional_keeps_empirical_premise() {
    let Some(tools) = tools() else { return };
    let t = theory();
    let p = profile(&t, tools, &[], limits());
    let mut c =
        Case::new("theorem Proofs.q : @M.likes .c_a .c_b → @M.likes .c_a .c_b := fun h => h");
    c.query = likes("a", "b");
    c.hypotheses = vec![likes("a", "b")];
    let AuditVerdict::Consistent {
        axioms, empirical, ..
    } = run_case(&t, &p, tools, &c).verdict
    else {
        panic!("L2")
    };
    assert!(axioms.is_empty());
    assert_eq!(empirical, BTreeSet::from([likes("a", "b")]));
    // Paired: dropping the hypothesis from the theorem is another statement.
    let mut dropped =
        Case::new("theorem Proofs.q : @M.likes .c_a .c_b → @M.likes .c_a .c_b := fun h => h");
    dropped.query = likes("a", "b");
    invalid_at_verify(&run_case(&t, &p, tools, &dropped), "type differs");
}

#[test]
fn l3_l4_l6_sorry_own_axiom_native_decide() {
    let Some(tools) = tools() else { return };
    let t = theory();
    let p = profile(&t, tools, &[], limits());
    // L3: sorry.
    let run = run_case(
        &t,
        &p,
        tools,
        &Case::new("theorem Proofs.q : @M.ancestor .c_a .c_b := sorry"),
    );
    invalid_by_axiom(&run, "sorryAx");
    assert!(run.report.contains("\"sorry\":true"));
    // L4: an axiom the artifact declares, also one named like a standard axiom.
    for (name, body) in [
        ("Proofs.cheat", "axiom Proofs.cheat : @M.ancestor .c_a .c_b\ntheorem Proofs.q : @M.ancestor .c_a .c_b := Proofs.cheat"),
        ("Proofs.propext", "axiom Proofs.propext : @M.ancestor .c_a .c_b\ntheorem Proofs.q : @M.ancestor .c_a .c_b := Proofs.propext"),
    ] {
        invalid_by_axiom(&run_case(&t, &p, tools, &Case::new(body)), name);
    }
    // L6: native_decide runs compiled code while the artifact is compiled,
    // so the envelope check refuses it before anything runs. (Run directly,
    // this toolchain also adds the auxiliary axiom
    // `Proofs.q._native.native_decide.ax_1_1`, which the audit rejects.)
    let native = Case::new(
        "theorem Proofs.q : @M.ancestor .c_a .c_b :=\n  have _h : (10 : Nat) + 1 = 11 := by native_decide\n  @M.rule_0 @M.ax_0",
    );
    assert_eq!(
        try_case(&t, &p, tools, &native).err(),
        Some(LeanReject::Mismatch)
    );
}

#[test]
fn l5_classical_only_with_profile() {
    let Some(tools) = tools() else { return };
    let t = theory();
    let body = "theorem Proofs.q : @M.ancestor .c_a .c_b :=\n  Classical.byContradiction fun h => h (@M.rule_0 @M.ax_0)";
    let strict = profile(&t, tools, &[], limits());
    invalid_by_axiom(
        &run_case(&t, &strict, tools, &Case::new(body)),
        "Classical.choice",
    );
    let open = profile(&t, tools, &STANDARD_AXIOMS, limits());
    let AuditVerdict::Consistent { standard, .. } =
        run_case(&t, &open, tools, &Case::new(body)).verdict
    else {
        panic!("L5")
    };
    assert_eq!(standard, STANDARD_AXIOMS.map(String::from).into());
}

#[test]
fn l12_wall_clock_and_heartbeats_are_exhausted() {
    let Some(tools) = tools() else { return };
    let t = theory();
    let short = Limits {
        wall_ms: 1,
        ..limits()
    };
    let p = profile(&t, tools, &[], short);
    let run = run_case(&t, &p, tools, &Case::new(PROOF));
    assert_eq!(run.verdict, AuditVerdict::Rejected(LeanReject::Exhausted));
    assert_eq!(run.steps[0].outcome, Outcome::Timeout);
    let tiny = Limits {
        heartbeats: 1,
        ..limits()
    };
    let p = profile(&t, tools, &[], tiny);
    let heavy =
        "theorem Proofs.big : (List.range 2000).length = 2000 := by decide\n".to_string() + PROOF;
    let run = run_case(&t, &p, tools, &Case::new(&heavy));
    assert_eq!(run.verdict, AuditVerdict::Rejected(LeanReject::Exhausted));
    assert_eq!(step(&run, "prelude").outcome, Outcome::Ok);
    assert_eq!(step(&run, "artifact").outcome, Outcome::Limit);
}

#[test]
fn l21_l24_check_and_theorem_are_ours() {
    let Some(tools) = tools() else { return };
    let t = theory();
    let p = profile(&t, tools, &[], limits());
    // The artifact pre-declares the check name: the kernel refuses to add it.
    let taken =
        format!("{PROOF}\ntheorem LogiStreamCheck.check : @M.ancestor .c_a .c_b := Proofs.q");
    invalid_at_verify(
        &run_case(&t, &p, tools, &Case::new(&taken)),
        "kernel rejected check",
    );
    // The named constant is a definition, not a theorem.
    invalid_at_verify(
        &run_case(
            &t,
            &p,
            tools,
            &Case::new("def Proofs.q : @M.ancestor .c_a .c_b := @M.rule_0 @M.ax_0"),
        ),
        "not a theorem",
    );
    // The named theorem does not exist.
    let mut missing = Case::new(PROOF);
    missing.theorem = "Proofs.r";
    invalid_at_verify(&run_case(&t, &p, tools, &missing), "unknown theorem");
}

#[test]
fn l9_l11_preconditions_refuse_before_running() {
    let Some(tools) = tools() else { return };
    let t = theory();
    let p = profile(&t, tools, &[], limits());
    let c = Case::new(PROOF);
    let g = generate(&t, &c.query, &[]);
    let art = format!(
        "import {}\n\n{}\n",
        g.module(),
        PROOF.replace("@M", g.module())
    );
    let env = LeanEnvelope {
        theory: t.id().value(),
        toolchain: TOOLCHAIN.into(),
        toolchain_sha256: tools.fingerprint().into(),
        dependencies: BTreeMap::new(),
        prelude_sha256: sha256_hex(g.prelude().as_bytes()),
        statement: g.statement().to_string(),
        statement_sha256: sha256_hex(g.statement().as_bytes()),
        artifact_module: "Proofs.Q".into(),
        artifact_sha256: sha256_hex(art.as_bytes()),
        theorem: "Proofs.q".into(),
        check: "LogiStreamCheck.check".into(),
    };
    let checked = check_envelope(&t, &p, &c.query, &[], &env, art.as_bytes()).unwrap();
    // L11: other bytes than the checked artifact.
    let tampered = art.replace("rule_0", "rule_0 ");
    assert_eq!(
        execute(&checked, tampered.as_bytes(), tools).unwrap().err(),
        Some(LeanReject::Mismatch)
    );
    // L9: a profile pinned to another fingerprint or version.
    let zero = "0".repeat(64);
    for (tc, sha) in [
        (TOOLCHAIN, zero.as_str()),
        ("leanprover/lean4:v4.0.0", tools.fingerprint()),
    ] {
        let other =
            LeanProfile::new(kernel(), &t, tc, sha, BTreeMap::new(), &[], limits()).unwrap();
        let mut e = env.clone();
        e.toolchain = tc.into();
        e.toolchain_sha256 = sha.into();
        let checked = check_envelope(&t, &other, &c.query, &[], &e, art.as_bytes()).unwrap();
        assert_eq!(
            execute(&checked, art.as_bytes(), tools).unwrap().err(),
            Some(LeanReject::Mismatch)
        );
    }
}

/// Stage 2b-2: the source check refuses by the complement of an allow-list
/// inside the recorded vocabulary, so the record must be the toolchain's own.
#[test]
fn vocabulary_is_the_pinned_toolchains() {
    if tools().is_none() {
        return;
    }
    let root = PathBuf::from(std::env::var_os("LOGISTREAM_LEAN_TOOLCHAIN").unwrap());
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("lean");
    let out = std::process::Command::new(root.join("bin/lean"))
        .arg("--run")
        .arg(dir.join("vocabulary.lean"))
        .env_clear()
        .env("PATH", root.join("bin"))
        .output()
        .unwrap();
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    let recorded = std::fs::read_to_string(dir.join("vocabulary-v4.36.0.txt")).unwrap();
    assert!(String::from_utf8(out.stdout).unwrap() == recorded);
}

/// Stage 2b-2: allowed attributes and ordinary tactics still pass every
/// step; another attribute is refused before anything runs.
#[test]
fn allowed_attributes_run_and_others_are_refused() {
    let Some(tools) = tools() else { return };
    let t = theory();
    // `simp` closes the goal with `of_eq_true`, which needs `propext`.
    let p = profile(&t, tools, &["propext"], limits());
    let body = "@[local simp] theorem Proofs.p : @M.parent .c_a .c_b := @M.ax_0
@[reducible] def Proofs.Goal : Prop := @M.ancestor .c_a .c_b
theorem Proofs.q : @M.ancestor .c_a .c_b := by
  show Proofs.Goal
  apply @M.rule_0
  simp";
    let run = run_case(&t, &p, tools, &Case::new(body));
    let AuditVerdict::Consistent { axioms, .. } = run.verdict else {
        panic!("{}", run.report)
    };
    assert_eq!(axioms, BTreeSet::from([parent("a", "b")]));
    let refused = body.replace("@[reducible]", "@[reducible, inline]");
    assert_eq!(
        try_case(&t, &p, tools, &Case::new(&refused)).err(),
        Some(LeanReject::Mismatch)
    );
}
