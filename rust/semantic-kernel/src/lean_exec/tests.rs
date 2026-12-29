use super::manifest::{extra_init_oleans, init_modules, provenance, unpinned, BOUND_TREES};
use super::recheck::{axiom_names, finish_recheck, RecheckReport};
use super::runner::{classify, run, run_retrying, Exit, Limits, Observed, ATTEMPTS};
use super::sandbox::{compile_mounts, read_output, source_path, work_dir, Mount, Sandbox};
use super::*;
use crate::lean::{check_envelope, sha256_hex, AuditVerdict, LeanEnvelope, LeanProfile, LeanReject};
use std::fs;
use std::io;
use std::path::Path;
use std::process::Command;
use std::time::Duration;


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
    let kernel = crate::epistemic::test_kernel();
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
