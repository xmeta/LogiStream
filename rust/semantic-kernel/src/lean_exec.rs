//! Lean admission, stage 2a (#73, docs/lean-admission-contract.md): run the
//! pinned toolchain on an envelope that [`check_envelope`] accepted, and judge
//! the report this module produced itself. The result is still only an
//! [`AuditVerdict`]; issuing a `ProvenCert` is stage 2b and needs an
//! independent review of this executor first.
//!
//! Steps, each in a fresh process with a wall-clock limit, an output cap,
//! `-M` (memory, MB) and `maxHeartbeats`, an empty environment except
//! `LEAN_PATH`, and a throwaway work directory:
//!
//! 1. compile the generated prelude and the artifact to `.olean`;
//! 2. replay every constant of the prelude and of the artifact through the
//!    kernel with `leanchecker`, on top of the pinned toolchain's `Init`
//!    (the trusted base; `--fresh`, which also replays `Init`, takes about a
//!    minute and is left out);
//! 3. run `lean/verify.lean`, which loads the prelude and the artifact as
//!    data (no macros, syntax or initializers of the artifact run), checks
//!    that the named theorem's type is structurally the expected statement
//!    rebuilt from prelude names, adds `check := theorem` through the kernel,
//!    and recomputes the axioms by walking types and bodies;
//! 4. write the report and pass it to [`judge`].
//!
//! Not isolation: compiling the artifact runs its elaboration-time code
//! (`#eval`, macros) with this process's user rights. There is no network or
//! filesystem sandbox here, so stage 2a is only for artifacts run in a
//! disposable environment such as CI.
//!
//! [`check_envelope`]: crate::lean::check_envelope
use crate::lean::{constant, judge, predicate, sha256_hex, AuditVerdict, Checked, LeanReject};
use std::fmt::Write as _;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};

const VERIFY: &str = include_str!("../lean/verify.lean");

/// Files whose bytes make up the toolchain fingerprint. The `Init` `.olean`
/// libraries are neither hashed nor replayed (see step 2).
const FINGERPRINT: [&str; 6] = [
    "bin/lean",
    "bin/leanchecker",
    "lib/lean/libleanshared.so",
    "lib/lean/libleanshared_1.so",
    "lib/lean/libleanshared_2.so",
    "lib/lean/libInit_shared.so",
];

/// A located toolchain. The fingerprint is computed once here, so files
/// replaced afterwards are not noticed (stage 2a).
#[derive(Clone, Debug)]
pub struct LeanTools {
    bin: PathBuf,
    lean: PathBuf,
    leanchecker: PathBuf,
    libdir: PathBuf,
    version: String,
    fingerprint: String,
}

impl LeanTools {
    /// `root` is the toolchain directory (the one holding `bin/lean`).
    pub fn locate(root: &Path) -> io::Result<Self> {
        let lean = root.join("bin/lean");
        let leanchecker = root.join("bin/leanchecker");
        let libdir = root.join("lib/lean");
        let out = Command::new(&lean).arg("--version").env_clear().output()?;
        let version = String::from_utf8_lossy(&out.stdout).trim().to_string();
        let mut digest = Vec::new();
        for rel in FINGERPRINT {
            let bytes = fs::read(root.join(rel))?;
            digest.extend_from_slice(rel.as_bytes());
            digest.push(0);
            digest.extend_from_slice(sha256_hex(&bytes).as_bytes());
            digest.push(b'\n');
        }
        Ok(Self {
            bin: root.join("bin"),
            lean,
            leanchecker,
            libdir,
            version,
            fingerprint: sha256_hex(&digest),
        })
    }
    /// First line of `lean --version`.
    pub fn version(&self) -> &str {
        &self.version
    }
    /// SHA-256 over the names and SHA-256 of the [`FINGERPRINT`] files.
    pub fn fingerprint(&self) -> &str {
        &self.fingerprint
    }
    /// Whether the version line names `toolchain` (`leanprover/lean4:vX.Y.Z`).
    fn matches(&self, toolchain: &str) -> bool {
        toolchain
            .strip_prefix("leanprover/lean4:v")
            .is_some_and(|v| self.version.contains(&format!("(version {v},")))
    }
}

/// How one step ended.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Outcome {
    Ok,
    Failed,
    Timeout,
    Limit,
}

#[derive(Clone, Debug)]
pub struct Step {
    pub name: &'static str,
    pub outcome: Outcome,
    pub millis: u128,
    /// Captured stdout and stderr, cut at the output cap.
    pub output: String,
    /// Runs of this step; above 1 only after a crash (see [`ATTEMPTS`]).
    pub attempts: u32,
}

