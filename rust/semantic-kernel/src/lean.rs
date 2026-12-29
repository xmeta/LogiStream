//! Lean admission, stage 1 (#73, docs/lean-admission-contract.md). No Lean
//! binary runs here. This module generates the trusted prelude and statement,
//! checks an envelope against them before anything would run, and judges a
//! *recorded* audit report. Recorded output is an external string, so the only
//! result is an [`AuditVerdict`]; nothing here can issue a `ProvenCert` (L15).
//!
//! ```compile_fail
//! use logistream_semantic_kernel::{epistemic::ProvenCert, lean::AuditVerdict};
//! fn promote(v: AuditVerdict) -> ProvenCert { v.into() }
//! ```
use crate::epistemic::{Theory, TheoryId, TrustedKernel};
use crate::{Atom, Predicate};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt::Write as _;

/// Standard axioms a profile may opt into. Everything else outside the
/// prelude is rejected.
pub const STANDARD_AXIOMS: [&str; 3] = ["propext", "Quot.sound", "Classical.choice"];
const FORBIDDEN: [&str; 3] = ["sorryAx", "Lean.ofReduceBool", "Lean.trustCompiler"];

pub(crate) fn constant(token: &str) -> String {
    // Tokens are [a-z][a-z0-9_]*; the prefix keeps keywords out and the map injective.
    format!("c_{token}")
}

pub(crate) fn predicate(p: Predicate) -> &'static str {
    match p {
        Predicate::Ancestor => "ancestor",
        Predicate::Likes => "likes",
        Predicate::Parent => "parent",
        Predicate::Prami => "prami",
    }
}

/// Module name of the prelude: theory number plus a digest of the constant
/// universe, so a different query universe never reuses the same name.
fn prelude_module(number: u64, universe: &BTreeSet<&str>) -> String {
    let joined: Vec<&str> = universe.iter().copied().collect();
    let digest = sha256_hex(joined.join(",").as_bytes());
    format!("LogiStream.T{number}.U{}", &digest[..16])
}

/// Namespace shared by every generated prelude; artifacts may not declare in it.
pub const PRELUDE_ROOT: &str = "LogiStream";

fn term(module: &str, atom: &Atom) -> String {
    format!(
        "{module}.{} {module}.C.{} {module}.C.{}",
        predicate(atom.predicate),
        constant(&atom.args[0]),
        constant(&atom.args[1])
    )
}

/// The constant universe: everything the theory, the query and the
/// hypotheses mention. Sorted, so the prelude text is deterministic.
fn universe<'a>(theory: &'a Theory, query: &'a Atom, hypotheses: &'a [Atom]) -> BTreeSet<&'a str> {
    let mut out = BTreeSet::new();
    let mut add = |a: &'a Atom| {
        for x in &a.args {
            out.insert(x.as_str());
        }
    };
    theory.axiom_atoms().iter().for_each(&mut add);
    for (head, body) in theory.approved_rules() {
        add(head);
        body.iter().for_each(&mut add);
    }
    add(query);
    hypotheses.iter().for_each(add);
    out
}

/// Generated Lean text. Names of axioms follow the iteration order of the
/// theory: `ax_k` over sorted axioms, `rule_k` over rules sorted by head, body.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Generated {
    module: String,
    prelude: String,
    statement: String,
    /// Fully qualified prelude axiom name -> what it stands for in #71 terms.
    axioms: BTreeMap<String, Origin>,
}

