//! Lean admission, stage 2a and the isolation of stage 2b
//! (#73, docs/lean-admission-contract.md): run the pinned toolchain on an
//! envelope that [`check_envelope`] accepted, and judge the report this
//! module produced itself. [`execute`] returns only an [`AuditVerdict`];
//! [`admit_lean`] runs every step itself and is the only function that turns
//! a consistent run into a [`ProvenCert`].
//!
//! The toolchain is located once with every file of the pinned manifest
//! checked by SHA-256 (binaries, every `lib/lean/*.so`, and for `Init`,
//! `Lean` and `Std` every file: `.olean`, `.olean.server`, `.olean.private`,
//! `.ilean`, `.ir` and `.ir.sig`); before and after each run their size,
//! times, device and inode are checked again, and the `Init`, `Lean` and
//! `Std` trees must hold no file outside the manifest.
//!
//! Every Lean process runs in a [`Sandbox`] (bubblewrap): new user, PID,
//! network, IPC and UTS namespaces, no nested user namespaces, no
//! capabilities, an empty environment except `LEAN_PATH` and `PATH`, and a
//! read-only filesystem (`/` and `/dev` remounted read-only) that holds only the host `/usr`, the manifest files
//! of the toolchain (at `/lean`) and the work directories of that step. So
//! the files any step can load from the toolchain are exactly the manifest
//! files; a compile can write only its own flat output directory (and a
//! small `/tmp`), and the host reads back from it only a bounded regular
//! file; the replay and the recheck can write only `/tmp`; and every process
//! of a step, also one that called `setsid`, ends with the step.
//!
//! Steps, each in a fresh sandbox with a wall-clock limit, an output cap,
//! `-M` (memory, MB) and `maxHeartbeats`, and a throwaway work directory:
//!
//! 1. compile the generated prelude and the artifact to `.olean`;
//! 2. replay every constant of the prelude and of the artifact through the
//!    kernel with `leanchecker`, on top of the pinned toolchain's `Init`
//!    (the trusted base; `--fresh`, which also replays `Init`, takes about a
//!    minute and is left out);
//! 3. run `lean/verify.lean`, which imports the prelude, copies the artifact as
//!    data (nothing of it runs), replays the copy through the kernel, checks
//!    that the named theorem's type is structurally the expected statement
//!    rebuilt from prelude names, adds `check := theorem` through the kernel,
//!    and recomputes the axioms by walking types and bodies;
//! 4. write the report and pass it to [`judge`].
//!
//! Not covered: the host `/usr` (system libraries, bubblewrap itself) and
//! the kernel are trusted (no seccomp filter); there is no limit on the
//! number of processes, on memory beyond `-M` of the main Lean process, or
//! on what a compile writes to its output directory; the sandbox can read
//! host paths from `/proc/self/mountinfo`; and processes outside the
//! sandbox that can write the toolchain or the work directory are outside
//! the threat model.
//!
//! [`check_envelope`]: crate::lean::check_envelope
use crate::epistemic::{LeanReceipt, ProvenCert, Theory, TrustedKernel};
use crate::lean::{
    check_envelope, constant, judge, predicate, sha256_hex, AuditVerdict, Checked, LeanEnvelope,
    LeanProfile, LeanReject,
};
use crate::{Atom, Rule, Snapshot};
use std::fmt::Write as _;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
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
/// and any symbolic link in that tree. [`unpinned`] covers this and more;
/// this narrower check is kept as its own freeze diagnostic.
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
/// The compiled prelude, written by the host only, seen read-only by the
/// artifact's compile.
const SANDBOX_PRE: &str = "/w/pre";
/// The only writable directory of a compile step. A mount point cannot be
/// renamed, and the `.olean` is read from a fixed name in it.
const SANDBOX_OUT: &str = "/w/out";
/// Size of the sandbox's `/tmp` (a tmpfs, in memory).
const SANDBOX_TMP_BYTES: &str = "16777216";
/// Largest `.olean` the host reads back from a compile step.
const MAX_OLEAN_BYTES: u64 = 64 << 20;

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
/// a step ends with the step, also after `setsid`), no capabilities, no
/// nested user namespaces, an empty environment except the given
/// variables, and a read-only filesystem of only `/usr`, the toolchain view
/// and the step's own mounts; writable are only the step's writable mounts
/// and a 16 MiB `/tmp`.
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
            "--disable-userns",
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
            "--size",
            SANDBOX_TMP_BYTES,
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
        // Last mount operation: the sandbox root and everything not bound
        // writable becomes read-only.
        c.args(["--remount-ro", "/", "--remount-ro", "/dev"])
            .args(["--chdir", cwd, "--", program])
            .args(args);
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
        if ["/usr", "/bin", "/lib", "/lib64", "/sbin"]
            .iter()
            .any(|d| root.starts_with(d))
        {
            // The sandbox binds these whole, which would show the whole toolchain.
            return Err(io::Error::new(
                io::ErrorKind::Unsupported,
                "a toolchain under /usr, /bin, /lib, /lib64 or /sbin cannot be limited to its manifest files",
            ));
        }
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
    /// Output and exit status of every earlier attempt that crashed and was
    /// run again, in order. The other fields describe the last attempt only.
    pub crashes: Vec<String>,
}

