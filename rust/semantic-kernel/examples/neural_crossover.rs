//! S-rust of #69 (docs/neural-crossover-protocol.md): `derive_indexed(Mode::Demand)`.
//!
//! One task per input line, one JSON answer per output line, in order. A line is
//! space-separated tokens:
//!
//!     q P A B  nf (P A B)*nf  nr (P A B  k (P A B)*k)*nr
//!
//! where P is ancestor, likes, parent or prami. Rules keep their input order, so the rule IDs
//! of a proof are the task's own. A positive answer lists the rule IDs of the proof's rule
//! steps in derivation order; a negative answer carries an inductive cut, built here and timed
//! as the certificate: the demand slice's atoms that its rules do not derive from its facts.
//! Neither is trusted: the caller checks both against the original rules. Times cover the
//! search and the certificate only, not parsing or writing.
use logistream_semantic_kernel::{
    derive_indexed, Atom, Limits, Mode, Outcome, Predicate, Rule, Snapshot, Step,
};
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::io::{self, BufRead, Write};
use std::time::Instant;

const LIMITS: Limits = Limits {
    fuel: usize::MAX,
    nodes: usize::MAX,
};

fn predicate(name: &str) -> Result<Predicate, String> {
    match name {
        "ancestor" => Ok(Predicate::Ancestor),
        "likes" => Ok(Predicate::Likes),
        "parent" => Ok(Predicate::Parent),
        "prami" => Ok(Predicate::Prami),
        _ => Err(format!("unknown predicate {name}")),
    }
}

struct Tokens<'a>(std::str::SplitAsciiWhitespace<'a>);

impl Tokens<'_> {
    fn word(&mut self) -> Result<&str, String> {
        self.0.next().ok_or_else(|| "line ended early".to_string())
    }

    fn count(&mut self) -> Result<usize, String> {
        self.word()?.parse().map_err(|_| "bad count".to_string())
    }

    fn atom(&mut self) -> Result<Atom, String> {
        let p = predicate(self.word()?)?;
        let (x, y) = (self.word()?.to_string(), self.word()?.to_string());
        Atom::new(p, &x, &y).map_err(str::to_string)
    }
}

struct Task {
    query: Atom,
    facts: BTreeSet<Atom>,
    rules: Vec<(Atom, Vec<Atom>)>,
}

fn parse(line: &str) -> Result<Task, String> {
    let mut t = Tokens(line.split_ascii_whitespace());
    if t.word()? != "q" {
        return Err("expected q".into());
    }
    let query = t.atom()?;
    let mut facts = BTreeSet::new();
    for _ in 0..t.count()? {
        facts.insert(t.atom()?);
    }
    let mut rules = Vec::new();
    for _ in 0..t.count()? {
        let head = t.atom()?;
        let mut body = Vec::new();
        for _ in 0..t.count()? {
            body.push(t.atom()?);
        }
        rules.push((head, body));
    }
    if t.0.next().is_some() {
        return Err("trailing tokens".into());
    }
    Ok(Task {
        query,
        facts,
        rules,
    })
}

/// The demand slice's atoms that its rules do not derive from its facts (counting method).
fn cut(task: &Task) -> Vec<&Atom> {
    let mut heads: BTreeMap<&Atom, Vec<usize>> = BTreeMap::new();
    for (i, (head, _)) in task.rules.iter().enumerate() {
        heads.entry(head).or_default().push(i);
    }
    let mut atoms = BTreeSet::from([&task.query]);
    let mut selected = BTreeSet::new();
    let mut todo = vec![&task.query];
    while let Some(a) = todo.pop() {
        for &i in heads.get(a).map(Vec::as_slice).unwrap_or(&[]) {
            if selected.insert(i) {
                for b in &task.rules[i].1 {
                    if atoms.insert(b) {
                        todo.push(b);
                    }
                }
            }
        }
    }
    let mut left = BTreeMap::new();
    let mut wait: BTreeMap<&Atom, Vec<usize>> = BTreeMap::new();
    for &i in &selected {
        let body: BTreeSet<&Atom> = task.rules[i].1.iter().collect();
        left.insert(i, body.len());
        for b in body {
            wait.entry(b).or_default().push(i);
        }
    }
    let mut derived: BTreeSet<&Atom> = atoms
        .iter()
        .copied()
        .filter(|a| task.facts.contains(*a))
        .collect();
    let mut queue: VecDeque<&Atom> = derived.iter().copied().collect();
    while let Some(a) = queue.pop_front() {
        for &i in wait.get(a).map(Vec::as_slice).unwrap_or(&[]) {
            let n = left.get_mut(&i).expect("selected rule");
            *n -= 1;
            let head = &task.rules[i].0;
            if *n == 0 && derived.insert(head) {
                queue.push_back(head);
            }
        }
    }
    atoms.into_iter().filter(|a| !derived.contains(a)).collect()
}

