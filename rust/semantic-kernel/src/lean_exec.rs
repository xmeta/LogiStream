//! Lean admission, stage 2a (#73, docs/lean-admission-contract.md): run the
//! pinned toolchain on an envelope that [`check_envelope`] accepted, and judge
//! the report this module produced itself. The result is still only an
//! [`AuditVerdict`]; issuing a `ProvenCert` is stage 2b and needs an
//! independent review of this executor first.
//!
//! The toolchain is located once with every file of the pinned manifest
//! checked by SHA-256 (binaries, every `lib/lean/*.so`, and for `Init`,
//! `Lean` and `Std` every `.olean`, `.olean.server`, `.olean.private`,
//! `.ir` and `.ir.sig`); before and after each run their size, times, device
//! and inode are checked again. The recheck reports, for the prelude and the
//! artifact only, the path that the same module search resolves, which must
//! be the frozen copy; the frozen directory must hold nothing else after the
//! run. Which files `Init` and the recheck's own `import Lean` actually
//! loaded is not checked (stage 2b); they are pinned only through the
//! manifest checks above.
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

/// Pinned manifest of the toolchain (`sha256sum` format). CI checks every
/// listed file; the executor uses it for the exact set of `Init` modules.
const MANIFEST: &str = include_str!("../lean/toolchain-v4.36.0-x86_64-linux.sha256");

/// SHA-256 of the pinned manifest: the toolchain fingerprint a profile
/// names. A profile pinned to it accepts only a toolchain that matched the
/// manifest when located.
pub fn manifest_sha256() -> String {
    sha256_hex(MANIFEST.as_bytes())
}

/// Module name of a manifest `.olean` path under `lib/lean/`.
fn olean_module(rel: &str) -> Option<String> {
    Some(
        rel.strip_prefix("lib/lean/")?
            .strip_suffix(".olean")?
            .replace('/', "."),
    )
}

/// `Init` module names from [`MANIFEST`] (`lib/lean/Init/Data.olean` is
/// `Init.Data`).
fn init_modules() -> Vec<String> {
    manifest_entries()
        .filter_map(|(_, rel)| olean_module(rel))
        .filter(|m| m == "Init" || m.starts_with("Init."))
        .collect()
}

/// `.olean` files under the toolchain's `Init` tree that the manifest does
/// not list (a module added there would otherwise be trusted as `Init`),
/// and any symbolic link in that tree.
fn extra_init_oleans(libdir: &Path, known: &[String]) -> io::Result<Vec<String>> {
    let mut extra = Vec::new();
    let mut todo = vec![libdir.join("Init")];
    if libdir.join("Init.olean").exists() && !known.iter().any(|m| m == "Init") {
        extra.push("Init".to_string());
    }
    while let Some(dir) = todo.pop() {
        for entry in fs::read_dir(&dir)? {
            let entry = entry?;
            let path = entry.path();
            let kind = entry.file_type()?;
            if kind.is_symlink() {
                // Links are never followed; any link in the tree fails the step.
                extra.push(path.display().to_string());
            } else if kind.is_dir() {
                todo.push(path);
            } else if path.extension().is_some_and(|e| e == "olean") {
                let rel = path
                    .strip_prefix(libdir)
                    .unwrap_or(&path)
                    .with_extension("");
                let module = rel
                    .components()
                    .map(|c| c.as_os_str().to_string_lossy())
                    .collect::<Vec<_>>()
                    .join(".");
                if !known.contains(&module) {
                    extra.push(module);
                }
            }
        }
    }
    Ok(extra)
}

/// One manifest entry: its path relative to the toolchain directory, its
/// SHA-256, and the size and modification time seen when it was verified.
#[derive(Clone, Debug)]
struct Pinned {
    rel: String,
    stamp: Stamp,
}

/// What `unchanged` compares: size and modification time, and on Unix also
/// device, inode and change time (`ctime`, which a user cannot set back).
#[derive(Clone, Debug, Eq, PartialEq)]
struct Stamp {
    len: u64,
    modified: Option<std::time::SystemTime>,
    #[cfg(unix)]
    unix: (u64, u64, i64, i64),
}

