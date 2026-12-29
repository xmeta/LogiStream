use super::sandbox::{source_path, Mount, Sandbox};
use super::SANDBOX_ROOT;
use crate::lean::sha256_hex;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::process::Stdio;

/// Pinned manifest of the toolchain (`sha256sum` format). CI checks every
/// listed file; the executor uses it for the exact set of `Init` modules.
pub(super) const MANIFEST: &str = include_str!("../../lean/toolchain-v4.36.0-x86_64-linux.sha256");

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
pub(super) fn init_modules() -> Vec<String> {
    manifest_entries()
        .filter_map(|(_, rel)| olean_module(rel))
        .filter(|m| m == "Init" || m.starts_with("Init."))
        .collect()
}

/// `.olean` files under the toolchain's `Init` tree that the manifest does
/// not list (a module added there would otherwise be trusted as `Init`),
/// and any symbolic link in that tree. [`unpinned`] covers this and more;
/// this narrower check is kept as its own freeze diagnostic.
pub(super) fn extra_init_oleans(libdir: &Path, known: &[String]) -> io::Result<Vec<String>> {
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
pub(super) struct Pinned {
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

pub(super) fn manifest_entries() -> impl Iterator<Item = (&'static str, &'static str)> {
    MANIFEST.lines().filter_map(|l| {
        let (hash, rel) = l.split_once("  ")?;
        Some((hash, rel))
    })
}

/// Toolchain trees bound into the sandbox as whole directories. Every file
/// in them must be a manifest file ([`unpinned`]); the other manifest files
/// are bound one by one, so nothing else of the toolchain is visible.
pub(super) const BOUND_TREES: [&str; 3] = ["lib/lean/Init", "lib/lean/Lean", "lib/lean/Std"];

/// Entries under [`BOUND_TREES`] that are not regular manifest files:
/// files the manifest does not list, symbolic links, and anything else
/// that is neither a file nor a directory.
pub(super) fn unpinned(
    root: &Path,
    pinned: &std::collections::BTreeSet<&str>,
) -> io::Result<Vec<String>> {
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

/// A located toolchain whose every [`MANIFEST`] file matched its pinned
/// SHA-256 when located. Afterwards only each file's [`Stamp`] is rechecked
/// (cheap), around every run.
#[derive(Clone, Debug)]
pub struct LeanTools {
    pub(super) libdir: PathBuf,
    pub(super) root: PathBuf,
    pub(super) version: String,
    pub(super) fingerprint: String,
    pub(super) pinned: Vec<Pinned>,
    pub(super) sandbox: Sandbox,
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
    pub(super) fn unpinned(&self) -> io::Result<Vec<String>> {
        let rels = self.pinned.iter().map(|p| p.rel.as_str()).collect();
        unpinned(&self.root, &rels)
    }
    /// Every pinned file still has the [`Stamp`] it had when verified.
    /// The bound trees still hold only manifest files.
    pub(super) fn unchanged(&self) -> io::Result<bool> {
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
    pub(super) fn matches(&self, toolchain: &str) -> bool {
        toolchain
            .strip_prefix("leanprover/lean4:v")
            .is_some_and(|v| self.version.contains(&format!("(version {v},")))
    }
}

/// The frozen directory holds exactly the two copies written there, so no
/// module (in particular no `Init` module) can resolve to it otherwise.
pub(super) fn frozen_only(
    dir: &Path,
    frozen: &[(PathBuf, String)],
) -> io::Result<Result<(), String>> {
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
pub(super) fn provenance(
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