impl Generated {
    pub fn module(&self) -> &str {
        &self.module
    }
    pub fn prelude(&self) -> &str {
        &self.prelude
    }
    pub fn statement(&self) -> &str {
        &self.statement
    }
    pub fn axioms(&self) -> &BTreeMap<String, Origin> {
        &self.axioms
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Origin {
    Axiom(Atom),
    Rule { head: Atom, body: Vec<Atom> },
}

pub fn generate(theory: &Theory, query: &Atom, hypotheses: &[Atom]) -> Generated {
    generate_numbered(theory, theory.id().value(), query, hypotheses)
}

/// As [`generate`], for the content of `theory` under another number. For
/// sources written before a restart or a change of theory (#74).
pub(crate) fn generate_numbered(
    theory: &Theory,
    number: u64,
    query: &Atom,
    hypotheses: &[Atom],
) -> Generated {
    let constants = universe(theory, query, hypotheses);
    let module = prelude_module(number, &constants);
    let mut prelude = format!("namespace {module}\n\ninductive C : Type where\n");
    for c in constants {
        prelude.push_str(&format!("  | {}\n", constant(c)));
    }
    prelude.push('\n');
    for p in [
        Predicate::Ancestor,
        Predicate::Likes,
        Predicate::Parent,
        Predicate::Prami,
    ] {
        prelude.push_str(&format!("opaque {} : C → C → Prop\n", predicate(p)));
    }
    prelude.push('\n');
    let mut axioms = BTreeMap::new();
    for (k, a) in theory.axiom_atoms().iter().enumerate() {
        prelude.push_str(&format!("axiom ax_{k} : {}\n", term(&module, a)));
        axioms.insert(format!("{module}.ax_{k}"), Origin::Axiom(a.clone()));
    }
    for (k, (head, body)) in theory.approved_rules().enumerate() {
        let mut ty = String::new();
        for b in body {
            ty.push_str(&format!("{} → ", term(&module, b)));
        }
        ty.push_str(&term(&module, head));
        prelude.push_str(&format!("axiom rule_{k} : {ty}\n"));
        axioms.insert(
            format!("{module}.rule_{k}"),
            Origin::Rule {
                head: head.clone(),
                body: body.clone(),
            },
        );
    }
    prelude.push_str(&format!("\nend {module}\n"));
    let mut statement = String::new();
    for h in hypotheses {
        statement.push_str(&format!("{} → ", term(&module, h)));
    }
    statement.push_str(&term(&module, query));
    Generated {
        module,
        prelude,
        statement,
        axioms,
    }
}

const KEYWORDS: [&str; 52] = [
    "_",
    "at",
    "attribute",
    "axiom",
    "by",
    "calc",
    "class",
    "def",
    "deriving",
    "do",
    "else",
    "end",
    "example",
    "exists",
    "forall",
    "from",
    "fun",
    "have",
    "if",
    "import",
    "in",
    "instance",
    "let",
    "local",
    "macro",
    "match",
    "mutual",
    "namespace",
    "noncomputable",
    "open",
    "opaque",
    "partial",
    "private",
    "Prop",
    "protected",
    "public",
    "scoped",
    "section",
    "set_option",
    "show",
    "Sort",
    "sorry",
    "structure",
    "syntax",
    "then",
    "theorem",
    "Type",
    "universe",
    "unsafe",
    "variable",
    "where",
    "with",
];

fn qualified(name: &str) -> bool {
    !name.is_empty()
        && name.split('.').all(|part| {
            let mut b = part.bytes();
            matches!(b.next(), Some(b'A'..=b'Z' | b'a'..=b'z' | b'_'))
                && b.all(|c| c.is_ascii_alphanumeric() || c == b'_')
                && !KEYWORDS.contains(&part)
        })
}

/// A declaration name the artifact controls: qualified, outside the prelude
/// namespace, the [`RESERVED_ROOTS`] and every allowed dependency.
fn own_name(name: &str, deps: &BTreeMap<String, String>) -> bool {
    let inside = |root: &str| name == root || name.starts_with(&format!("{root}."));
    qualified(name)
        && !inside(PRELUDE_ROOT)
        && !RESERVED_ROOTS.iter().any(|r| inside(r))
        && !deps.keys().any(|d| inside(d))
}

/// Roots of the toolchain's own modules and namespaces. An artifact module,
/// theorem or check name under one of them could be confused with the
/// trusted base, so it is refused before anything runs.
pub const RESERVED_ROOTS: [&str; 9] = [
    "Init",
    "Lean",
    "Std",
    "Lake",
    "LakeMain",
    "LeanChecker",
    "LeanExport",
    "LeanIR",
    "Leanc",
];

/// The check file is generated here, never taken from the artifact.
pub fn check_file(
    g: &Generated,
    artifact_module: &str,
    theorem: &str,
    check: &str,
) -> Option<String> {
    if !(qualified(artifact_module) && qualified(theorem) && qualified(check)) {
        return None;
    }
    Some(format!(
        "import {}\nimport {artifact_module}\n\ntheorem {check} : {} := {theorem}\n",
        g.module, g.statement
    ))
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Limits {
    pub wall_ms: u64,
    pub memory_bytes: u64,
    pub heartbeats: u64,
    pub output_bytes: u64,
}

/// Lean settings bound to one theory. Issued only with the trust capability.
#[derive(Clone, Debug)]
pub struct LeanProfile {
    theory: TheoryId,
    pub(crate) toolchain: String,
    pub(crate) toolchain_sha256: String,
    pub(crate) dependencies: BTreeMap<String, String>,
    standard_axioms: BTreeSet<&'static str>,
    pub(crate) limits: Limits,
}

impl LeanProfile {
    /// Unknown standard axioms or malformed hashes are refused.
    pub fn new(
        _: &TrustedKernel,
        theory: &Theory,
        toolchain: &str,
        toolchain_sha256: &str,
        dependencies: BTreeMap<String, String>,
        standard_axioms: &[&str],
        limits: Limits,
    ) -> Option<Self> {
        let mut allowed = BTreeSet::new();
        for a in standard_axioms {
            allowed.insert(*STANDARD_AXIOMS.iter().find(|s| *s == a)?);
        }
        // Every limit must be enforceable: Lean reads `maxHeartbeats=0` as
        // unlimited, and `-M` takes whole MiB.
        let enforceable = limits.wall_ms > 0
            && limits.heartbeats > 0
            && limits.memory_bytes >= 1 << 20
            && limits.output_bytes > 0;
        (hex64(toolchain_sha256)
            && enforceable
            && !toolchain.is_empty()
            && dependencies.iter().all(|(n, h)| qualified(n) && hex64(h)))
        .then(|| Self {
            theory: theory.id(),
            toolchain: toolchain.into(),
            toolchain_sha256: toolchain_sha256.into(),
            dependencies,
            standard_axioms: allowed,
            limits,
        })
    }
}

fn hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

/// Submitted envelope. Its values are compared, never trusted.
#[derive(Clone, Debug, Default, Eq, PartialEq)]
pub struct LeanEnvelope {
    pub theory: u64,
    pub toolchain: String,
    pub toolchain_sha256: String,
    pub dependencies: BTreeMap<String, String>,
    pub prelude_sha256: String,
    pub statement: String,
    pub statement_sha256: String,
    pub artifact_module: String,
    pub artifact_sha256: String,
    pub theorem: String,
    pub check: String,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum LeanReject {
    WrongTheory,
    Mismatch,
    Exhausted,
    Invalid,
}

const KEYS: [&str; 10] = [
    "theory",
    "toolchain",
    "toolchain_sha256",
    "prelude_sha256",
    "statement",
    "statement_sha256",
    "artifact_module",
    "artifact_sha256",
    "theorem",
    "check",
];

/// Strict `key=value` lines; `dependency=<name> <sha256>` may repeat.
/// Unknown, duplicate or missing keys are rejected.
pub fn parse_envelope(text: &str) -> Option<LeanEnvelope> {
    let mut seen = BTreeMap::new();
    let mut env = LeanEnvelope::default();
    for line in text.lines() {
        let (key, value) = line.split_once('=')?;
        if key == "dependency" {
            let (name, hash) = value.split_once(' ')?;
            if env.dependencies.insert(name.into(), hash.into()).is_some() {
                return None;
            }
            continue;
        }
        if !KEYS.contains(&key) || seen.insert(key, value).is_some() {
            return None;
        }
    }
    if seen.len() != KEYS.len() {
        return None;
    }
    let theory = seen["theory"];
    if theory.is_empty() || !theory.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    env.theory = theory.parse().ok()?;
    env.toolchain = seen["toolchain"].into();
    env.toolchain_sha256 = seen["toolchain_sha256"].into();
    env.prelude_sha256 = seen["prelude_sha256"].into();
    env.statement = seen["statement"].into();
    env.statement_sha256 = seen["statement_sha256"].into();
    env.artifact_module = seen["artifact_module"].into();
    env.artifact_sha256 = seen["artifact_sha256"].into();
    env.theorem = seen["theorem"].into();
    env.check = seen["check"].into();
    Some(env)
}

/// Strict header: leading lines that are exactly `import <Name>` (one space,
/// one module) or empty. After the header the word `import` may not appear at
/// all, so tabs, comments, line breaks or modifiers cannot hide an import.
fn imports(source: &str) -> Option<Vec<&str>> {
    let mut out = Vec::new();
    let mut lines = source.lines().peekable();
    while let Some(line) = lines.peek() {
        if line.is_empty() {
            lines.next();
        } else if let Some(m) = line.strip_prefix("import ") {
            if !qualified(m) {
                return None;
            }
            out.push(m);
            lines.next();
        } else {
            break;
        }
    }
    let word = |l: &str| {
        l.match_indices("import").any(|(i, _)| {
            let before = l[..i].chars().next_back();
            let after = l[i + 6..].chars().next();
            let ident = |c: Option<char>| c.is_some_and(|c| c.is_alphanumeric() || c == '_');
            !ident(before) && !ident(after)
        })
    };
    if lines.any(word) {
        return None;
    }
    Some(out)
}

/// Every reserved token with a letter, and every word that starts a tactic,
/// in an environment that imports only `Init`: generated from the pinned
/// toolchain by `lean/vocabulary.lean` and compared with it in
/// `tests/lean_exec.rs`. Lines are `token <text>` or `tactic <word>`.
const VOCABULARY: &str = include_str!("../lean/vocabulary-v4.36.0.txt");

/// The part of [`VOCABULARY`] an artifact may use. Everything else in it is
/// refused: commands that run code (`#eval`, `run_cmd`, `initialize`), extend
/// the syntax or add attributes by another route (`macro`, `simproc`,
/// `unif_hint`, `seal`), change options, or are not needed for a proof.
const ALLOWED_WORDS: [&str; 171] = [
    "Prop",
    "Sort",
    "Type",
    "abbrev",
    "ac_nf",
    "ac_rfl",
    "all_goals",
    "and_intros",
    "any_goals",
    "apply",
    "apply_assumption",
    "apply_mod_cast",
    "apply_rfl",
    "apply_rules",
    "assumption",
    "assumption_mod_cast",
    "at",
    "attribute",
    "axiom",
    "bif",
    "break",
    "by",
    "by_cases",
    "calc",
    "case",
    "case'",
    "cases",
    "catch",
    "change",
    "class",
    "classical",
    "clear",
    "clear_value",
    "congr",
    "constructor",
    "continue",
    "contradiction",
    "decide",
    "decreasing_by",
    "def",
    "delta",
    "do",
    "done",
    "dsimp",
    "else",
    "end",
    "eq_refl",
    "erw",
    "exact",
    "exact_mod_cast",
    "example",
    "exfalso",
    "exists",
    "ext",
    "ext1",
    "extends",
    "fail_if_success",
    "false_or_by_contra",
    "finally",
    "first",
    "focus",
    "for",
    "forall",
    "from",
    "fun",
    "fun_cases",
    "fun_induction",
    "funext",
    "generalize",
    "generalizing",
    "have",
    "have'",
    "haveI",
    "hiding",
    "if",
    "import",
    "in",
    "include",
    "induction",
    "inductive",
    "inferInstanceAs",
    "infer_instance",
    "injection",
    "injections",
    "instance",
    "intro",
    "intros",
    "iterate",
    "left",
    "let",
    "let'",
    "letI",
    "local",
    "match",
    "matches",
    "mod_cast",
    "mut",
    "mutual",
    "namespace",
    "next",
    "nofun",
    "nomatch",
    "noncomputable",
    "nonrec",
    "norm_cast",
    "obtain",
    "omega",
    "omit",
    "opaque",
    "open",
    "order",
    "private",
    "protected",
    "public",
    "push_cast",
    "rcases",
    "refine",
    "refine'",
    "rename",
    "rename_i",
    "renaming",
    "repeat",
    "repeat'",
    "replace",
    "return",
    "revert",
    "rewrite",
    "rfl",
    "rfl'",
    "right",
    "rintro",
    "rotate_left",
    "rotate_right",
    "rw",
    "rw_mod_cast",
    "rwa",
    "scoped",
    "section",
    "show",
    "simp",
    "simp_all",
    "simp_arith",
    "simpa",
    "skip",
    "solve",
    "solve_by_elim",
    "sorry",
    "specialize",
    "split",
    "stop",
    "structure",
    "subst",
    "subst_eqs",
    "subst_vars",
    "suffices",
    "symm",
    "termination_by",
    "then",
    "theorem",
    "trivial",
    "try",
    "unfold",
    "universe",
    "unless",
    "until",
    "using",
    "variable",
    "where",
    "while",
    "with",
    "with_reducible",
];

/// Attributes an artifact may set, each without arguments and optionally
/// after `local` or `scoped`. They only tag a declaration for `simp` or for
/// unfolding. Any other attribute, known or not, is refused.
const ALLOWED_ATTRIBUTES: [&str; 3] = ["irreducible", "reducible", "simp"];

/// Plain names (so not in [`VOCABULARY`]) that reach compiled code from an
/// allowed tactic or term: `decide +native`, the general `(config := e)`
/// form that can set the same option by position, and the constants behind it;
/// and `autoParam`, which evaluates an artifact term as a tactic's syntax,
/// with the names used to build one. This is still an enumeration, kept as
/// defense in depth.
const REFUSED_NAMES: [&str; 11] = [
    "Syntax",
    "TSyntax",
    "autoParam",
    "config",
    "mkIdent",
    "native",
    "ofReduceBool",
    "ofReduceNat",
    "reduceBool",
    "reduceNat",
    "trustCompiler",
];

/// ASCII part of Lean's `isIdRest`. Other characters count as separators
/// here, which can only refuse more (`λmacro` is `λ` and then `macro`).
fn ident_rest(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'_' | b'\'' | b'!' | b'?')
}

/// Byte offsets at which `word` could be read as a token of its own. Text is
/// taken as is, comments and strings included, so this over-approximates.
/// A word that starts like an identifier is part of a longer one if the
/// characters around it say so; a run that starts with a digit or a quote is
/// not an identifier (`1macro` is `1` and then `macro`), nor is one that may
/// begin inside a character or number literal. Any other token
/// (`#eval`) needs no separator at all.
fn occurrences<'a>(source: &'a str, word: &'a str) -> impl Iterator<Item = usize> + 'a {
    let (s, w) = (source.as_bytes(), word.as_bytes());
    let first = |b: u8| b.is_ascii_alphabetic() || b == b'_';
    source
        .match_indices(word)
        .map(|(i, _)| i)
        .filter(move |&i| {
            if !first(w[0]) {
                return true;
            }
            let run = s[..i].iter().rev().take_while(|b| ident_rest(**b)).count();
            let start = i - run;
            // The run may begin inside a literal: `'\n'macro`, `1.e5macro`.
            let literal = s[start..i].contains(&b'\'')
                || (start >= 2 && s[start - 1] == b'.' && s[start - 2].is_ascii_digit());
            let inside = run > 0 && first(s[start]) && !literal;
            let longer =
                ident_rest(w[w.len() - 1]) && s.get(i + w.len()).is_some_and(|b| ident_rest(*b));
            !inside && !longer
        })
}

/// `text` starts with a non-empty attribute list up to the first `]`, and
/// every entry is exactly an allowed one. Arguments, nested brackets,
/// comments and erasure (`-simp`) do not match and are refused.
fn allowed_attributes(text: &str) -> bool {
    text.split_once(']').is_some_and(|(list, _)| {
        list.split(',').all(|entry| {
            let words: Vec<&str> = entry.split_ascii_whitespace().collect();
            matches!(words[..], [name] | ["local" | "scoped", name] if ALLOWED_ATTRIBUTES.contains(&name))
        })
    })
}

/// Allow-list check of the artifact source (#73 stage 2b-2). Source text can
/// extend the syntax only with a refused word, so attribute syntax is written
/// only with `@[` and the command `attribute`. Terms that elaboration
/// evaluates are not covered beyond [`REFUSED_NAMES`]. Defense in depth: the sandbox contains whatever
/// slips through, and the kernel replay decides.
fn allowed_source(source: &str) -> bool {
    let vocabulary = VOCABULARY
        .lines()
        .filter_map(|l| l.split_once(' ').map(|(_, word)| word))
        .filter(|word| !ALLOWED_WORDS.contains(word));
    let mut refused = vocabulary.chain(REFUSED_NAMES);
    // Escaped (`«…»`) and inaccessible (`✝`) names can hold any character.
    !source.contains(['«', '»', '✝'])
        && !refused.any(|word| occurrences(source, word).next().is_some())
        && source
            .match_indices("@[")
            .all(|(i, at)| allowed_attributes(&source[i + at.len()..]))
        && occurrences(source, "attribute").all(|i| {
            source[i + "attribute".len()..]
                .trim_start()
                .strip_prefix('[')
                .is_some_and(allowed_attributes)
        })
}

/// Textual stage-1 guard: no namespace beginning with the prelude root and no
/// declaration named into it. References to prelude names stay allowed.
fn declares_in_prelude(source: &str) -> bool {
    const DECL: [&str; 9] = [
        "namespace",
        "theorem",
        "lemma",
        "def",
        "axiom",
        "opaque",
        "inductive",
        "structure",
        "abbrev",
    ];
    source.lines().any(|line| {
        let words: Vec<&str> = line.split_whitespace().collect();
        words
            .iter()
            .any(|w| w.starts_with("_root_.") && w.contains(PRELUDE_ROOT))
            || words.windows(2).any(|w| {
                DECL.contains(&w[0])
                    && (w[1] == PRELUDE_ROOT || w[1].starts_with(&format!("{PRELUDE_ROOT}.")))
            })
    })
}

/// Canonical Rust audit envelope v1. This is a binding, not authentication.
/// Counts, byte lengths and numeric fields are u64 big-endian. Ordered maps
/// and sets ensure that submission order never affects the digest.
fn audit_digest(env: &LeanEnvelope, profile: &LeanProfile) -> String {
    fn push(out: &mut Vec<u8>, text: &str) {
        out.extend_from_slice(&(text.len() as u64).to_be_bytes());
        out.extend_from_slice(text.as_bytes());
    }
    let mut bytes = b"LogiStream/rust-lean-audit/v1\0".to_vec();
    bytes.extend_from_slice(&env.theory.to_be_bytes());
    for text in [
        &env.toolchain,
        &env.toolchain_sha256,
        &env.prelude_sha256,
        &env.statement,
        &env.statement_sha256,
        &env.artifact_module,
        &env.artifact_sha256,
        &env.theorem,
        &env.check,
    ] {
        push(&mut bytes, text);
    }
    bytes.extend_from_slice(&(env.dependencies.len() as u64).to_be_bytes());
    for (name, digest) in &env.dependencies {
        push(&mut bytes, name);
        push(&mut bytes, digest);
    }
    bytes.extend_from_slice(&(profile.standard_axioms.len() as u64).to_be_bytes());
    for name in &profile.standard_axioms {
        push(&mut bytes, name);
    }
    let l = &profile.limits;
    for limit in [l.wall_ms, l.memory_bytes, l.heartbeats, l.output_bytes] {
        bytes.extend_from_slice(&limit.to_be_bytes());
    }
    sha256_hex(&bytes)
}

/// Only [`check_envelope`] builds this token. Neither theory nor profile
/// can be substituted at judgment time.
#[derive(Clone, Debug)]
pub struct Checked<'a> {
    pub(crate) profile: &'a LeanProfile,
    envelope_sha256: String,
    pub(crate) generated: Generated,
    empirical: BTreeSet<Atom>,
    pub(crate) check: String,
    pub(crate) artifact_module: String,
    pub(crate) theorem: String,
    pub(crate) artifact_sha256: String,
    /// Hypotheses in order, then the query: the statement as atoms.
    pub(crate) atoms: Vec<Atom>,
}

impl Checked<'_> {
    pub fn envelope_sha256(&self) -> &str {
        &self.envelope_sha256
    }
    pub fn generated(&self) -> &Generated {
        &self.generated
    }
}

/// Audit step 1: compare the envelope with what the trusted side generates and
/// hashes itself, before anything runs. Order: WrongTheory, then Mismatch.
pub fn check_envelope<'a>(
    theory: &Theory,
    profile: &'a LeanProfile,
    query: &Atom,
    hypotheses: &[Atom],
    env: &LeanEnvelope,
    artifact: &[u8],
) -> Result<Checked<'a>, LeanReject> {
    if profile.theory != theory.id() || env.theory != theory.id().value() {
        return Err(LeanReject::WrongTheory);
    }
    check_numbered(theory, profile, query, hypotheses, env, artifact)
}