fn stamp(meta: &fs::Metadata) -> Stamp {
    #[cfg(unix)]
    use std::os::unix::fs::MetadataExt;
    Stamp {
        len: meta.len(),
        modified: meta.modified().ok(),
        #[cfg(unix)]
        unix: (meta.dev(), meta.ino(), meta.ctime(), meta.ctime_nsec()),
    }
}

fn manifest_entries() -> impl Iterator<Item = (&'static str, &'static str)> {
    MANIFEST.lines().filter_map(|l| {
        let (hash, rel) = l.split_once("  ")?;
        Some((hash, rel))
    })
}

/// A located toolchain whose every [`MANIFEST`] file matched its pinned
/// SHA-256 when located. Afterwards only each file's [`Stamp`] is rechecked
/// (cheap), around every run.
#[derive(Clone, Debug)]
pub struct LeanTools {
    bin: PathBuf,
    lean: PathBuf,
    leanchecker: PathBuf,
    libdir: PathBuf,
    root: PathBuf,
    version: String,
    fingerprint: String,
    pinned: Vec<Pinned>,
}

impl LeanTools {
    /// `root` is the toolchain directory (the one holding `bin/lean`). Fails
    /// with `InvalidData` if any manifest file is missing or differs.
    pub fn locate(root: &Path) -> io::Result<Self> {
        let root = &fs::canonicalize(root)?;
        let lean = root.join("bin/lean");
        let leanchecker = root.join("bin/leanchecker");
        let libdir = root.join("lib/lean");
        let mut pinned = Vec::new();
        for (hash, rel) in manifest_entries() {
            let path = root.join(rel);
            let meta = fs::symlink_metadata(&path)?;
            if !meta.is_file() || sha256_hex(&fs::read(&path)?) != hash {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    format!("toolchain file differs from the manifest: {rel}"),
                ));
            }
            pinned.push(Pinned {
                rel: rel.to_string(),
                stamp: stamp(&meta),
            });
        }
        let out = Command::new(&lean).arg("--version").env_clear().output()?;
        let version = String::from_utf8_lossy(&out.stdout).trim().to_string();
        Ok(Self {
            bin: root.join("bin"),
            lean,
            leanchecker,
            libdir,
            root: root.to_path_buf(),
            version,
            fingerprint: manifest_sha256(),
            pinned,
        })
    }
    /// Every pinned file still has the [`Stamp`] it had when verified.
    fn unchanged(&self) -> io::Result<bool> {
        for p in &self.pinned {
            let meta = fs::symlink_metadata(self.root.join(&p.rel))?;
            if !meta.is_file() || stamp(&meta) != p.stamp {
                return Ok(false);
            }
        }
        Ok(true)
    }
    /// First line of `lean --version`.
    pub fn version(&self) -> &str {
        &self.version
    }
    /// [`manifest_sha256`]: the toolchain matched that manifest.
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
    /// Raw stdout/stderr is capped before decoding; supervisor diagnostics may follow.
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
    fs::create_dir(work.0.join("check"))?;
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

/// A step whose process was killed by a signal without any resource limit
/// being reached (a crash, not a verdict; seen rarely from `leanchecker`) is
/// run again, at most [`ATTEMPTS`] times in all. A step that still crashes
/// stays `Failed`, so the result is `Invalid`. `Timeout` and `Limit` are
/// final and never retried (see [`classify`]).
const ATTEMPTS: u32 = 3;

/// How a process ended, when it ended by itself.
#[derive(Clone, Copy, Debug)]
struct Exit {
    success: bool,
    /// Terminated by a signal (no exit code).
    signaled: bool,
}

/// What the parent saw about resources. `exhausted` is Lean's own
/// exhaustion diagnostic, counted only for steps other than the recheck.
#[derive(Clone, Copy, Debug, Default)]
struct Observed {
    late: bool,
    over: bool,
    exhausted: bool,
}

