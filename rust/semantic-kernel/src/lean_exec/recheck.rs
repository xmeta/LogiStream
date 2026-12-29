use super::{Outcome, Step};
use std::io;

pub(super) fn report_name(name: &str) -> bool {
    !name.is_empty()
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'.')
}

/// Record an independent mismatch without losing a resource outcome that
/// the supervisor already observed. A child's report does not set an
/// outcome before the independent integrity checks.
pub(super) fn fail_integrity(step: &mut Step, detail: &str) {
    if !matches!(step.outcome, Outcome::Timeout | Outcome::Limit) {
        step.outcome = Outcome::Failed;
    }
    step.output.push('\n');
    step.output.push_str(detail);
}

#[derive(Debug, Default, Eq, PartialEq)]
pub(super) struct RecheckReport {
    pub(super) loaded: Vec<String>,
    /// `<prelude|artifact|init> <name>`: the declaring module and the axiom.
    pub(super) axioms: Vec<String>,
}

/// The reported axiom names, if each approved name was declared where it has
/// to be: a prelude axiom in the prelude, and no other axiom under its name.
/// A name alone does not identify an axiom.
pub(super) fn axiom_names(
    axioms: &[String],
    g: &crate::lean::Generated,
) -> Result<Vec<String>, String> {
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
pub(super) fn finish_recheck(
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