/// [`check_envelope`] for the content of `theory` under the number that the
/// envelope names. The number alone does not identify a theory, so passing
/// this is no reason to run or admit anything.
pub(crate) fn check_numbered<'a>(
    theory: &Theory,
    profile: &'a LeanProfile,
    query: &Atom,
    hypotheses: &[Atom],
    env: &LeanEnvelope,
    artifact: &[u8],
) -> Result<Checked<'a>, LeanReject> {
    let g = generate_numbered(theory, env.theory, query, hypotheses);
    let source = std::str::from_utf8(artifact).map_err(|_| LeanReject::Mismatch)?;
    let allowed: BTreeSet<&str> = profile
        .dependencies
        .keys()
        .map(String::as_str)
        .chain([g.module.as_str()])
        .collect();
    let ok = env.toolchain == profile.toolchain
        && env.toolchain_sha256 == profile.toolchain_sha256
        && env.dependencies == profile.dependencies
        && env.prelude_sha256 == sha256_hex(g.prelude.as_bytes())
        && env.statement == g.statement
        && env.statement_sha256 == sha256_hex(g.statement.as_bytes())
        && env.artifact_sha256 == sha256_hex(artifact)
        && own_name(&env.artifact_module, &profile.dependencies)
        && own_name(&env.theorem, &profile.dependencies)
        && own_name(&env.check, &profile.dependencies)
        && env.theorem != env.check
        && imports(source).is_some_and(|i| i.iter().all(|m| allowed.contains(m)))
        // L16, stage 1 only: a textual guard. Stage 2 replays declarations.
        && !declares_in_prelude(source)
        && allowed_source(source);
    if !ok {
        return Err(LeanReject::Mismatch);
    }
    Ok(Checked {
        profile,
        envelope_sha256: audit_digest(env, profile),
        generated: g,
        empirical: hypotheses
            .iter()
            .filter(|h| !theory.axiom_atoms().contains(*h))
            .cloned()
            .collect(),
        check: env.check.clone(),
        artifact_module: env.artifact_module.clone(),
        theorem: env.theorem.clone(),
        artifact_sha256: env.artifact_sha256.clone(),
        atoms: hypotheses.iter().chain([query]).cloned().collect(),
    })
}