/// Outcome of one attempt, and whether it may be retried. Precedence:
/// wall clock (also when the process exited, or was killed: `None`), then
/// output cap, then success, then Lean's exhaustion diagnostic, then
/// failure. Only a `Failed` attempt that ended by a signal is retryable, so
/// a resource outcome is terminal.
fn classify(exit: Option<Exit>, seen: Observed) -> (Outcome, bool) {
    let outcome = match exit {
        _ if seen.late => Outcome::Timeout,
        None if seen.over => Outcome::Limit,
        None => Outcome::Timeout,
        Some(_) if seen.over => Outcome::Limit,
        Some(e) if e.success => Outcome::Ok,
        Some(_) if seen.exhausted => Outcome::Limit,
        Some(_) => Outcome::Failed,
    };
    let retry = outcome == Outcome::Failed && exit.is_some_and(|e| e.signaled);
    (outcome, retry)
}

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

/// Stops every process left in the step's process group. A process that
/// left the group (for example with `setsid`) is not reached; containing
/// those needs the sandbox of stage 2b.
fn kill_group(pid: u32) {
    #[cfg(unix)]
    let _ = Command::new("kill")
        .args(["-KILL", "--", &format!("-{pid}")])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
    #[cfg(not(unix))]
    let _ = pid;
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
    // Own process group, so descendants that outlive the step can be stopped.
    #[cfg(unix)]
    std::os::unix::process::CommandExt::process_group(&mut *cmd, 0);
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
    kill_group(child.id());
    let millis = start.elapsed().as_millis();
    // A step that ran past the wall clock is a timeout even if it exited.
    let late = start.elapsed() > limits.wall;
    // Read at most one byte past the cap, whatever the file grew to.
    let mut bytes = Vec::new();
    io::Read::read_to_end(
        &mut io::Read::take(fs::File::open(&log)?, limits.output.saturating_add(1)),
        &mut bytes,
    )?;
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
    let exit = status.map(|s| Exit {
        success: s.success(),
        signaled: s.code().is_none(),
    });
    let (outcome, crashed) = classify(
        exit,
        Observed {
            late,
            over,
            exhausted: exhausted && name != "verify",
        },
    );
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

/// The frozen directory holds exactly the two copies written there, so no
/// module (in particular no `Init` module) can resolve to it otherwise.
fn frozen_only(dir: &Path, frozen: &[(PathBuf, String)]) -> io::Result<Result<(), String>> {
    let mut found = Vec::new();
    let mut todo = vec![dir.to_path_buf()];
    while let Some(d) = todo.pop() {
        for entry in fs::read_dir(&d)? {
            let entry = entry?;
            let kind = entry.file_type()?;
            if kind.is_dir() {
                todo.push(entry.path());
            } else {
                found.push(entry.path());
            }
        }
    }
    found.sort();
    let mut expected: Vec<PathBuf> = frozen.iter().map(|(p, _)| p.clone()).collect();
    expected.sort();
    Ok(if found == expected {
        Ok(())
    } else {
        Err(format!("frozen directory holds {found:?}"))
    })
}

/// Every module the recheck reported came from the expected file: the frozen
/// copy for the prelude and the artifact. The recheck does not report `Init`
/// modules (see [`frozen_only`]); a reported one must still be a manifest
/// module at its toolchain path. Both audited modules must be reported.
fn provenance(
    loaded: &[String],
    audited: &[&str; 2],
    frozen: &Path,
    libdir: &Path,
) -> Result<(), String> {
    let inits = init_modules();
    let mut seen = [false; 2];
    for line in loaded {
        let (module, path) = line.split_once(' ').ok_or("malformed MODULE line")?;
        let root = match audited.iter().position(|m| *m == module) {
            Some(i) => {
                seen[i] = true;
                frozen
            }
            None if inits.iter().any(|m| m == module) => libdir,
            None => return Err(format!("unexpected module {module}")),
        };
        let expected = source_path(root, module).with_extension("olean");
        if Path::new(path) != expected {
            return Err(format!("{module} loaded from {path}"));
        }
    }
    if seen != [true, true] {
        return Err("audited modules not loaded".into());
    }
    Ok(())
}

fn report_name(name: &str) -> bool {
    !name.is_empty()
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'.')
}

/// Record an independent mismatch without losing a resource outcome that
/// the supervisor already observed. A child's report does not set an
/// outcome before the independent integrity checks.
fn fail_integrity(step: &mut Step, detail: &str) {
    if !matches!(step.outcome, Outcome::Timeout | Outcome::Limit) {
        step.outcome = Outcome::Failed;
    }
    step.output.push('\n');
    step.output.push_str(detail);
}

