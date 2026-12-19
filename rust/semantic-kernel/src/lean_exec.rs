//! Lean admission, stage 2a and the isolation of stage 2b
//! (#73, docs/lean-admission-contract.md): run the pinned toolchain on an
//! envelope that [`check_envelope`] accepted, and judge the report this
//! module produced itself. The result is still only an [`AuditVerdict`];
//! issuing a `ProvenCert` is a later part of stage 2b.
//!
//! The toolchain is located once with every file of the pinned manifest
//! checked by SHA-256 (binaries, every `lib/lean/*.so`, and for `Init`,
//! `Lean` and `Std` every file: `.olean`, `.olean.server`, `.olean.private`,
//! `.ilean`, `.ir` and `.ir.sig`); before and after each run their size,
//! times, device and inode are checked again, and the `Init`, `Lean` and
//! `Std` trees must hold no file outside the manifest.
//!
//! Every Lean process runs in a [`Sandbox`] (bubblewrap): new user, PID,
//! network, IPC and UTS namespaces, no capabilities, an empty environment
//! except `LEAN_PATH` and `PATH`, and a filesystem that holds only the host
//! `/usr` (read-only), the manifest files of the toolchain (read-only, at
//! `/lean`) and the work directories of that step. So the files any step can
//! load from the toolchain are exactly the manifest files, the artifact's
//! compile can write only its own source directory (the prelude `.olean`
//! there is read-only), and every process of a step, also one that called
//! `setsid`, ends with the step.
//!
//! Steps, each in a fresh sandbox with a wall-clock limit, an output cap,
//! `-M` (memory, MB) and `maxHeartbeats`, and a throwaway work directory:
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
//! Not covered: the host `/usr` (system libraries, bubblewrap itself) is
//! trusted and not pinned, `leanchecker` has no memory limit, and processes
//! outside the sandbox that can write the toolchain or the work directory
//! are outside the threat model.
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

/// Toolchain trees bound into the sandbox as whole directories. Every file
/// in them must be a manifest file ([`unpinned`]); the other manifest files
/// are bound one by one, so nothing else of the toolchain is visible.
const BOUND_TREES: [&str; 3] = ["lib/lean/Init", "lib/lean/Lean", "lib/lean/Std"];

/// The toolchain directory as seen inside the sandbox.
const SANDBOX_ROOT: &str = "/lean";
/// The step's work directories as seen inside the sandbox.
const SANDBOX_SRC: &str = "/w/src";
const SANDBOX_CHECK: &str = "/w/check";
const SANDBOX_TOOL: &str = "/w/tool";

/// Entries under [`BOUND_TREES`] that are not regular manifest files:
/// files the manifest does not list, symbolic links, and anything else
/// that is neither a file nor a directory.
fn unpinned(root: &Path, pinned: &std::collections::BTreeSet<&str>) -> io::Result<Vec<String>> {
    let mut extra = Vec::new();
    let mut todo: Vec<PathBuf> = BOUND_TREES.iter().map(|t| root.join(t)).collect();
    while let Some(dir) = todo.pop() {
        for entry in fs::read_dir(&dir)? {
            let entry = entry?;
            let path = entry.path();
            let kind = entry.file_type()?;
            let rel = path.strip_prefix(root).unwrap_or(&path).to_string_lossy();
            if kind.is_dir() {
                todo.push(path);
            } else if !kind.is_file() || !pinned.contains(rel.as_ref()) {
                extra.push(rel.into_owned());
            }
        }
    }
    extra.sort();
    Ok(extra)
}

/// One bind mount: host path, path inside the sandbox, writable or not.
#[derive(Clone, Debug)]
struct Mount {
    host: PathBuf,
    inside: String,
    writable: bool,
}

impl Mount {
    fn ro(host: impl Into<PathBuf>, inside: impl Into<String>) -> Self {
        Self {
            host: host.into(),
            inside: inside.into(),
            writable: false,
        }
    }
    fn rw(host: impl Into<PathBuf>, inside: impl Into<String>) -> Self {
        Self {
            writable: true,
            ..Self::ro(host, inside)
        }
    }
}

/// bubblewrap, at a fixed host path (part of the trusted host, like `/usr`).
const BWRAP: &str = "/usr/bin/bwrap";
/// Unprivileged user inside the sandbox (`nobody`).
const SANDBOX_ID: &str = "65534";