/// Stage-1 verdict over recorded output. `Consistent` means only that the
/// recorded report agrees with the contract; it is not an admission.
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum AuditVerdict {
    Consistent {
        axioms: BTreeSet<Atom>,
        rules: Vec<(Atom, Vec<Atom>)>,
        standard: BTreeSet<String>,
        empirical: BTreeSet<Atom>,
    },
    Rejected(LeanReject),
}

/// Audit steps 2-3 on a recorded report. Report schema (JSON object, exactly
/// these keys): `check` (string), `status` ("ok" | "error" | "timeout" |
/// "limit"), `sorry` (bool), `axioms` (array of strings), `heartbeats` (int).
/// Also required: `envelope` (exact lowercase hex from [`Checked::envelope_sha256`]).
pub fn judge(checked: &Checked<'_>, report: &str) -> AuditVerdict {
    use AuditVerdict::Rejected;
    let profile = checked.profile;
    let g = &checked.generated;
    let Some(Json::Object(r)) = Json::parse(report) else {
        return Rejected(LeanReject::Invalid);
    };
    let keys: BTreeSet<&str> = r.keys().map(String::as_str).collect();
    if keys
        != BTreeSet::from([
            "axioms",
            "check",
            "envelope",
            "heartbeats",
            "sorry",
            "status",
        ])
    {
        return Rejected(LeanReject::Invalid);
    }
    let (
        Json::String(check),
        Json::String(status),
        Json::Bool(sorry),
        Json::Array(axioms),
        Json::Int(beats),
    ) = (
        &r["check"],
        &r["status"],
        &r["sorry"],
        &r["axioms"],
        &r["heartbeats"],
    )
    else {
        return Rejected(LeanReject::Invalid);
    };
    if !matches!(&r["envelope"], Json::String(hash) if hash == &checked.envelope_sha256) {
        return Rejected(LeanReject::Invalid);
    }
    // Only a bound report can describe exhaustion for this check.
    if matches!(status.as_str(), "timeout" | "limit") || *beats > profile.limits.heartbeats {
        return Rejected(LeanReject::Exhausted);
    }
    if status != "ok" || *sorry || check != &checked.check {
        return Rejected(LeanReject::Invalid);
    }
    let mut out_axioms = BTreeSet::new();
    let mut rules = Vec::new();
    let mut standard = BTreeSet::new();
    let mut names = BTreeSet::new();
    for a in axioms {
        let Json::String(name) = a else {
            return Rejected(LeanReject::Invalid);
        };
        if !names.insert(name.as_str()) || FORBIDDEN.contains(&name.as_str()) {
            return Rejected(LeanReject::Invalid);
        }
        match g.axioms.get(name) {
            Some(Origin::Axiom(atom)) => {
                out_axioms.insert(atom.clone());
            }
            Some(Origin::Rule { head, body }) => rules.push((head.clone(), body.clone())),
            None if profile.standard_axioms.contains(name.as_str()) => {
                standard.insert(name.clone());
            }
            None => return Rejected(LeanReject::Invalid),
        }
    }
    AuditVerdict::Consistent {
        axioms: out_axioms,
        rules,
        standard,
        empirical: checked.empirical.clone(),
    }
}