/// Everything one execution produced. `report` is the JSON given to
/// [`judge`]; `verdict` is its result.
#[derive(Clone, Debug)]
pub struct Execution {
    pub steps: Vec<Step>,
    pub report: String,
    pub verdict: AuditVerdict,
}

struct Limits {
    wall: Duration,
    output: u64,
    memory_mb: u64,
    heartbeats: u64,
}

/// Work directory removed on drop.
struct Work(PathBuf);

impl Drop for Work {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn work_dir() -> io::Result<Work> {
    static N: AtomicU64 = AtomicU64::new(0);
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |d| d.as_nanos());
    let dir = std::env::temp_dir().join(format!(
        "logistream-lean-{}-{nanos}-{}",
        std::process::id(),
        N.fetch_add(1, Ordering::Relaxed)
    ));
    fs::create_dir(&dir)?;
    let work = Work(dir);
    fs::create_dir(work.0.join("src"))?;
    fs::create_dir(work.0.join("tool"))?;
    Ok(work)
}

fn source_path(root: &Path, module: &str) -> PathBuf {
    let mut p = root.to_path_buf();
    for part in module.split('.') {
        p.push(part);
    }
    p.set_extension("lean");
    p
}

/// A step whose process was killed by a signal (a crash, not a verdict; seen
/// rarely from `leanchecker`) is run again, at most [`ATTEMPTS`] times in
/// all. A step that still crashes stays `Failed`, so the result is `Invalid`.
const ATTEMPTS: u32 = 3;

fn run(name: &'static str, mut cmd: Command, work: &Path, limits: &Limits) -> io::Result<Step> {
    let mut attempts = 1;
    loop {
        let (mut step, crashed) = run_once(name, &mut cmd, work, limits)?;
        step.attempts = attempts;
        if !crashed || attempts == ATTEMPTS {
            return Ok(step);
        }
        attempts += 1;
    }
}

fn run_once(
    name: &'static str,
    cmd: &mut Command,
    work: &Path,
    limits: &Limits,
) -> io::Result<(Step, bool)> {
    let log = work.join(format!("{name}.log"));
    let file = fs::File::create(&log)?;
    let start = Instant::now();
    let mut child = cmd
        .stdin(Stdio::null())
        .stdout(file.try_clone()?)
        .stderr(file)
        .spawn()?;
    let status = loop {
        if let Some(status) = child.try_wait()? {
            break Some(status);
        }
        if start.elapsed() > limits.wall || fs::metadata(&log)?.len() > limits.output {
            let _ = child.kill();
            let _ = child.wait();
            break None;
        }
        std::thread::sleep(Duration::from_millis(5));
    };
    let millis = start.elapsed().as_millis();
    let bytes = fs::read(&log)?;
    let over = bytes.len() as u64 > limits.output;
    let cut = &bytes[..bytes.len().min(limits.output as usize)];
    let mut output = String::from_utf8_lossy(cut).into_owned();
    let exhausted = [
        "maximum number of heartbeats",
        "deterministic timeout",
        "out of memory",
    ]
    .iter()
    .any(|m| output.contains(m));
    let outcome = match status {
        None if over => Outcome::Limit,
        None => Outcome::Timeout,
        Some(_) if over || exhausted => Outcome::Limit,
        Some(s) if s.success() => Outcome::Ok,
        Some(_) => Outcome::Failed,
    };
    let crashed = status.is_some_and(|s| s.code().is_none());
    if let Some(s) = status.filter(|s| !s.success()) {
        output.push_str(&format!("\n[{s}]"));
    }
    let step = Step {
        name,
        outcome,
        millis,
        output,
        attempts: 1,
    };
    Ok((step, crashed))
}

fn report_name(name: &str) -> bool {
    !name.is_empty()
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'.')
}

