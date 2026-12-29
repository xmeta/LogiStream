use super::{MAX_OLEAN_BYTES, SANDBOX_OUT, SANDBOX_PRE, SANDBOX_SRC, SANDBOX_TMP_BYTES};
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};

/// One bind mount: host path, path inside the sandbox, writable or not.
#[derive(Clone, Debug)]
pub(super) struct Mount {
    host: PathBuf,
    inside: String,
    writable: bool,
}

impl Mount {
    pub(super) fn ro(host: impl Into<PathBuf>, inside: impl Into<String>) -> Self {
        Self {
            host: host.into(),
            inside: inside.into(),
            writable: false,
        }
    }
    pub(super) fn rw(host: impl Into<PathBuf>, inside: impl Into<String>) -> Self {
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
pub(super) struct Sandbox {
    view: Vec<Mount>,
}

impl Sandbox {
    /// Fails with `Unsupported` when bubblewrap is not installed: there is
    /// no unisolated fallback.
    pub(super) fn new(view: Vec<Mount>) -> io::Result<Self> {
        if !Path::new(BWRAP).is_file() {
            return Err(io::Error::new(
                io::ErrorKind::Unsupported,
                format!("{BWRAP} not found: Lean steps run only inside the sandbox"),
            ));
        }
        Ok(Self { view })
    }

    pub(super) fn command(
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

/// Work directory removed on drop, after [`reclaim`] (and, if removal still
/// fails, `chmod -R` and one more attempt). Best effort: a failure is not
/// reported, and the directory may then remain (it is `0o700`).
pub(super) struct Work(pub(super) PathBuf);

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

pub(super) fn work_dir() -> io::Result<Work> {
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

pub(super) fn source_path(root: &Path, module: &str) -> PathBuf {
    let mut p = root.to_path_buf();
    for part in module.split('.') {
        p.push(part);
    }
    p.set_extension("lean");
    p
}

/// Mounts of a compile step: the sources read-only, and only the step's
/// own flat output directory writable. The artifact's compile also sees the
/// compiled prelude, which the host copied out of the prelude step's output,
/// read-only. Nothing the artifact's code does in the sandbox can move or
/// replace a file the host reads afterwards except its own output.
pub(super) fn compile_mounts(work: &Path, artifact: bool) -> Vec<Mount> {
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
pub(super) fn read_output(path: &Path) -> io::Result<Result<Vec<u8>, String>> {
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