/// Everything one execution produced. `report` is the JSON given to
/// [`judge`]; `verdict` is its result.
#[derive(Clone, Debug)]
pub struct Execution {
    pub steps: Vec<Step>,
    pub report: String,
    pub verdict: AuditVerdict,
    /// `<module> <path>` of the loaded modules outside `Init`, from a recheck
    /// whose provenance check passed; empty otherwise.
    pub modules: Vec<String>,
}

struct Limits {
    wall: Duration,
    output: u64,
    memory_mb: u64,
    heartbeats: u64,
}

/// Work directory removed on drop, after [`reclaim`] (and, if removal still
/// fails, `chmod -R` and one more attempt). Best effort: a failure is not
/// reported, and the directory may then remain (it is `0o700`).
struct Work(PathBuf);

impl Drop for Work {
    fn drop(&mut self) {
        reclaim(&self.0);
        if fs::remove_dir_all(&self.0).is_err() {
            // A tree deeper than PATH_MAX defeats `reclaim`'s absolute paths;
            // `chmod -R` walks relatively and does not follow links.
            let _ = Command::new("chmod")
                .args(["-R", "u+rwx", "--"])
                .arg(&self.0)
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
            let _ = fs::remove_dir_all(&self.0);
        }
    }
}

/// Inside the sandbox the step's user maps to this process's user, so code
/// there can change the modes of what it may write (`chmod 000`, a setuid
/// bit). Reset them, without following links: directories to `0o700`,
/// everything else that is not a link to `0o600`. Errors are ignored; a
/// later read or removal reports them.
fn reclaim(dir: &Path) {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mut todo = vec![dir.to_path_buf()];
        while let Some(d) = todo.pop() {
            let _ = fs::set_permissions(&d, fs::Permissions::from_mode(0o700));
            let Ok(entries) = fs::read_dir(&d) else {
                continue;
            };
            for entry in entries.flatten() {
                let Ok(kind) = entry.file_type() else {
                    continue;
                };
                if kind.is_dir() {
                    todo.push(entry.path());
                } else if !kind.is_symlink() {
                    let mode = fs::Permissions::from_mode(0o600);
                    let _ = fs::set_permissions(entry.path(), mode);
                }
            }
        }
    }
    #[cfg(not(unix))]
    let _ = dir;
}