/// Runs a program with no network, its own PID namespace (every process of
/// a step ends with the step, also after `setsid`), no capabilities, an
/// empty environment except the given variables, and a filesystem of only
/// `/usr` (read-only), the toolchain view and the step's own mounts.
#[derive(Clone, Debug)]
struct Sandbox {
    view: Vec<Mount>,
}

impl Sandbox {
    /// Fails with `Unsupported` when bubblewrap is not installed: there is
    /// no unisolated fallback.
    fn new(view: Vec<Mount>) -> io::Result<Self> {
        if !Path::new(BWRAP).is_file() {
            return Err(io::Error::new(
                io::ErrorKind::Unsupported,
                format!("{BWRAP} not found: Lean steps run only inside the sandbox"),
            ));
        }
        Ok(Self { view })
    }

    fn command(
        &self,
        program: &str,
        args: &[&str],
        env: &[(&str, &str)],
        mounts: &[Mount],
        cwd: &str,
    ) -> Command {
        let mut c = Command::new(BWRAP);
        c.env_clear();
        c.args([
            "--unshare-all",
            "--unshare-user",
            "--uid",
            SANDBOX_ID,
            "--gid",
            SANDBOX_ID,
            "--cap-drop",
            "ALL",
            "--die-with-parent",
            "--new-session",
            "--clearenv",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--ro-bind",
            "/usr",
            "/usr",
        ]);
        // Merged-/usr hosts link these into /usr; otherwise bind them read-only.
        for dir in ["/bin", "/lib", "/lib64", "/sbin"] {
            match fs::read_link(dir) {
                Ok(target) => {
                    c.arg("--symlink").arg(target).arg(dir);
                }
                Err(_) if Path::new(dir).is_dir() => {
                    c.args(["--ro-bind", dir, dir]);
                }
                Err(_) => {}
            }
        }
        for m in self.view.iter().chain(mounts) {
            c.arg(if m.writable { "--bind" } else { "--ro-bind" })
                .arg(&m.host)
                .arg(&m.inside);
        }
        for (k, v) in env {
            c.args(["--setenv", k, v]);
        }
        c.args(["--chdir", cwd, "--", program]).args(args);
        c
    }
}

/// A located toolchain whose every [`MANIFEST`] file matched its pinned
/// SHA-256 when located. Afterwards only each file's [`Stamp`] is rechecked
/// (cheap), around every run.
#[derive(Clone, Debug)]
pub struct LeanTools {
    libdir: PathBuf,
    root: PathBuf,
    version: String,
    fingerprint: String,
    pinned: Vec<Pinned>,
    sandbox: Sandbox,
}