/// Minimal strict JSON for audit reports: no floats, no escapes beyond `\"`
/// and `\\`, duplicate keys rejected.
#[derive(Clone, Debug, PartialEq)]
enum Json {
    Object(BTreeMap<String, Json>),
    Array(Vec<Json>),
    String(String),
    Bool(bool),
    Int(u64),
}

impl Json {
    fn parse(s: &str) -> Option<Self> {
        let mut p = Parser {
            s: s.as_bytes(),
            i: 0,
            depth: 0,
        };
        let v = p.value()?;
        p.ws();
        (p.i == p.s.len()).then_some(v)
    }
}

struct Parser<'a> {
    s: &'a [u8],
    i: usize,
    depth: u32,
}

impl Parser<'_> {
    fn ws(&mut self) {
        while self
            .s
            .get(self.i)
            .is_some_and(|b| matches!(b, b' ' | b'\t' | b'\n' | b'\r'))
        {
            self.i += 1;
        }
    }
    fn eat(&mut self, b: u8) -> bool {
        self.ws();
        let ok = self.s.get(self.i) == Some(&b);
        self.i += usize::from(ok);
        ok
    }
    fn value(&mut self) -> Option<Json> {
        self.ws();
        self.depth += 1;
        if self.depth > 16 {
            return None;
        }
        let v = match *self.s.get(self.i)? {
            b'{' => {
                self.i += 1;
                let mut m = BTreeMap::new();
                if !self.eat(b'}') {
                    loop {
                        self.ws();
                        let Json::String(k) = self.string()? else {
                            return None;
                        };
                        if !self.eat(b':') {
                            return None;
                        }
                        let v = self.value()?;
                        if m.insert(k, v).is_some() {
                            return None;
                        }
                        if self.eat(b'}') {
                            break;
                        }
                        if !self.eat(b',') {
                            return None;
                        }
                    }
                }
                Json::Object(m)
            }
            b'[' => {
                self.i += 1;
                let mut a = Vec::new();
                if !self.eat(b']') {
                    loop {
                        a.push(self.value()?);
                        if self.eat(b']') {
                            break;
                        }
                        if !self.eat(b',') {
                            return None;
                        }
                    }
                }
                Json::Array(a)
            }
            b'"' => self.string()?,
            b't' if self.s[self.i..].starts_with(b"true") => {
                self.i += 4;
                Json::Bool(true)
            }
            b'f' if self.s[self.i..].starts_with(b"false") => {
                self.i += 5;
                Json::Bool(false)
            }
            b'0'..=b'9' => {
                let start = self.i;
                while self.s.get(self.i).is_some_and(u8::is_ascii_digit) {
                    self.i += 1;
                }
                let digits = std::str::from_utf8(&self.s[start..self.i]).ok()?;
                if digits.len() > 1 && digits.starts_with('0') {
                    return None;
                }
                Json::Int(digits.parse().ok()?)
            }
            _ => return None,
        };
        self.depth -= 1;
        Some(v)
    }
    fn string(&mut self) -> Option<Json> {
        if self.s.get(self.i) != Some(&b'"') {
            return None;
        }
        self.i += 1;
        let mut out = Vec::new();
        loop {
            match *self.s.get(self.i)? {
                b'"' => break,
                b'\\' => {
                    self.i += 1;
                    match *self.s.get(self.i)? {
                        c @ (b'"' | b'\\') => out.push(c),
                        _ => return None,
                    }
                }
                c if c < 0x20 => return None,
                c => out.push(c),
            }
            self.i += 1;
        }
        self.i += 1;
        Some(Json::String(String::from_utf8(out).ok()?))
    }
}