/// Creates a directory only this user can enter (`0o700`), so nothing left
/// in it during a run is reachable by other users.
fn private_dir(path: &Path) -> io::Result<()> {
    let mut b = fs::DirBuilder::new();
    #[cfg(unix)]
    std::os::unix::fs::DirBuilderExt::mode(&mut b, 0o700);
    b.create(path)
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
    private_dir(&dir)?;
    let work = Work(dir);
    // Each compile sees only its own source: a module whose `.lean` is on
    // the search path resolves there, so the prelude source must not be.
    fs::create_dir(work.0.join("src-prelude"))?;
    fs::create_dir(work.0.join("src-artifact"))?;
    fs::create_dir(work.0.join("tool"))?;
    fs::create_dir(work.0.join("check"))?;
    fs::create_dir(work.0.join("pre"))?;
    fs::create_dir(work.0.join("out-prelude"))?;
    fs::create_dir(work.0.join("out-artifact"))?;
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

/// A replay or recheck whose process was killed by a signal without any
/// resource limit being reached (a crash, not a verdict; seen rarely from
/// `leanchecker`) is run again, at most [`ATTEMPTS`] times in all (see
/// [`run_retrying`]). A step that still crashes stays `Failed`, so the result
/// is `Invalid`. `Timeout` and `Limit` are final (see [`classify`]).
const ATTEMPTS: u32 = 3;

/// bubblewrap exits with 128 plus the signal number of the process inside.
/// Only SIGSEGV, the crash seen from `leanchecker`, is retried; a stack
/// overflow (SIGABRT) or an out-of-memory kill would only repeat.
const SANDBOXED_SEGV: i32 = 128 + 11;

/// How a process ended, when it ended by itself.
#[derive(Clone, Copy, Debug)]
struct Exit {
    success: bool,
    /// Terminated by a signal: directly (no exit code), or by SIGSEGV inside
    /// the sandbox (see [`SANDBOXED_SEGV`]).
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

/// Runs a step once. The compile steps use this: their output directory is
/// writable, so a second attempt could read what a crashed one left there.
fn run(name: &'static str, mut cmd: Command, work: &Path, limits: &Limits) -> io::Result<Step> {
    Ok(run_once(name, &mut cmd, work, limits)?.0)
}

/// Runs a step again after a crash. Only for commands whose sandbox has no
/// writable host mount: each attempt starts a new sandbox with an empty
/// `/tmp`, so nothing passes from one attempt to the next.
fn run_retrying(
    name: &'static str,
    mut cmd: Command,
    work: &Path,
    limits: &Limits,
) -> io::Result<Step> {
    let mut crashes = Vec::new();
    loop {
        let (mut step, crashed) = run_once(name, &mut cmd, work, limits)?;
        step.attempts = crashes.len() as u32 + 1;
        if !crashed || step.attempts == ATTEMPTS {
            step.crashes = crashes;
            return Ok(step);
        }
        crashes.push(step.output);
    }
}

/// Stops every process left in the step's process group. A process that
/// left the group (for example with `setsid`) is not reached here; the
/// sandbox's PID namespace ends it with the step.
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
        signaled: s.code().is_none_or(|c| c == SANDBOXED_SEGV),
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
        crashes: Vec::new(),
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
    /// `<prelude|artifact|init> <name>`: the declaring module and the axiom.
    axioms: Vec<String>,
}

/// The reported axiom names, if each approved name was declared where it has
/// to be: a prelude axiom in the prelude, and no other axiom under its name.
/// A name alone does not identify an axiom.
fn axiom_names(axioms: &[String], g: &crate::lean::Generated) -> Result<Vec<String>, String> {
    let mut names = Vec::new();
    for line in axioms {
        let (origin, name) = line.split_once(' ').ok_or("malformed AXIOM line")?;
        let standard = crate::lean::STANDARD_AXIOMS.contains(&name);
        let placed = match origin {
            "prelude" => g.axioms().contains_key(name),
            "init" => !g.axioms().contains_key(name),
            "artifact" => !g.axioms().contains_key(name) && !standard,
            _ => false,
        };
        if !placed || !report_name(name) {
            return Err(format!("axiom {name} is not the approved declaration"));
        }
        names.push(name.to_string());
    }
    Ok(names)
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
            // Diagnostics such as ERROR follow STATUS. Before it, every line
            // must be evidence: an unknown one may be part of a printed name.
            _ if status.is_some() => continue,
            _ => {
                step.outcome = Outcome::Failed;
                return None;
            }
        };
        let value = line
            .strip_prefix(record)
            .and_then(|tail| tail.strip_prefix(' '));
        match (record, value) {
            ("STATUS", Some(status_word)) if status.is_none() => status = Some(status_word),
            ("AXIOM", Some(a)) if status.is_none() && !a.is_empty() => report.axioms.push(a.into()),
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

/// Mounts of a compile step: the sources read-only, and only the step's
/// own flat output directory writable. The artifact's compile also sees the
/// compiled prelude, which the host copied out of the prelude step's output,
/// read-only. Nothing the artifact's code does in the sandbox can move or
/// replace a file the host reads afterwards except its own output.
fn compile_mounts(work: &Path, artifact: bool) -> Vec<Mount> {
    let name = if artifact { "artifact" } else { "prelude" };
    let mut mounts = vec![
        Mount::ro(work.join(format!("src-{name}")), SANDBOX_SRC),
        Mount::rw(work.join(format!("out-{name}")), SANDBOX_OUT),
    ];
    if artifact {
        mounts.push(Mount::ro(work.join("pre"), SANDBOX_PRE));
    }
    mounts
}

/// The `.olean` a compile step wrote, read only if it is a regular file
/// (not a link, FIFO or device) of at most [`MAX_OLEAN_BYTES`]. Every
/// process of the step has ended, so nothing changes it meanwhile.
fn read_output(path: &Path) -> io::Result<Result<Vec<u8>, String>> {
    if let Some(dir) = path.parent() {
        reclaim(dir);
    }
    // Any failure here comes from what the step left behind: a verdict, not
    // an error of the executor.
    let read = || -> io::Result<Result<Vec<u8>, String>> {
        let meta = match fs::symlink_metadata(path) {
            Err(e) if e.kind() == io::ErrorKind::NotFound => {
                return Ok(Err("no .olean written".into()))
            }
            m => m?,
        };
        if !meta.is_file() {
            return Ok(Err("the .olean is not a regular file".into()));
        }
        if meta.len() > MAX_OLEAN_BYTES {
            return Ok(Err(format!("the .olean is over {MAX_OLEAN_BYTES} bytes")));
        }
        let mut bytes = Vec::new();
        io::Read::read_to_end(
            &mut io::Read::take(fs::File::open(path)?, MAX_OLEAN_BYTES + 1),
            &mut bytes,
        )?;
        if bytes.len() as u64 > MAX_OLEAN_BYTES {
            return Ok(Err(format!("the .olean is over {MAX_OLEAN_BYTES} bytes")));
        }
        Ok(Ok(bytes))
    };
    Ok(read().unwrap_or_else(|e| Err(format!("the .olean cannot be read ({:?})", e.kind()))))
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
    let checked_dir = work.0.join("check");
    let tool_dir = work.0.join("tool");
    // Paths below are the sandbox's, except where a host path is named.
    let lib = format!("{SANDBOX_ROOT}/lib/lean");
    let bin = format!("{SANDBOX_ROOT}/bin");
    let compile_path = format!("{SANDBOX_SRC}:{SANDBOX_PRE}:{lib}");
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
    // The prelude `.olean` bytes, read before any artifact code runs, and
    // the artifact's.
    let mut compiled: Vec<Vec<u8>> = Vec::new();
    for (name, module, bytes) in [
        ("prelude", module_names[0], g.prelude().as_bytes()),
        ("artifact", module_names[1], artifact),
    ] {
        let src = work.0.join(format!("src-{name}"));
        let path = source_path(&src, module);
        fs::create_dir_all(path.parent().unwrap_or(&src))?;
        fs::write(&path, bytes)?;
        let p = source_path(Path::new(SANDBOX_SRC), module)
            .display()
            .to_string();
        let o = format!("{SANDBOX_OUT}/{name}.olean");
        let artifact_step = name == "artifact";
        let mounts = compile_mounts(&work.0, artifact_step);
        let cmd = lean(
            &["-o", &o, &p],
            artifact_step,
            &compile_path,
            &mounts,
            SANDBOX_SRC,
        );
        let mut step = run(name, cmd, &work.0, &limits)?;
        if step.outcome == Outcome::Ok {
            match read_output(&work.0.join(format!("out-{name}/{name}.olean")))? {
                Ok(bytes) => compiled.push(bytes),
                Err(e) => fail_integrity(&mut step, &e),
            }
        }
        let ok = step.outcome == Outcome::Ok;
        steps.push(step);
        if !ok {
            break;
        }
        if !artifact_step {
            // Only the host writes here; the artifact's compile sees it read-only.
            let to = source_path(&work.0.join("pre"), module).with_extension("olean");
            fs::create_dir_all(to.parent().unwrap_or(&work.0))?;
            fs::write(&to, &compiled[0])?;
        }
    }
    // Replay and recheck read copies in a directory the artifact's compile
    // never saw: the prelude bytes read before the artifact ran, and the
    // artifact's output, fixed here and rechecked below.
    let mut frozen = Vec::new();
    if steps.len() == 2 && steps.iter().all(|s| s.outcome == Outcome::Ok) {
        let mut out = String::new();
        for (module, bytes) in module_names.iter().zip(&compiled) {
            let to = source_path(&checked_dir, module).with_extension("olean");
            fs::create_dir_all(to.parent().unwrap_or(&checked_dir))?;
            fs::write(&to, bytes)?;
            frozen.push((to, sha256_hex(bytes)));
        }
        let pre = source_path(&work.0.join("pre"), module_names[0]).with_extension("olean");
        let extra = extra_init_oleans(&tools.libdir, &init_modules())?;
        let outcome = if sha256_hex(&fs::read(pre)?) != frozen[0].1 {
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
            crashes: Vec::new(),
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
        steps.push(run_retrying("replay", c, &work.0, &limits)?);
    }
    let mut axioms = Vec::new();
    let mut verified = false;
    let mut modules = Vec::new();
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
        let mut step = run_retrying("verify", cmd, &work.0, &limits)?;
        if let Some(report) = finish_recheck(&mut step, unchanged(&frozen), tools.unchanged()) {
            let only_copies = frozen_only(&checked_dir, &frozen)?;
            let (frozen_at, lib_at) = (Path::new(SANDBOX_CHECK), Path::new(&lib));
            if let Err(e) =
                provenance(&report.loaded, &module_names, frozen_at, lib_at).and(only_copies)
            {
                fail_integrity(&mut step, &format!("provenance: {e}"));
            } else {
                match axiom_names(&report.axioms, g) {
                    Ok(names) => {
                        verified = true;
                        axioms = names;
                        modules = report.loaded;
                    }
                    Err(e) => fail_integrity(&mut step, &e),
                }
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
        modules,
    }))
}

/// Stage 2b-3 (#73): the only path from Lean to a [`ProvenCert`]. It runs
/// audit steps 1 to 5 itself and issues only if all of them pass. It takes no
/// [`Execution`], report or verdict, because their fields are public and a
/// caller could have written them.
///
/// The certificate is bound to `theory` and `snapshot`. Every hypothesis stays
/// in it, used or not: as an axiom if the theory has it, otherwise as an
/// empirical premise, and then the certificate is not certain. "Proven" is relative to the theory, to the
/// axioms the profile allows and to the trusted base listed in the contract.
///
/// The outer error is an I/O failure of the executor; it issues nothing.
#[allow(clippy::too_many_arguments)] // The contract's signature plus the toolchain.
pub fn admit_lean(
    _: &TrustedKernel,
    theory: &Theory,
    profile: &LeanProfile,
    snapshot: &Arc<Snapshot>,
    query: &Atom,
    hypotheses: &[Atom],
    envelope: &LeanEnvelope,
    artifact: &[u8],
    tools: &LeanTools,
) -> io::Result<Result<ProvenCert, LeanReject>> {
    let checked = match check_envelope(theory, profile, query, hypotheses, envelope, artifact) {
        Ok(checked) => checked,
        Err(e) => return Ok(Err(e)),
    };
    let run = match execute(&checked, artifact, tools)? {
        Ok(run) => run,
        Err(e) => return Ok(Err(e)),
    };
    let (mut axioms, rules, standard, empirical) = match run.verdict {
        AuditVerdict::Rejected(e) => return Ok(Err(e)),
        AuditVerdict::Consistent {
            axioms,
            rules,
            standard,
            empirical,
        } => (axioms, rules, standard, empirical),
    };
    // The certificate claims the query without its hypotheses, so those that
    // are axioms of the theory are discharged by them, used or not. The proof
    // term need not name them.
    let assumed = hypotheses.iter().filter(|h| !empirical.contains(h));
    axioms.extend(assumed.cloned());
    let receipt = LeanReceipt {
        envelope_sha256: checked.envelope_sha256().into(),
        toolchain: profile.toolchain.clone(),
        toolchain_sha256: profile.toolchain_sha256.clone(),
        artifact_module: checked.artifact_module.clone(),
        artifact_sha256: checked.artifact_sha256.clone(),
        theorem: checked.theorem.clone(),
        check: checked.check.clone(),
        statement: checked.generated().statement().into(),
        standard_axioms: standard,
        modules: run.modules,
        report: run.report,
        steps: run.steps,
    };
    let rules = rules
        .into_iter()
        .map(|(head, body)| Rule { head, body })
        .collect();
    Ok(Ok(ProvenCert::from_lean(
        theory, snapshot, query, axioms, rules, empirical, receipt,
    )))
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
        let (out, ro) = (work.0.join("out-prelude"), work.0.join("check"));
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
            {{ echo x > /planted; }} 2>/dev/null && echo FAIL write root
            {{ echo x > /dev/planted; }} 2>/dev/null && echo FAIL write dev
            {{ echo x > /dev/shm/planted; }} 2>/dev/null && echo FAIL write dev/shm
            echo x > /dev/null || echo FAIL dev/null
            unshare -U true 2>/dev/null && echo FAIL nested user namespace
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

    /// A step killed at the wall clock: the outer bubblewrap is killed, and
    /// a process that left the process group still ends with the sandbox.
    #[cfg(unix)]
    #[test]
    fn sandbox_contains_escaped_processes_after_a_timeout() {
        let work = work_dir().unwrap();
        let out = work.0.join("out-prelude");
        let Some(sb) = sandbox(Vec::new()) else {
            return;
        };
        let script = "setsid sh -c 'sleep 2; echo leaked > /w/out/leak' & sleep 100";
        let cmd = sb.command(
            "/bin/sh",
            &["-c", script],
            &[],
            &[Mount::rw(&out, SANDBOX_OUT)],
            "/",
        );
        let limits = Limits {
            wall: Duration::from_millis(500),
            ..long_limits()
        };
        let s = run("slow", cmd, &work.0, &limits).unwrap();
        assert_eq!(s.outcome, Outcome::Timeout, "{}", s.output);
        std::thread::sleep(Duration::from_secs(3));
        assert!(!out.join("leak").exists());
    }

    /// bubblewrap reports a signal inside the sandbox as exit code 128 plus
    /// the signal, so a sandboxed replay that crashes must still be retried,
    /// with every crash kept and nothing passed on to the next attempt.
    #[cfg(unix)]
    #[test]
    fn a_crash_in_the_sandbox_is_retried_from_a_clean_state() {
        let work = work_dir().unwrap();
        let out = work.0.join("out-artifact");
        let Some(sb) = sandbox(Vec::new()) else {
            return;
        };
        let sh = |script: &str, mounts: &[Mount]| {
            sb.command("/bin/sh", &["-c", script], &[], mounts, "/")
        };
        let retrying = |cmd| run_retrying("crash", cmd, &work.0, &long_limits()).unwrap();
        let s = retrying(sh(
            "test -e /tmp/left && echo LEFT; : > /tmp/left; echo try; kill -SEGV $$",
            &[],
        ));
        assert_eq!((s.outcome, s.attempts), (Outcome::Failed, ATTEMPTS));
        assert_eq!(s.crashes.len(), 2);
        for log in s.crashes.iter().chain([&s.output]) {
            assert!(log.starts_with("try\n") && log.contains("139"), "{log}");
        }
        for once in ["exit 1", "kill -ABRT $$", "kill -KILL $$"] {
            let s = retrying(sh(once, &[]));
            assert_eq!((s.outcome, s.attempts), (Outcome::Failed, 1), "{once}");
        }
        // Crashes once, then succeeds: the first failure stays in the record.
        // (Only this test gives a retried command a writable mount, to count.)
        let rw = [Mount::rw(&out, SANDBOX_OUT)];
        let s = retrying(sh(
            "test -e /w/out/again || { : > /w/out/again; echo first; kill -SEGV $$; }",
            &rw,
        ));
        assert_eq!((s.outcome, s.attempts), (Outcome::Ok, 2));
        assert!(s.crashes.len() == 1 && s.crashes[0].starts_with("first\n"));
        // A compile step that crashes after writing output is not run again,
        // and `execute` reads the output of a step only when it is `Ok`.
        let cmd = sh("echo partial > /w/out/artifact.olean; kill -SEGV $$", &rw);
        let s = run("artifact", cmd, &work.0, &long_limits()).unwrap();
        assert_eq!((s.outcome, s.attempts), (Outcome::Failed, 1));
        assert!(s.crashes.is_empty());
    }

    /// A theory with one approved fact, and that fact as the query.
    fn parent_theory() -> (
        &'static crate::epistemic::TrustedKernel,
        crate::epistemic::Theory,
        crate::Atom,
    ) {
        use crate::epistemic::TrustedKernel;
        // `bootstrap` succeeds once per process.
        static KERNEL: std::sync::OnceLock<TrustedKernel> = std::sync::OnceLock::new();
        let kernel = KERNEL.get_or_init(|| TrustedKernel::bootstrap().unwrap());
        let q = crate::Atom::new(crate::Predicate::Parent, "a", "b").unwrap();
        let theory = kernel.theory([q.clone()].into(), Vec::new()).unwrap();
        (kernel, theory, q)
    }

    #[test]
    fn approved_axiom_names_count_only_from_their_own_module() {
        let (_, theory, q) = parent_theory();
        let g = crate::lean::generate(&theory, &q, &[]);
        let approved = g.axioms().keys().next().unwrap().as_str();
        for (origin, name, accepted) in [
            ("prelude", approved, true),
            ("artifact", approved, false),
            ("init", approved, false),
            ("init", "propext", true),
            ("artifact", "propext", false),
            ("prelude", "propext", false),
            // Reported under its own name, for the verdict to refuse.
            ("artifact", "Proofs.cheat", true),
            ("prelude", "Proofs.cheat", false),
            ("other", approved, false),
            ("artifact", "x y", false),
        ] {
            let got = axiom_names(&[format!("{origin} {name}")], &g);
            assert_eq!(got.is_ok(), accepted, "{origin} {name}");
            if accepted {
                assert_eq!(got.unwrap(), [name]);
            }
        }
        assert!(axiom_names(&[approved.into()], &g).is_err());
    }

    /// The real [`execute`] with shell scripts in place of `lean` and
    /// `leanchecker`. Returns the run and what the scripts wrote to `/cnt/n`,
    /// a writable mount that only this test adds, to count attempts.
    #[cfg(unix)]
    fn execute_scripts(lean: &str, leanchecker: &str) -> Option<(Execution, String)> {
        use crate::lean::generate;
        use std::os::unix::fs::PermissionsExt;
        let work = work_dir().unwrap();
        let (root, count) = (work.0.join("root"), work.0.join("count"));
        for dir in BOUND_TREES.map(|t| root.join(t)) {
            fs::create_dir_all(dir).unwrap();
        }
        fs::create_dir_all(root.join("bin")).unwrap();
        fs::create_dir_all(&count).unwrap();
        for (name, body) in [("lean", lean), ("leanchecker", leanchecker)] {
            let p = root.join("bin").join(name);
            fs::write(&p, format!("#!/bin/sh\nPATH=/usr/bin:/bin\n{body}\n")).unwrap();
            fs::set_permissions(&p, fs::Permissions::from_mode(0o755)).unwrap();
        }
        let tools = LeanTools {
            libdir: root.join("lib/lean"),
            version: "Lean (version 4.36.0, test)".into(),
            fingerprint: manifest_sha256(),
            pinned: Vec::new(),
            sandbox: sandbox(vec![
                Mount::ro(root.join("bin"), format!("{SANDBOX_ROOT}/bin")),
                Mount::rw(&count, "/cnt"),
            ])?,
            root,
        };
        let (kernel, theory, q) = parent_theory();
        let toolchain = "leanprover/lean4:v4.36.0";
        let limits = crate::lean::Limits {
            wall_ms: 60_000,
            memory_bytes: 1 << 30,
            heartbeats: 200_000,
            output_bytes: 1 << 20,
        };
        let sha = tools.fingerprint();
        let none = std::collections::BTreeMap::new;
        let profile =
            LeanProfile::new(kernel, &theory, toolchain, sha, none(), &[], limits).unwrap();
        let g = generate(&theory, &q, &[]);
        let art = format!("import {}\n", g.module());
        let env = LeanEnvelope {
            theory: theory.id().value(),
            toolchain: toolchain.into(),
            toolchain_sha256: sha.into(),
            dependencies: none(),
            prelude_sha256: sha256_hex(g.prelude().as_bytes()),
            statement: g.statement().into(),
            statement_sha256: sha256_hex(g.statement().as_bytes()),
            artifact_module: "Proofs.Q".into(),
            artifact_sha256: sha256_hex(art.as_bytes()),
            theorem: "Proofs.q".into(),
            check: "Chk.check".into(),
        };
        let checked = check_envelope(&theory, &profile, &q, &[], &env, art.as_bytes()).unwrap();
        let run = execute(&checked, art.as_bytes(), &tools).unwrap().unwrap();
        let count = fs::read_to_string(count.join("n")).unwrap_or_default();
        Some((run, count))
    }

    /// Writes the output of a compile step and exits 0.
    #[cfg(unix)]
    const COMPILE: &str = "for a; do case $a in /w/out/*) echo full > $a; esac; done";

    /// A compile step that leaves output and crashes ends the run, although a
    /// second attempt would succeed.
    #[cfg(unix)]
    #[test]
    fn output_of_a_crashed_compile_is_never_used() {
        for step in ["prelude", "artifact"] {
            let lean = format!(
                "{COMPILE}
                case \"$*\" in */w/out/{step}.olean*)
                  echo x >> /cnt/n; test $(wc -l < /cnt/n) -gt 1 || kill -SEGV $$;;
                esac"
            );
            let Some((run, count)) = execute_scripts(&lean, "exit 0") else {
                return;
            };
            let last = run.steps.last().unwrap();
            assert_eq!(
                (last.name, last.outcome, last.attempts),
                (step, Outcome::Failed, 1)
            );
            assert_eq!(count, "x\n");
            assert_eq!(run.verdict, AuditVerdict::Rejected(LeanReject::Invalid));
        }
    }

    /// Replay and recheck are run again from a clean, read-only view. A
    /// crashed recheck's evidence is kept as a log and never counted.
    #[cfg(unix)]
    #[test]
    fn crashed_replay_and_recheck_pass_nothing_on() {
        let clean = "ls -A /tmp; : > /tmp/left
            for d in /w/check /w/tool; do touch $d/x 2>/dev/null && echo WRITABLE; done";
        let lean = format!(
            "case \"$*\" in *--run*) {clean}
              echo v >> /cnt/n; test $(grep -c v /cnt/n) -gt 1 && exit 0
              echo 'MODULE Proofs.Q /w/check/Proofs/Q.olean'; echo 'STATUS ok'; kill -SEGV $$;;
            esac
            {COMPILE}"
        );
        let replay =
            format!("{clean}; echo r >> /cnt/n; test $(grep -c r /cnt/n) -gt 1 || kill -SEGV $$");
        let Some((run, count)) = execute_scripts(&lean, &replay) else {
            return;
        };
        assert_eq!(count, "r\nr\nv\nv\n");
        let [.., replay, verify] = &run.steps[..] else {
            panic!("{:?}", run.steps)
        };
        assert_eq!(
            (replay.name, replay.outcome, replay.attempts),
            ("replay", Outcome::Ok, 2)
        );
        assert!(replay.crashes[0].contains("139"));
        assert_eq!((verify.name, verify.attempts), ("verify", 2));
        assert!(verify.crashes[0].contains("STATUS ok"));
        // The second recheck exits 0 without evidence: refused.
        assert_eq!(verify.outcome, Outcome::Failed);
        assert_eq!(run.verdict, AuditVerdict::Rejected(LeanReject::Invalid));
        let logs = format!("{:?}", run.steps);
        assert!(
            !logs.contains("left") && !logs.contains("WRITABLE"),
            "{logs}"
        );
    }

    /// Modes set inside the sandbox (`chmod 000`, a setuid bit) neither turn
    /// the read-back into an executor error nor keep the work directory.
    #[cfg(unix)]
    #[test]
    fn modes_set_in_the_sandbox_are_reclaimed() {
        use std::os::unix::fs::PermissionsExt;
        let work = work_dir().unwrap();
        let root = work.0.clone();
        assert_eq!(
            fs::metadata(&root).unwrap().permissions().mode() & 0o777,
            0o700
        );
        let out = work.0.join("out-artifact");
        let Some(sb) = sandbox(Vec::new()) else {
            return;
        };
        let script = "mkdir /w/out/d && echo x > /w/out/d/f && cp /bin/true /w/out/s \
            && chmod 4755 /w/out/s && chmod 000 /w/out/d && echo x > /w/out/artifact.olean \
            && chmod 000 /w/out/artifact.olean && chmod 000 /w/out && echo done";
        let cmd = sb.command(
            "/bin/sh",
            &["-c", script],
            &[],
            &[Mount::rw(&out, SANDBOX_OUT)],
            "/",
        );
        let s = run("modes", cmd, &work.0, &long_limits()).unwrap();
        assert_eq!((s.outcome, s.output.trim()), (Outcome::Ok, "done"));
        assert_eq!(
            read_output(&out.join("artifact.olean")).unwrap().unwrap(),
            b"x\n"
        );
        let mode = fs::metadata(out.join("s")).unwrap().permissions().mode();
        assert_eq!(mode & 0o7777, 0o600, "setuid bit removed");
        assert!(read_output(&out.join("d")).unwrap().is_err());
        drop(work);
        assert!(!root.exists());
    }

    #[cfg(unix)]
    #[test]
    fn compile_output_is_read_only_from_a_bounded_regular_file() {
        let work = work_dir().unwrap();
        let dir = work.0.join("out-artifact");
        let f = dir.join("artifact.olean");
        assert!(read_output(&f).unwrap().is_err(), "missing");
        fs::write(&f, b"olean").unwrap();
        assert_eq!(read_output(&f).unwrap().unwrap(), b"olean");
        fs::remove_file(&f).unwrap();
        std::os::unix::fs::symlink("/dev/zero", &f).unwrap();
        assert!(read_output(&f).unwrap().is_err(), "link");
        fs::remove_file(&f).unwrap();
        let made = Command::new("mkfifo").arg(&f).status().unwrap();
        assert!(made.success());
        assert!(read_output(&f).unwrap().is_err(), "FIFO");
        fs::remove_file(&f).unwrap();
        fs::File::create(&f)
            .unwrap()
            .set_len(MAX_OLEAN_BYTES + 1)
            .unwrap();
        assert!(read_output(&f).unwrap().is_err(), "too large");
    }

    /// Elaboration-time code of an artifact, compiled with the same mounts
    /// as the artifact step of [`execute`] (the envelope check would refuse
    /// `#eval`, so the compile is run directly): it cannot write anything
    /// but its output directory (not the sources, the prelude, the
    /// toolchain or the sandbox root), cannot move the directories the host
    /// reads, cannot see the host, cannot nest a user namespace, and a
    /// process it starts with `setsid` ends with the step.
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
        let prelude = "LogiStream.T1.Upre";
        let pre = source_path(&work.0.join("pre"), prelude).with_extension("olean");
        fs::create_dir_all(pre.parent().unwrap()).unwrap();
        fs::write(&pre, b"PRE").unwrap();
        let pre_in = source_path(Path::new(SANDBOX_PRE), prelude).with_extension("olean");
        let host = work.0.display().to_string();
        let lean_src = format!(
            r#"def attempt (what : String) (act : IO Unit) : IO Unit := do
  try act; IO.println s!"FAIL {{what}}" catch _ => IO.println s!"refused {{what}}"
#eval show IO Unit from do
  attempt "toolchain" (IO.FS.writeFile "{SANDBOX_ROOT}/lib/lean/Init/Evil.olean" "")
  attempt "toolchain-dir" (IO.FS.writeFile "{SANDBOX_ROOT}/lib/lean/Planted.olean" "")
  attempt "root" (IO.FS.writeFile "/planted" "")
  attempt "prelude" (IO.FS.writeFile "{pre}" "")
  attempt "rename-pre" (IO.FS.rename "{SANDBOX_PRE}/LogiStream" "{SANDBOX_PRE}/Moved")
  attempt "rename-src" (IO.FS.rename "{SANDBOX_SRC}/Proofs" "{SANDBOX_SRC}/Moved")
  attempt "sources" (IO.FS.writeFile "{SANDBOX_SRC}/x" "")
  attempt "rename-out" (IO.FS.rename "{SANDBOX_OUT}" "/w/moved")
  attempt "host" (IO.FS.writeFile "{host}/check/x" "")
  if ← System.FilePath.pathExists "{host}" then IO.println "FAIL host visible"
  if ← System.FilePath.pathExists "{SANDBOX_ROOT}/lib/lean/Lake.olean" then IO.println "FAIL unpinned file visible"
  let nested ← IO.Process.output {{ cmd := "/usr/bin/unshare", args := #["-U", "true"] }}
  if nested.exitCode == 0 then IO.println "FAIL nested user namespace"
  IO.FS.writeFile "{SANDBOX_OUT}/scratch" "ok"
  let _ ← IO.Process.spawn {{ cmd := "/usr/bin/setsid", args := #["sh", "-c", "sleep 2; echo leaked > {SANDBOX_OUT}/leak"] }}
  IO.println "done"
"#,
            pre = pre_in.display(),
        );
        let src = work.0.join("src-artifact/Proofs/Evil.lean");
        fs::create_dir_all(src.parent().unwrap()).unwrap();
        fs::write(&src, lean_src).unwrap();
        let bin = format!("{SANDBOX_ROOT}/bin");
        let path = format!("{SANDBOX_SRC}:{SANDBOX_PRE}:{SANDBOX_ROOT}/lib/lean");
        let o = format!("{SANDBOX_OUT}/artifact.olean");
        let cmd = tools.sandbox.command(
            &format!("{bin}/lean"),
            &["-o", &o, "/w/src/Proofs/Evil.lean"],
            &[("LEAN_PATH", &path), ("PATH", &bin)],
            &compile_mounts(&work.0, true),
            SANDBOX_SRC,
        );
        let s = run("artifact", cmd, &work.0, &long_limits()).unwrap();
        assert_eq!(s.outcome, Outcome::Ok, "{}", s.output);
        for what in [
            "toolchain",
            "toolchain-dir",
            "root",
            "prelude",
            "rename-pre",
            "rename-src",
            "sources",
            "rename-out",
            "host",
        ] {
            assert!(
                s.output.contains(&format!("refused {what}\n")),
                "{}",
                s.output
            );
        }
        assert!(!s.output.contains("FAIL"), "{}", s.output);
        assert!(s.output.contains("done"), "{}", s.output);
        let out = work.0.join("out-artifact");
        assert!(read_output(&out.join("artifact.olean")).unwrap().is_ok());
        assert_eq!(fs::read(out.join("scratch")).unwrap(), b"ok");
        assert_eq!(fs::read(&pre).unwrap(), b"PRE");
        assert!(tools.unchanged().unwrap());
        std::thread::sleep(Duration::from_secs(3));
        assert!(!out.join("leak").exists());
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
            crashes: Vec::new(),
        }
    }

    #[test]
    fn recheck_keeps_resource_outcome_and_both_postcheck_diagnostics() {
        let error = || io::Error::new(io::ErrorKind::NotFound, "private detail");
        let log = "AXIOM prelude ax_0\nSTATUS limit";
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
        let log = "MODULE Prelude /w/Prelude.olean\nMODULE Proofs.Q /w/Proofs/Q.olean\nAXIOM prelude ax_0\nSTATUS ok\n";
        let mut step = recheck_step(Outcome::Ok, log);
        assert_eq!(
            finish_recheck(&mut step, Ok(true), Ok(true)),
            Some(RecheckReport {
                loaded: vec![
                    "Prelude /w/Prelude.olean".into(),
                    "Proofs.Q /w/Proofs/Q.olean".into(),
                ],
                axioms: vec!["prelude ax_0".into()],
            })
        );
        assert_eq!(step.outcome, Outcome::Ok);
        assert_eq!(step.output, log);

        for log in [
            "AXIOM prelude ax_0",
            "STATUS\nSTATUS ok",
            "STATUS unknown",
            "STATUS ok\nSTATUS ok",
            "STATUS limit\nSTATUS ok",
            "STATUS ok\nAXIOM prelude ax_0",
            // The rest of a name that was printed with a line break.
            "AXIOM prelude ax_0\n✝\nSTATUS ok",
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
