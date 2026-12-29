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
use std::sync::Arc;
use std::time::Duration;

const VERIFY: &str = include_str!("../lean/verify.lean");


mod manifest;
mod recheck;
mod runner;
mod sandbox;
#[cfg(test)]
mod tests;

pub use manifest::{manifest_sha256, LeanTools};
use manifest::{extra_init_oleans, frozen_only, init_modules, provenance};
use recheck::{axiom_names, fail_integrity, finish_recheck, report_name};
use runner::{run, run_retrying, Limits};
use sandbox::{compile_mounts, read_output, source_path, work_dir, Mount};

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