fn quote(text: &str) -> String {
    format!("\"{text}\"")
}

fn answer(task: &Task) -> Result<String, String> {
    let rules = task
        .rules
        .iter()
        .map(|(h, b)| Rule::new(h.clone(), b.clone()).map_err(str::to_string))
        .collect::<Result<Vec<_>, _>>()?;
    let snapshot = Snapshot::new(0, task.facts.clone(), rules);
    let start = Instant::now();
    let outcome = derive_indexed(&snapshot, &task.query, LIMITS, Mode::Demand);
    let search = start.elapsed().as_nanos();
    Ok(match outcome {
        Outcome::Candidate(proof) => {
            let ids: Vec<String> = proof
                .steps
                .iter()
                .filter_map(|s| match s {
                    Step::Rule { rule, .. } => Some(rule.to_string()),
                    Step::Fact(_) => None,
                })
                .collect();
            format!(
                "{{\"status\":\"VERIFIED\",\"search_ns\":{search},\"certificate_ns\":0,\"rules\":[{}]}}",
                ids.join(",")
            )
        }
        Outcome::Nonderived => {
            let start = Instant::now();
            let atoms = cut(task);
            let certificate = start.elapsed().as_nanos();
            let atoms: Vec<String> = atoms.iter().map(|a| quote(&a.as_text())).collect();
            format!(
                "{{\"status\":\"NONDERIVED\",\"search_ns\":{search},\"certificate_ns\":{certificate},\"cut\":[{}]}}",
                atoms.join(",")
            )
        }
        Outcome::Unknown => {
            format!("{{\"status\":\"UNKNOWN\",\"search_ns\":{search},\"certificate_ns\":0}}")
        }
    })
}

fn main() {
    let stdin = io::stdin();
    let mut out = io::stdout().lock();
    for line in stdin.lock().lines() {
        let line = line.expect("read");
        let reply = parse(&line).and_then(|t| answer(&t)).unwrap_or_else(|e| {
            format!(
                "{{\"status\":\"ERROR\",\"error\":{}}}",
                quote(&e.replace('"', "'"))
            )
        });
        writeln!(out, "{reply}").expect("write");
        out.flush().expect("flush");
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn answers_a_proof_and_a_cut() {
        let t = parse("q likes a b 1 parent a b 2 likes a b 1 parent a b likes b a 1 likes a b")
            .unwrap();
        assert_eq!(answer(&t).unwrap().split("\"rules\":").nth(1), Some("[0]}"));
        let t = parse("q likes b a 1 parent a b 1 likes b a 1 likes a b").unwrap();
        let reply = answer(&t).unwrap();
        assert!(reply.starts_with("{\"status\":\"NONDERIVED\""), "{reply}");
        assert!(
            reply.ends_with("\"cut\":[\"likes(a,b)\",\"likes(b,a)\"]}"),
            "{reply}"
        );
    }

    #[test]
    fn refuses_bad_lines() {
        assert!(parse("q likes a b 0 0 extra").is_err());
        assert!(parse("q knows a b 0 0").is_err());
        assert!(parse("q likes A b 0 0").is_err());
        assert!(parse("q likes a b 1").is_err());
    }
}