/// FIPS 180-4 SHA-256 (the crate has no dependencies).
pub fn sha256_hex(data: &[u8]) -> String {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4,
        0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
        0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f,
        0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
        0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc,
        0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116,
        0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7,
        0xc67178f2,
    ];
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
        0x5be0cd19,
    ];
    let mut msg = data.to_vec();
    let bits = (data.len() as u64).wrapping_mul(8);
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bits.to_be_bytes());
    for block in msg.chunks_exact(64) {
        let mut w = [0u32; 64];
        for (t, word) in block.chunks_exact(4).enumerate() {
            w[t] = u32::from_be_bytes([word[0], word[1], word[2], word[3]]);
        }
        for t in 16..64 {
            let s0 = w[t - 15].rotate_right(7) ^ w[t - 15].rotate_right(18) ^ (w[t - 15] >> 3);
            let s1 = w[t - 2].rotate_right(17) ^ w[t - 2].rotate_right(19) ^ (w[t - 2] >> 10);
            w[t] = w[t - 16]
                .wrapping_add(s0)
                .wrapping_add(w[t - 7])
                .wrapping_add(s1);
        }
        let mut v = h;
        for t in 0..64 {
            let s1 = v[4].rotate_right(6) ^ v[4].rotate_right(11) ^ v[4].rotate_right(25);
            let ch = (v[4] & v[5]) ^ (!v[4] & v[6]);
            let t1 = v[7]
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[t])
                .wrapping_add(w[t]);
            let s0 = v[0].rotate_right(2) ^ v[0].rotate_right(13) ^ v[0].rotate_right(22);
            let maj = (v[0] & v[1]) ^ (v[0] & v[2]) ^ (v[1] & v[2]);
            let t2 = s0.wrapping_add(maj);
            v = [
                t1.wrapping_add(t2),
                v[0],
                v[1],
                v[2],
                v[3].wrapping_add(t1),
                v[4],
                v[5],
                v[6],
            ];
        }
        for (a, b) in h.iter_mut().zip(v) {
            *a = a.wrapping_add(b);
        }
    }
    h.iter().fold(String::with_capacity(64), |mut out, x| {
        let _ = write!(out, "{x:08x}");
        out
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn allowed_words_are_in_the_vocabulary_and_names_are_not() {
        let words: BTreeSet<&str> = VOCABULARY
            .lines()
            .map(|l| l.split_once(' ').unwrap().1)
            .collect();
        for w in ALLOWED_WORDS {
            assert!(words.contains(w), "{w}");
        }
        for w in REFUSED_NAMES {
            assert!(!words.contains(w), "{w}");
        }
        // The check depends on these two being the attribute syntax.
        assert!(words.contains("attribute") && ALLOWED_WORDS.contains(&"attribute"));
    }

    #[test]
    fn occurrences_follow_lean_tokens() {
        let hit = |s, w| occurrences(s, w).next().is_some();
        for s in [
            "macro",
            "(macro)",
            "1macro",
            "0x1macro",
            "'a'macro",
            "x.macro",
            "x.1macro",
            "λmacro",
            "«a»macro",
            "\"s\"macro",
            r"'\n'macro",
            r"'\x41'macro",
            r"'\u0041'macro",
            r"'\n'1macro",
            "1.e5macro",
            "h'macro",
            "macro\"",
            "macroα",
        ] {
            assert!(hit(s, "macro"), "{s}");
        }
        for s in ["macros", "macro_rules", "macro'", "my_macro", "x1macro"] {
            assert!(!hit(s, "macro"), "{s}");
        }
        assert!(hit("#evalx", "#eval") && hit("x#eval", "#eval"));
        assert!(hit("binop%x", "binop%") && hit("s!\"\"", "s!"));
        assert!(!hit("s!x", "s!") && !hit("refine'", "refine"));
    }
}