#[derive(Debug, Default, Eq, PartialEq)]
struct RecheckReport {
    loaded: Vec<String>,
    axioms: Vec<String>,
}

/// Both independent postchecks contribute diagnostics, even when one cannot
/// be completed. Only a complete report can reach the provenance check.
fn finish_recheck(
    step: &mut Step,
    frozen: io::Result<bool>,
    toolchain: io::Result<bool>,
) -> Option<RecheckReport> {
    for (result, changed, unavailable) in [
        (
            frozen,
            ".olean changed during the recheck",
            ".olean postcheck could not be completed",
        ),
        (
            toolchain,
            "toolchain changed during the run",
            "toolchain postcheck could not be completed",
        ),
    ] {
        match result {
            Ok(true) => {}
            Ok(false) => fail_integrity(step, changed),
            Err(e) => fail_integrity(step, &format!("{unavailable} ({:?})", e.kind())),
        }
    }
    if step.outcome != Outcome::Ok {
        return None;
    }

    let mut report = RecheckReport::default();
    let mut status = None;
    for line in step.output.lines() {
        let record = match line.split_ascii_whitespace().next() {
            Some(record @ ("STATUS" | "AXIOM" | "MODULE")) => record,
            _ => continue, // Ordinary diagnostics, including ERROR after STATUS.
        };
        let value = line
            .strip_prefix(record)
            .and_then(|tail| tail.strip_prefix(' '));
        match (record, value) {
            ("STATUS", Some(status_word)) if status.is_none() => status = Some(status_word),
            ("AXIOM", Some(a)) if status.is_none() && report_name(a) => {
                report.axioms.push(a.into())
            }
            ("MODULE", Some(m)) if status.is_none() && !m.is_empty() => {
                report.loaded.push(m.into())
            }
            _ => {
                // Missing payload, duplicate STATUS, or evidence after STATUS.
                step.outcome = Outcome::Failed;
                return None;
            }
        }
    }
    step.outcome = match status {
        Some("ok") => return Some(report),
        Some("limit") => Outcome::Limit,
        _ => Outcome::Failed,
    };
    None
}