impl LeanTools {
    /// `root` is the toolchain directory (the one holding `bin/lean`). Fails
    /// with `InvalidData` if any manifest file is missing or differs.
    pub fn locate(root: &Path) -> io::Result<Self> {
        let root = &fs::canonicalize(root)?;
        let libdir = root.join("lib/lean");
        let mut pinned = Vec::new();
        let mut view = Vec::new();
        for tree in BOUND_TREES {
            view.push(Mount::ro(root.join(tree), format!("{SANDBOX_ROOT}/{tree}")));
        }
        for (hash, rel) in manifest_entries() {
            let path = root.join(rel);
            let meta = fs::symlink_metadata(&path)?;
            if !meta.is_file() || sha256_hex(&fs::read(&path)?) != hash {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    format!("toolchain file differs from the manifest: {rel}"),
                ));
            }
            if !BOUND_TREES
                .iter()
                .any(|t| rel.starts_with(&format!("{t}/")))
            {
                view.push(Mount::ro(&path, format!("{SANDBOX_ROOT}/{rel}")));
            }
            pinned.push(Pinned {
                rel: rel.to_string(),
                stamp: stamp(&meta),
            });
        }
        let mut tools = Self {
            libdir,
            root: root.to_path_buf(),
            version: String::new(),
            fingerprint: manifest_sha256(),
            pinned,
            sandbox: Sandbox::new(view)?,
        };
        let extra = tools.unpinned()?;
        if !extra.is_empty() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                format!("toolchain files outside the manifest: {extra:?}"),
            ));
        }
        // Read inside the sandbox, which also shows that the sandbox works.
        let lean = format!("{SANDBOX_ROOT}/bin/lean");
        let out = tools
            .sandbox
            .command(&lean, &["--version"], &[], &[], "/")
            .stdin(Stdio::null())
            .output()?;
        if !out.status.success() {
            return Err(io::Error::other(format!(
                "lean --version failed in the sandbox: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            )));
        }
        tools.version = String::from_utf8_lossy(&out.stdout).trim().to_string();
        Ok(tools)
    }
    fn unpinned(&self) -> io::Result<Vec<String>> {
        let rels = self.pinned.iter().map(|p| p.rel.as_str()).collect();
        unpinned(&self.root, &rels)
    }
    /// Every pinned file still has the [`Stamp`] it had when verified.
    /// The bound trees still hold only manifest files.
    fn unchanged(&self) -> io::Result<bool> {
        for p in &self.pinned {
            let meta = fs::symlink_metadata(self.root.join(&p.rel))?;
            if !meta.is_file() || stamp(&meta) != p.stamp {
                return Ok(false);
            }
        }
        Ok(self.unpinned()?.is_empty())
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

/// Mounts of a compile step: the source directory, writable. For the
/// artifact, the compiled prelude `.olean` is bound read-only on top, so the
/// artifact's elaboration-time code cannot replace it.
fn compile_mounts(src: &Path, prelude: &str, artifact: bool) -> Vec<Mount> {
    let mut mounts = vec![Mount::rw(src, SANDBOX_SRC)];
    if artifact {
        let host = source_path(src, prelude).with_extension("olean");
        let inside = source_path(Path::new(SANDBOX_SRC), prelude).with_extension("olean");
        mounts.push(Mount::ro(host, inside.display().to_string()));
    }
    mounts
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
    let tool_dir = work.0.join("tool");
    // Paths below are the sandbox's, except where a host path is named.
    let lib = format!("{SANDBOX_ROOT}/lib/lean");
    let bin = format!("{SANDBOX_ROOT}/bin");
    let compile_path = format!("{SANDBOX_SRC}:{lib}");
    let check_path = format!("{SANDBOX_CHECK}:{lib}");
    // The prelude is generated here, so the profile's heartbeat limit is
    // applied to the artifact and the recheck only.
    let lean = |args: &[&str], heartbeats: bool, path: &str, mounts: &[Mount], dir: &str| {
        let mut all = vec![format!("-M{}", limits.memory_mb)];
        if heartbeats {
            all.push(format!("-DmaxHeartbeats={}", limits.heartbeats));
        }
        all.extend(args.iter().map(|a| a.to_string()));
        let all: Vec<&str> = all.iter().map(String::as_str).collect();
        let env = [("LEAN_PATH", path), ("PATH", bin.as_str())];
        tools
            .sandbox
            .command(&format!("{bin}/lean"), &all, &env, mounts, dir)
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
        let inside = source_path(Path::new(SANDBOX_SRC), module);
        let (p, o) = (
            inside.display().to_string(),
            inside.with_extension("olean").display().to_string(),
        );
        let mounts = compile_mounts(&src, module_names[0], name == "artifact");
        let cmd = lean(
            &["-o", &o, &p],
            name == "artifact",
            &compile_path,
            &mounts,
            SANDBOX_SRC,
        );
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
        let c = tools.sandbox.command(
            &format!("{bin}/leanchecker"),
            &module_names,
            &[("LEAN_PATH", &check_path), ("PATH", &bin)],
            &[Mount::ro(&checked_dir, SANDBOX_CHECK)],
            SANDBOX_CHECK,
        );
        steps.push(run("replay", c, &work.0, &limits)?);
    }
    let mut axioms = Vec::new();
    let mut verified = false;
    if steps.len() == 4 && steps[3].outcome == Outcome::Ok && unchanged(&frozen)? {
        fs::write(tool_dir.join("verify.lean"), VERIFY)?;
        fs::write(tool_dir.join("init-modules.txt"), init_modules().join("\n"))?;
        let mut args = vec![
            "--run".to_string(),
            format!("{SANDBOX_TOOL}/verify.lean"),
            format!("{SANDBOX_TOOL}/init-modules.txt"),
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
        let mounts = [
            Mount::ro(&checked_dir, SANDBOX_CHECK),
            Mount::ro(&tool_dir, SANDBOX_TOOL),
        ];
        let cmd = lean(&refs, false, &check_path, &mounts, SANDBOX_CHECK);
        let mut step = run("verify", cmd, &work.0, &limits)?;
        if let Some(report) = finish_recheck(&mut step, unchanged(&frozen), tools.unchanged()) {
            let only_copies = frozen_only(&checked_dir, &frozen)?;
            let (frozen_at, lib_at) = (Path::new(SANDBOX_CHECK), Path::new(&lib));
            if let Err(e) =
                provenance(&report.loaded, &module_names, frozen_at, lib_at).and(only_copies)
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

    /// bubblewrap is required where Lean is (`LOGISTREAM_LEAN_REQUIRED=1`);
    /// elsewhere the sandbox tests are skipped when it is missing or cannot
    /// create its namespaces on this host.
    fn sandbox(view: Vec<Mount>) -> Option<Sandbox> {
        let probe = |s: &Sandbox| {
            let out = s.command("/bin/true", &[], &[], &[], "/").output()?;
            if out.status.success() {
                Ok(())
            } else {
                Err(io::Error::other(format!(
                    "the sandbox does not start here: {}",
                    String::from_utf8_lossy(&out.stderr).trim()
                )))
            }
        };
        match Sandbox::new(view).and_then(|s| probe(&s).map(|()| s)) {
            Ok(s) => Some(s),
            Err(e) => {
                assert!(
                    std::env::var("LOGISTREAM_LEAN_REQUIRED").as_deref() != Ok("1"),
                    "{e}"
                );
                eprintln!("skipped: {e}");
                None
            }
        }
    }

    fn long_limits() -> Limits {
        Limits {
            wall: Duration::from_secs(60),
            output: 1 << 20,
            memory_mb: 1024,
            heartbeats: 200_000,
        }
    }

    #[test]
    fn unpinned_finds_files_links_and_other_entries_outside_the_manifest() {
        let work = work_dir().unwrap();
        let root = &work.0;
        for t in BOUND_TREES {
            fs::create_dir_all(root.join(t).join("Sub")).unwrap();
        }
        fs::write(root.join("lib/lean/Init/Prelude.olean"), b"").unwrap();
        fs::write(root.join("lib/lean/Lean/Sub/A.ilean"), b"").unwrap();
        let pinned: std::collections::BTreeSet<&str> =
            ["lib/lean/Init/Prelude.olean", "lib/lean/Lean/Sub/A.ilean"].into();
        assert!(unpinned(root, &pinned).unwrap().is_empty());
        fs::write(root.join("lib/lean/Std/Sub/libEvil.so"), b"").unwrap();
        #[cfg(unix)]
        std::os::unix::fs::symlink("Prelude.olean", root.join("lib/lean/Init/Link.olean")).unwrap();
        let mut expected = vec!["lib/lean/Std/Sub/libEvil.so".to_string()];
        #[cfg(unix)]
        expected.insert(0, "lib/lean/Init/Link.olean".to_string());
        assert_eq!(unpinned(root, &pinned).unwrap(), expected);
    }

    /// The sandbox itself, with a shell: read-only mounts, no host files, no
    /// network, an unprivileged user, and no process outliving the step.
    #[cfg(unix)]
    #[test]
    fn sandbox_contains_writes_network_and_escaped_processes() {
        let work = work_dir().unwrap();
        let (out, ro) = (work.0.join("src"), work.0.join("check"));
        fs::write(ro.join("f"), b"orig").unwrap();
        let Some(sb) = sandbox(vec![Mount::ro(&ro, "/view")]) else {
            return;
        };
        let host = work.0.display().to_string();
        let script = format!(
            r#"set -u
            {{ echo x > /view/f; }} 2>/dev/null && echo FAIL write view
            {{ echo x > /w/ro/f; }} 2>/dev/null && echo FAIL write ro
            {{ echo x > /usr/x; }} 2>/dev/null && echo FAIL write usr
            echo ok > /w/out/ok || echo FAIL write out
            test -e '{host}' && echo FAIL host work dir visible
            test -e /home && echo FAIL home visible
            test -e /root/.elan && echo FAIL elan visible
            test "$(id -u)" = 65534 || echo FAIL uid
            test -z "${{HOME:-}}" || echo FAIL env
            ifaces=$(tail -n +3 /proc/net/dev | cut -d: -f1 | tr -d ' ')
            test "$ifaces" = lo || echo "FAIL network $ifaces"
            setsid sh -c 'sleep 2; echo leaked > /w/out/leak' &
            echo done"#
        );
        let cmd = sb.command(
            "/bin/sh",
            &["-c", &script],
            &[],
            &[Mount::rw(&out, "/w/out"), Mount::ro(&ro, "/w/ro")],
            "/",
        );
        let s = run("sandbox", cmd, &work.0, &long_limits()).unwrap();
        assert_eq!(s.outcome, Outcome::Ok, "{}", s.output);
        assert!(!s.output.contains("FAIL"), "{}", s.output);
        assert_eq!(s.output.trim(), "done");
        assert_eq!(fs::read(out.join("ok")).unwrap(), b"ok\n");
        assert_eq!(fs::read(ro.join("f")).unwrap(), b"orig");
        // The `setsid` process left the process group, but not the PID
        // namespace: it ended with the step and never wrote.
        std::thread::sleep(Duration::from_secs(3));
        assert!(!out.join("leak").exists());
    }

    /// Elaboration-time code of an artifact, compiled with the same mounts
    /// as the artifact step of [`execute`] (the envelope check would refuse
    /// `#eval`, so the compile is run directly): it cannot write the
    /// toolchain or the prelude `.olean`, cannot see the host, and a process
    /// it starts with `setsid` ends with the step.
    #[cfg(unix)]
    #[test]
    fn artifact_code_is_contained_by_the_compile_sandbox() {
        let Some(root) = std::env::var_os("LOGISTREAM_LEAN_TOOLCHAIN") else {
            assert!(
                std::env::var("LOGISTREAM_LEAN_REQUIRED").as_deref() != Ok("1"),
                "LOGISTREAM_LEAN_TOOLCHAIN is required"
            );
            eprintln!("skipped: LOGISTREAM_LEAN_TOOLCHAIN is not set");
            return;
        };
        let tools = LeanTools::locate(Path::new(&root)).unwrap();
        let work = work_dir().unwrap();
        let src = work.0.join("src");
        let prelude = "LogiStream.T1.Upre";
        let pre = source_path(&src, prelude).with_extension("olean");
        fs::create_dir_all(pre.parent().unwrap()).unwrap();
        fs::write(&pre, b"PRE").unwrap();
        let pre_in = source_path(Path::new(SANDBOX_SRC), prelude).with_extension("olean");
        let host = work.0.display().to_string();
        let lean_src = format!(
            r#"def attempt (what : String) (act : IO Unit) : IO Unit := do
  try act; IO.println s!"FAIL {{what}}" catch _ => IO.println s!"refused {{what}}"
#eval show IO Unit from do
  attempt "toolchain" (IO.FS.writeFile "{SANDBOX_ROOT}/lib/lean/Init/Evil.olean" "")
  attempt "prelude" (IO.FS.writeFile "{pre}" "")
  attempt "host" (IO.FS.writeFile "{host}/check/x" "")
  if ← System.FilePath.pathExists "{host}" then IO.println "FAIL host visible"
  if ← System.FilePath.pathExists "{SANDBOX_ROOT}/lib/lean/Lake.olean" then IO.println "FAIL unpinned file visible"
  let _ ← IO.Process.spawn {{ cmd := "/usr/bin/setsid", args := #["sh", "-c", "sleep 2; echo leaked > {SANDBOX_SRC}/leak"] }}
  IO.println "done"
"#,
            pre = pre_in.display(),
        );
        fs::write(src.join("Evil.lean"), lean_src).unwrap();
        let bin = format!("{SANDBOX_ROOT}/bin");
        let path = format!("{SANDBOX_SRC}:{SANDBOX_ROOT}/lib/lean");
        let cmd = tools.sandbox.command(
            &format!("{bin}/lean"),
            &["-o", "/w/src/Evil.olean", "/w/src/Evil.lean"],
            &[("LEAN_PATH", &path), ("PATH", &bin)],
            &compile_mounts(&src, prelude, true),
            SANDBOX_SRC,
        );
        let s = run("artifact", cmd, &work.0, &long_limits()).unwrap();
        assert_eq!(s.outcome, Outcome::Ok, "{}", s.output);
        for what in ["toolchain", "prelude", "host"] {
            assert!(
                s.output.contains(&format!("refused {what}")),
                "{}",
                s.output
            );
        }
        assert!(!s.output.contains("FAIL"), "{}", s.output);
        assert!(s.output.contains("done"), "{}", s.output);
        assert!(
            src.join("Evil.olean").exists(),
            "the source directory stays writable"
        );
        assert_eq!(fs::read(&pre).unwrap(), b"PRE");
        assert!(tools.unchanged().unwrap());
        std::thread::sleep(Duration::from_secs(3));
        assert!(!src.join("leak").exists());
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
