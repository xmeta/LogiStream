//! Local one-key issue boundary model; no dispatch or external service.
use std::{
    fs::{self, OpenOptions},
    io::{ErrorKind, Write},
    path::{Path, PathBuf},
    sync::{Arc, Barrier},
    thread,
};

#[derive(Debug, PartialEq, Eq)]
enum Claim {
    Reserved,
    PriorAttemptUnknown,
}

fn claim(path: &Path) -> std::io::Result<Claim> {
    match OpenOptions::new().write(true).create_new(true).open(path) {
        Ok(mut f) => {
            f.write_all(b"attempt-boundary\n")?;
            f.sync_data()?;
            Ok(Claim::Reserved)
        }
        Err(e) if e.kind() == ErrorKind::AlreadyExists => Ok(Claim::PriorAttemptUnknown),
        Err(e) => Err(e),
    }
}

struct Fixture(PathBuf);

impl Drop for Fixture {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).expect("remove disposable fixture");
    }
}

fn fixture(test: &str) -> Fixture {
    let p = std::env::temp_dir().join(format!("recovery-contract-{}-{test}", std::process::id()));
    // Exclusive creation; collision aborts without removal or overwrite.
    fs::create_dir(&p).expect("fresh private fixture directory required");
    Fixture(p)
}

#[test]
fn event_and_monitor_record_same_work_key_once() {
    let dir = fixture("contention");
    // Identical fixed work key selected beforehand: (repo, PR, HEAD, stage,
    // packet, assignee), modelled as a single allowlisted literal pathname.
    let path = dir.0.join("fixture-key");
    let start = Arc::new(Barrier::new(3));
    let callers: Vec<_> = ["event", "monitor"]
        .into_iter()
        .map(|source| {
            let barrier = Arc::clone(&start);
            let target = path.clone();
            thread::spawn(move || {
                barrier.wait();
                (source, claim(&target).unwrap())
            })
        })
        .collect();
    start.wait();
    let observed: Vec<_> = callers.into_iter().map(|t| t.join().unwrap()).collect();
    assert_eq!(
        observed.iter().filter(|x| x.1 == Claim::Reserved).count(),
        1
    );
    assert_eq!(
        observed
            .iter()
            .filter(|x| x.1 == Claim::PriorAttemptUnknown)
            .count(),
        1
    );
    assert_eq!(fs::read_dir(&dir.0).unwrap().count(), 1);
    assert_eq!(fs::read(path).unwrap(), b"attempt-boundary\n");
}

#[test]
fn restart_does_not_reissue_unknown_after_boundary_or_torn_marker() {
    let dir = fixture("restart");
    let complete_marker = dir.0.join("claimed-no-receipt");
    assert_eq!(claim(&complete_marker).unwrap(), Claim::Reserved);
    // No dispatch takes place in the fixture. Only the recorded attempt
    // boundary survives; recovery must not infer delivery or non-delivery.
    assert_eq!(claim(&complete_marker).unwrap(), Claim::PriorAttemptUnknown);
    let incomplete_marker = dir.0.join("empty-marker-no-receipt");
    drop(
        OpenOptions::new()
            .create_new(true)
            .write(true)
            .open(&incomplete_marker)
            .unwrap(),
    );
    assert_eq!(
        claim(&incomplete_marker).unwrap(),
        Claim::PriorAttemptUnknown
    );
    assert_eq!(fs::read(incomplete_marker).unwrap(), b"");
    assert_eq!(fs::read_dir(&dir.0).unwrap().count(), 2);
    // A separate key with no evidence of any attempt is not blocked.
    assert_eq!(
        claim(&dir.0.join("independent-key")).unwrap(),
        Claim::Reserved
    );
}