/// Runs steps 1-4 for an envelope that already passed [`check_envelope`].
/// `Err(Mismatch)` before anything runs if the artifact bytes, the toolchain
/// version or the toolchain fingerprint differ from the checked envelope and
/// profile, a pinned toolchain file changed since it was located, or the
/// profile allows dependencies (not supported in 2a).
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
        || !tools.unchanged()?
    {
        return Ok(Err(LeanReject::Mismatch));
    }
    let l = &profile.limits;
    let limits = Limits {
        wall: Duration::from_millis(l.wall_ms),
        output: l.output_bytes,
        // `LeanProfile::new` refuses less than 1 MiB; whole MiB, rounded down.
        memory_mb: l.memory_bytes >> 20,
        heartbeats: l.heartbeats,
    };
    let work = work_dir()?;
    let src = work.0.join("src");
    let checked_dir = work.0.join("check");
    let lib = tools.libdir.display();
    let compile_path = format!("{}:{lib}", src.display());
    let check_path = format!("{}:{lib}", checked_dir.display());
    // The prelude is generated here, so the profile's heartbeat limit is
    // applied to the artifact and the recheck only.
    let lean = |args: &[&str], heartbeats: bool, path: &str, dir: &Path| {
        let mut c = Command::new(&tools.lean);
        c.env_clear()
            .env("LEAN_PATH", path)
            .env("PATH", &tools.bin)
            .current_dir(dir)
            .arg(format!("-M{}", limits.memory_mb));
        if heartbeats {
            c.arg(format!("-DmaxHeartbeats={}", limits.heartbeats));
        }
        c.args(args);
        c
    };
    let g = &checked.generated;
    let module_names = [g.module(), checked.artifact_module.as_str()];
    let mut steps = Vec::new();
    // SHA-256 of the prelude `.olean`, taken before any artifact code runs.
    let mut prelude_olean = String::new();
    for (name, module, bytes) in [
        ("prelude", module_names[0], g.prelude().as_bytes()),
        ("artifact", module_names[1], artifact),
    ] {
        let path = source_path(&src, module);
        fs::create_dir_all(path.parent().unwrap_or(&src))?;
        fs::write(&path, bytes)?;
        let olean = path.with_extension("olean");
        let (p, o) = (path.display().to_string(), olean.display().to_string());
        let cmd = lean(&["-o", &o, &p], name == "artifact", &compile_path, &src);
        steps.push(run(name, cmd, &work.0, &limits)?);
        if steps.last().is_some_and(|s| s.outcome != Outcome::Ok) {
            break;
        }
        if name == "prelude" {
            prelude_olean = sha256_hex(&fs::read(&olean)?);
        }
    }
    // Replay and recheck read copies in a directory the artifact's compile
    // never saw. The prelude copy must be the bytes compiled before the
    // artifact ran; the artifact copy is fixed here and rechecked below.
    let mut frozen = Vec::new();
    if steps.len() == 2 && steps.iter().all(|s| s.outcome == Outcome::Ok) {
        let mut out = String::new();
        for module in module_names {
            let to = source_path(&checked_dir, module).with_extension("olean");
            fs::create_dir_all(to.parent().unwrap_or(&checked_dir))?;
            let bytes = fs::read(source_path(&src, module).with_extension("olean"))?;
            fs::write(&to, &bytes)?;
            frozen.push((to, sha256_hex(&bytes)));
        }
        let extra = extra_init_oleans(&tools.libdir, &init_modules())?;
        let outcome = if frozen[0].1 != prelude_olean {
            out.push_str("prelude .olean changed after the artifact ran");
            Outcome::Failed
        } else if !extra.is_empty() {
            out.push_str(&format!("Init modules not in the manifest: {extra:?}"));
            Outcome::Failed
        } else {
            Outcome::Ok
        };
        steps.push(Step {
            name: "freeze",
            outcome,
            millis: 0,
            output: out,
            attempts: 1,
        });
    }
    let unchanged = |frozen: &[(PathBuf, String)]| -> io::Result<bool> {
        for (path, hash) in frozen {
            if sha256_hex(&fs::read(path)?) != *hash {
                return Ok(false);
            }
        }
        Ok(true)
    };
    if steps.len() == 3 && steps.iter().all(|s| s.outcome == Outcome::Ok) {
        let mut c = Command::new(&tools.leanchecker);
        c.env_clear()
            .env("LEAN_PATH", &check_path)
            .env("PATH", &tools.bin)
            .current_dir(&checked_dir)
            .args(module_names);
        steps.push(run("replay", c, &work.0, &limits)?);
    }
    let mut axioms = Vec::new();
    let mut verified = false;
    if steps.len() == 4 && steps[3].outcome == Outcome::Ok && unchanged(&frozen)? {
        let script = work.0.join("tool/verify.lean");
        fs::write(&script, VERIFY)?;
        let init_list = work.0.join("tool/init-modules.txt");
        fs::write(&init_list, init_modules().join("\n"))?;
        let mut args = vec![
            "--run".to_string(),
            script.display().to_string(),
            init_list.display().to_string(),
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
        let cmd = lean(&refs, false, &check_path, &checked_dir);
        let mut step = run("verify", cmd, &work.0, &limits)?;
        if let Some(report) = finish_recheck(&mut step, unchanged(&frozen), tools.unchanged()) {
            let only_copies = frozen_only(&checked_dir, &frozen)?;
            if let Err(e) = provenance(&report.loaded, &module_names, &checked_dir, &tools.libdir)
                .and(only_copies)
            {
                fail_integrity(&mut step, &format!("provenance: {e}"));
            } else {
                verified = true;
                axioms = report.axioms;
            }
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn manifest_lists_init_modules_and_extra_ones_are_found() {
        let known = init_modules();
        assert!(known.iter().any(|m| m == "Init"));
        assert!(known.iter().any(|m| m == "Init.Prelude"));
        assert!(known.iter().all(|m| m == "Init" || m.starts_with("Init.")));
        let work = work_dir().unwrap();
        let lib = work.0.join("lib");
        fs::create_dir_all(lib.join("Init/Data")).unwrap();
        fs::write(lib.join("Init.olean"), b"").unwrap();
        fs::write(lib.join("Init/Prelude.olean"), b"").unwrap();
        assert!(extra_init_oleans(&lib, &known).unwrap().is_empty());
        fs::write(lib.join("Init/Data/Evil.olean"), b"").unwrap();
        assert_eq!(
            extra_init_oleans(&lib, &known).unwrap(),
            vec!["Init.Data.Evil".to_string()]
        );
    }

    #[test]
    fn provenance_accepts_only_frozen_copies_and_pinned_init() {
        let frozen = Path::new("/w/check");
        let lib = Path::new("/t/lib/lean");
        let audited = ["LogiStream.T1.Uabc", "Proofs.Q"];
        let good = vec![
            "Init.Prelude /t/lib/lean/Init/Prelude.olean".to_string(),
            "LogiStream.T1.Uabc /w/check/LogiStream/T1/Uabc.olean".to_string(),
            "Proofs.Q /w/check/Proofs/Q.olean".to_string(),
        ];
        assert_eq!(provenance(&good, &audited, frozen, lib), Ok(()));
        for (i, bad) in [
            "Init.Prelude /w/check/Init/Prelude.olean",
            "LogiStream.T1.Uabc /w/src/LogiStream/T1/Uabc.olean",
            "Proofs.Q /t/lib/lean/Proofs/Q.olean",
        ]
        .into_iter()
        .enumerate()
        {
            let mut lines = good.clone();
            lines[i] = bad.to_string();
            assert!(provenance(&lines, &audited, frozen, lib).is_err(), "{bad}");
        }
        let mut extra = good.clone();
        extra.push("Init.Evil /t/lib/lean/Init/Evil.olean".into());
        assert!(provenance(&extra, &audited, frozen, lib).is_err());
        assert!(provenance(&good[..2], &audited, frozen, lib).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn wall_clock_wins_and_log_reads_are_capped() {
        let work = work_dir().unwrap();
        let limits = |wall_ms, output| Limits {
            wall: Duration::from_millis(wall_ms),
            output,
            memory_mb: 1,
            heartbeats: 1,
        };
        let sh = |script: &str| {
            let mut c = Command::new("sh");
            c.args(["-c", script]);
            c
        };
        // Killed at the limit.
        let s = run("slow", sh("sleep 5"), &work.0, &limits(50, 1 << 20)).unwrap();
        assert_eq!(s.outcome, Outcome::Timeout);
        // Exits 0, but only after the limit: still a timeout. (Zero wall
        // clock makes any run late without racing the poll loop.)
        let s = run("late", sh("true"), &work.0, &limits(0, 1 << 20)).unwrap();
        assert_eq!(s.outcome, Outcome::Timeout);
        // Output past the cap is a limit, and at most the cap is kept.
        let s = run(
            "loud",
            sh("head -c 100000 /dev/zero | tr '\\0' x"),
            &work.0,
            &limits(10_000, 100),
        )
        .unwrap();
        assert_eq!(s.outcome, Outcome::Limit);
        assert!(s.output.len() <= 100, "{}", s.output.len());
        let s = run("ok", sh("echo hi"), &work.0, &limits(10_000, 100)).unwrap();
        assert_eq!((s.outcome, s.output.trim()), (Outcome::Ok, "hi"));
    }

    #[test]
    fn resource_outcomes_take_precedence_and_are_terminal() {
        let ok = Some(Exit {
            success: true,
            signaled: false,
        });
        let failed = Some(Exit {
            success: false,
            signaled: false,
        });
        let crashed = Some(Exit {
            success: false,
            signaled: true,
        });
        let none = Observed::default();
        let late = Observed { late: true, ..none };
        let over = Observed { over: true, ..none };
        let exhausted = Observed {
            exhausted: true,
            ..none
        };
        let all = Observed {
            late: true,
            over: true,
            exhausted: true,
        };
        // Wall clock first, whatever else happened.
        for exit in [ok, failed, crashed, None] {
            for seen in [late, all] {
                assert_eq!(classify(exit, seen), (Outcome::Timeout, false));
            }
        }
        // Then the output cap, also over success and over a crash.
        for exit in [ok, failed, crashed, None] {
            let seen = Observed {
                exhausted: true,
                ..over
            };
            assert_eq!(classify(exit, seen), (Outcome::Limit, false));
            assert_eq!(classify(exit, over), (Outcome::Limit, false));
        }
        // Killed at the limit without output overflow: timeout, not retried.
        assert_eq!(classify(None, none), (Outcome::Timeout, false));
        // Lean's exhaustion message on a failed or crashed step: a limit,
        // never retried; it does not override success.
        assert_eq!(classify(failed, exhausted), (Outcome::Limit, false));
        assert_eq!(classify(crashed, exhausted), (Outcome::Limit, false));
        assert_eq!(classify(ok, exhausted), (Outcome::Ok, false));
        // Only an unclassified crash is retryable.
        assert_eq!(classify(crashed, none), (Outcome::Failed, true));
        assert_eq!(classify(failed, none), (Outcome::Failed, false));
        assert_eq!(classify(ok, none), (Outcome::Ok, false));
    }

    fn recheck_step(outcome: Outcome, output: &str) -> Step {
        Step {
            name: "verify",
            outcome,
            millis: 7,
            output: output.into(),
            attempts: 1,
        }
    }

    #[test]
    fn recheck_keeps_resource_outcome_and_both_postcheck_diagnostics() {
        let error = || io::Error::new(io::ErrorKind::NotFound, "private detail");
        let log = "AXIOM ax_0\nSTATUS limit";
        for (outcome, expected) in [
            (Outcome::Timeout, Outcome::Timeout),
            (Outcome::Limit, Outcome::Limit),
            (Outcome::Ok, Outcome::Failed),
            (Outcome::Failed, Outcome::Failed),
        ] {
            for (frozen, tools, notes) in [
                (
                    Err(error()),
                    Ok(false),
                    "\n.olean postcheck could not be completed (NotFound)\ntoolchain changed during the run",
                ),
                (
                    Ok(false),
                    Err(error()),
                    "\n.olean changed during the recheck\ntoolchain postcheck could not be completed (NotFound)",
                ),
            ] {
                let mut step = recheck_step(outcome, log);
                assert_eq!(finish_recheck(&mut step, frozen, tools), None);
                assert_eq!(step.outcome, expected);
                assert_eq!((step.millis, step.attempts), (7, 1));
                assert_eq!(step.output, format!("{log}{notes}"));
            }
        }
    }

    #[test]
    fn recheck_accepts_only_one_terminal_status_and_complete_evidence() {
        let log = "MODULE Prelude /w/Prelude.olean\nMODULE Proofs.Q /w/Proofs/Q.olean\nAXIOM ax_0\nSTATUS ok\n";
        let mut step = recheck_step(Outcome::Ok, log);
        assert_eq!(
            finish_recheck(&mut step, Ok(true), Ok(true)),
            Some(RecheckReport {
                loaded: vec![
                    "Prelude /w/Prelude.olean".into(),
                    "Proofs.Q /w/Proofs/Q.olean".into(),
                ],
                axioms: vec!["ax_0".into()],
            })
        );
        assert_eq!(step.outcome, Outcome::Ok);
        assert_eq!(step.output, log);

        for log in [
            "AXIOM ax_0",
            "STATUS\nSTATUS ok",
            "STATUS unknown",
            "STATUS ok\nSTATUS ok",
            "STATUS limit\nSTATUS ok",
            "STATUS ok\nAXIOM ax_0",
        ] {
            let mut step = recheck_step(Outcome::Ok, log);
            assert_eq!(finish_recheck(&mut step, Ok(true), Ok(true)), None);
            assert_eq!(step.outcome, Outcome::Failed, "{log}");
        }
        let mut limit = recheck_step(Outcome::Ok, "STATUS limit\nERROR kernel rejected check");
        assert_eq!(finish_recheck(&mut limit, Ok(true), Ok(true)), None);
        assert_eq!(limit.outcome, Outcome::Limit);

        let mut partial = recheck_step(Outcome::Timeout, log);
        assert_eq!(finish_recheck(&mut partial, Ok(true), Ok(true)), None);
        assert_eq!(partial.outcome, Outcome::Timeout);
    }
}
