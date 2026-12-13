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

/// Standard axioms a profile may opt into. Everything else outside the
/// prelude is rejected.
pub const STANDARD_AXIOMS: [&str; 3] = ["propext", "Quot.sound", "Classical.choice"];
const FORBIDDEN: [&str; 3] = ["sorryAx", "Lean.ofReduceBool", "Lean.trustCompiler"];

fn constant(token: &str) -> String {
    // Tokens are [a-z][a-z0-9_]*; the prefix keeps keywords out and the map injective.
    format!("c_{token}")
}

fn predicate(p: Predicate) -> &'static str {
    match p {
        Predicate::Ancestor => "ancestor",
        Predicate::Likes => "likes",
        Predicate::Parent => "parent",
        Predicate::Prami => "prami",
    }
}

/// Module name of the prelude generated for one theory.
pub fn prelude_module(theory: TheoryId) -> String {
    format!("LogiStream.T{}", theory.value())
}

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
    pub module: String,
    pub prelude: String,
    pub statement: String,
    /// Fully qualified prelude axiom name -> what it stands for in #71 terms.
    pub axioms: BTreeMap<String, Origin>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Origin {
    Axiom(Atom),
    Rule { head: Atom, body: Vec<Atom> },
}

pub fn generate(theory: &Theory, query: &Atom, hypotheses: &[Atom]) -> Generated {
    let module = prelude_module(theory.id());
    let mut prelude = format!("namespace {module}\n\ninductive C : Type where\n");
    for c in universe(theory, query, hypotheses) {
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

fn qualified(name: &str) -> bool {
    !name.is_empty()
        && name.split('.').all(|part| {
            let mut b = part.bytes();
            matches!(b.next(), Some(b'A'..=b'Z' | b'a'..=b'z' | b'_'))
                && b.all(|c| c.is_ascii_alphanumeric() || c == b'_')
        })
}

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
    toolchain: String,
    toolchain_sha256: String,
    dependencies: BTreeMap<String, String>,
    standard_axioms: BTreeSet<&'static str>,
    limits: Limits,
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
        (hex64(toolchain_sha256)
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
    env.theory = seen["theory"].parse().ok()?;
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

fn imports(source: &str) -> Option<Vec<&str>> {
    let mut out = Vec::new();
    for line in source.lines() {
        let line = line.trim();
        if let Some(rest) = line.strip_prefix("import ") {
            for m in rest.split_whitespace() {
                if !qualified(m) {
                    return None;
                }
                out.push(m);
            }
        }
    }
    Some(out)
}

/// Audit step 1: compare the envelope with what the trusted side generates and
/// hashes itself, before anything runs. Order: WrongTheory, then Mismatch.
pub fn check_envelope(
    theory: &Theory,
    profile: &LeanProfile,
    query: &Atom,
    hypotheses: &[Atom],
    env: &LeanEnvelope,
    artifact: &[u8],
) -> Result<Generated, LeanReject> {
    if profile.theory != theory.id() || env.theory != theory.id().value() {
        return Err(LeanReject::WrongTheory);
    }
    let g = generate(theory, query, hypotheses);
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
        && qualified(&env.artifact_module)
        && qualified(&env.theorem)
        && qualified(&env.check)
        && env.theorem != env.check
        && imports(source).is_some_and(|i| i.iter().all(|m| allowed.contains(m)))
        // L16, stage 1 only: a textual guard. Stage 2 replays declarations.
        && !source
            .lines()
            .any(|l| !l.trim_start().starts_with("import ") && l.contains(&g.module));
    ok.then_some(g).ok_or(LeanReject::Mismatch)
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
pub fn judge(
    g: &Generated,
    theory: &Theory,
    profile: &LeanProfile,
    env: &LeanEnvelope,
    hypotheses: &[Atom],
    report: &str,
) -> AuditVerdict {
    use AuditVerdict::Rejected;
    let Some(Json::Object(r)) = Json::parse(report) else {
        return Rejected(LeanReject::Invalid);
    };
    let keys: BTreeSet<&str> = r.keys().map(String::as_str).collect();
    if keys != BTreeSet::from(["axioms", "check", "heartbeats", "sorry", "status"]) {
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
    match status.as_str() {
        "timeout" | "limit" => return Rejected(LeanReject::Exhausted),
        "ok" => {}
        _ => return Rejected(LeanReject::Invalid),
    }
    if *beats > profile.limits.heartbeats {
        return Rejected(LeanReject::Exhausted);
    }
    if *sorry || check != &env.check {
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
    let empirical = hypotheses
        .iter()
        .filter(|h| !theory.axiom_atoms().contains(*h))
        .cloned()
        .collect();
    AuditVerdict::Consistent {
        axioms: out_axioms,
        rules,
        standard,
        empirical,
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
        while self.s.get(self.i).is_some_and(|b| b.is_ascii_whitespace()) {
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
    h.iter().map(|x| format!("{x:08x}")).collect()
}
