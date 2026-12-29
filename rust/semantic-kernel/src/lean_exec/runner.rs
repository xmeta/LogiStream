use super::{Outcome, Step};
use std::fs;
use std::io;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

pub(super) struct Limits {
    pub(super) wall: Duration,
    pub(super) output: u64,
    pub(super) memory_mb: u64,
    pub(super) heartbeats: u64,
}

/// Work directory removed on drop, after [`reclaim`] (and, if removal still
/// fails, `chmod -R` and one more attempt). Best effort: a failure is not

/// A replay or recheck whose process was killed by a signal without any
/// resource limit being reached (a crash, not a verdict; seen rarely from
/// `leanchecker`) is run again, at most [`ATTEMPTS`] times in all (see
/// [`run_retrying`]). A step that still crashes stays `Failed`, so the result
/// is `Invalid`. `Timeout` and `Limit` are final (see [`classify`]).
pub(super) const ATTEMPTS: u32 = 3;

/// bubblewrap exits with 128 plus the signal number of the process inside.
/// Only SIGSEGV, the crash seen from `leanchecker`, is retried; a stack
/// overflow (SIGABRT) or an out-of-memory kill would only repeat.
pub(super) const SANDBOXED_SEGV: i32 = 128 + 11;

/// How a process ended, when it ended by itself.
#[derive(Clone, Copy, Debug)]
pub(super) struct Exit {
    pub(super) success: bool,
    /// Terminated by a signal: directly (no exit code), or by SIGSEGV inside
    /// the sandbox (see [`SANDBOXED_SEGV`]).
    pub(super) signaled: bool,
}

/// What the parent saw about resources. `exhausted` is Lean's own
/// exhaustion diagnostic, counted only for steps other than the recheck.
#[derive(Clone, Copy, Debug, Default)]
pub(super) struct Observed {
    pub(super) late: bool,
    pub(super) over: bool,
    pub(super) exhausted: bool,
}

/// Outcome of one attempt, and whether it may be retried. Precedence:
/// wall clock (also when the process exited, or was killed: `None`), then
/// output cap, then success, then Lean's exhaustion diagnostic, then
/// failure. Only a `Failed` attempt that ended by a signal is retryable, so
/// a resource outcome is terminal.
pub(super) fn classify(exit: Option<Exit>, seen: Observed) -> (Outcome, bool) {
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
pub(super) fn run(name: &'static str, mut cmd: Command, work: &Path, limits: &Limits) -> io::Result<Step> {
    Ok(run_once(name, &mut cmd, work, limits)?.0)
}

/// Runs a step again after a crash. Only for commands whose sandbox has no
/// writable host mount: each attempt starts a new sandbox with an empty
/// `/tmp`, so nothing passes from one attempt to the next.
pub(super) fn run_retrying(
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