/// Runs steps 1-4 for an envelope that already passed [`check_envelope`].
/// `Err(Mismatch)` before anything runs if the artifact bytes, the toolchain
/// version or the toolchain fingerprint differ from the checked envelope and
/// profile, or if the profile allows dependencies (not supported in 2a).
///
/// [`check_envelope`]: crate::lean::check_envelope
pub fn execute(
    checked: &Checked<'_>,
    artifact: &[u8],
    tools: &LeanTools,
) -> io::Result<Result<Execution, LeanReject>> {
    let profile = checked.profile;
    if sha256_hex(artifact) != checked.artifact_sha256
        || !tools.matches(&profile.toolchain)
        || tools.fingerprint != profile.toolchain_sha256
        || !profile.dependencies.is_empty()
    {
        return Ok(Err(LeanReject::Mismatch));
    }
    let l = &profile.limits;
    let limits = Limits {
        wall: Duration::from_millis(l.wall_ms),
        output: l.output_bytes,
        memory_mb: (l.memory_bytes >> 20).max(1),
        heartbeats: l.heartbeats,
    };
    let work = work_dir()?;
    let src = work.0.join("src");
    let lean_path = format!("{}:{}", src.display(), tools.libdir.display());
    // The prelude is generated here, so the profile's heartbeat limit is
    // applied to the artifact and the recheck only.
    let lean = |args: &[&str], heartbeats: bool| {
        let mut c = Command::new(&tools.lean);
        c.env_clear()
            .env("LEAN_PATH", &lean_path)
            .env("PATH", &tools.bin)
            .current_dir(&src)
            .arg(format!("-M{}", limits.memory_mb));
        if heartbeats {
            c.arg(format!("-DmaxHeartbeats={}", limits.heartbeats));
        }
        c.args(args);
        c
    };
    let g = &checked.generated;
    let mut steps = Vec::new();
    for (name, module, bytes) in [
        ("prelude", g.module(), g.prelude().as_bytes()),
        ("artifact", checked.artifact_module.as_str(), artifact),
    ] {
        let path = source_path(&src, module);
        fs::create_dir_all(path.parent().unwrap_or(&src))?;
        fs::write(&path, bytes)?;
        let olean = path.with_extension("olean");
        let (p, o) = (path.display().to_string(), olean.display().to_string());
        let cmd = lean(&["-o", &o, &p], name == "artifact");
        steps.push(run(name, cmd, &work.0, &limits)?);
        if steps.last().is_some_and(|s| s.outcome != Outcome::Ok) {
            break;
        }
    }
    if steps.len() == 2 && steps.iter().all(|s| s.outcome == Outcome::Ok) {
        let mut c = Command::new(&tools.leanchecker);
        c.env_clear()
            .env("LEAN_PATH", &lean_path)
            .env("PATH", &tools.bin)
            .current_dir(&src)
            .args([g.module(), checked.artifact_module.as_str()]);
        steps.push(run("replay", c, &work.0, &limits)?);
    }
    let mut axioms = Vec::new();
    let mut verified = false;
    if steps.len() == 3 && steps[2].outcome == Outcome::Ok {
        let script = work.0.join("tool/verify.lean");
        fs::write(&script, VERIFY)?;
        let mut args = vec![
            "--run".to_string(),
            script.display().to_string(),
            limits.heartbeats.to_string(),
            g.module().to_string(),
            checked.artifact_module.clone(),
            checked.theorem.clone(),
            checked.check.clone(),
        ];
        for a in &checked.atoms {
            args.push(predicate(a.predicate).into());
            args.push(constant(&a.args[0]));
            args.push(constant(&a.args[1]));
        }
        let refs: Vec<&str> = args.iter().map(String::as_str).collect();
        let mut step = run("verify", lean(&refs, false), &work.0, &limits)?;
        let mut status = None;
        for line in step.output.lines() {
            if let Some(a) = line.strip_prefix("AXIOM ") {
                axioms.push(a.to_string());
            } else if let Some(s) = line.strip_prefix("STATUS ") {
                status = Some(s.to_string());
            }
        }
        match (step.outcome, status.as_deref()) {
            (Outcome::Ok, Some("ok")) => verified = true,
            (Outcome::Ok, Some("limit")) => step.outcome = Outcome::Limit,
            (Outcome::Ok, _) => step.outcome = Outcome::Failed,
            _ => {}
        }
        steps.push(step);
    }
    let status = if steps.iter().any(|s| s.outcome == Outcome::Timeout) {
        "timeout"
    } else if steps.iter().any(|s| s.outcome == Outcome::Limit) {
        "limit"
    } else if verified && axioms.iter().all(|a| report_name(a)) {
        "ok"
    } else {
        axioms.clear();
        "error"
    };
    let sorry = axioms.iter().any(|a| a == "sorryAx")
        || steps
            .iter()
            .any(|s| s.output.contains("declaration uses 'sorry'"));
    let mut report = format!(
        "{{\"axioms\":[{}],\"check\":\"{}\",\"envelope\":\"{}\",\"heartbeats\":0,\"sorry\":{sorry},\"status\":\"{status}\"}}",
        axioms.iter().fold(String::new(), |mut acc, a| {
            if !acc.is_empty() {
                acc.push(',');
            }
            let _ = write!(acc, "\"{a}\"");
            acc
        }),
        checked.check,
        checked.envelope_sha256(),
    );
    report.shrink_to_fit();
    let verdict = judge(checked, &report);
    Ok(Ok(Execution {
        steps,
        report,
        verdict,
    }))
}
