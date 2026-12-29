//! Total cost of keeping conclusions right under revision (#74 stage 3b,
//! docs/evidence-cost-protocol.md). One process runs one arm on one workload.
//!
//! ```text
//! evidence_cost <arm> <shape> <atoms> <asked> <pattern> <theory> <seed>
//! evidence_cost memory:<arm> <shape> <atoms> <asked> <pattern> <theory> <seed>
//! evidence_cost chance <shape> <atoms> <asked> <pattern> <theory> <seed>
//! evidence_cost audit <shape> <atoms> <asked> <pattern> <theory> <seed>
//! ```
use logistream_semantic_kernel::epistemic::{
    admit,
    revision::{
        chance::{Finding, Range, ONE},
        Cause, Change, Evidence, EvidenceBase, EvidenceId, Verdict,
    },
    Confidence, ProvenCert, Theory, TrustedKernel,
};
use logistream_semantic_kernel::prepared::{ClosureCache, PreparedIndex};
use logistream_semantic_kernel::{
    Atom, Limits, Mode, Outcome, Predicate, Proof, Rule, Snapshot, Step,
};
use std::alloc::{GlobalAlloc, Layout, System};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::atomic::{AtomicBool, AtomicIsize, Ordering};
use std::sync::Arc;
use std::time::Instant;

const COMMITS: usize = 64;
/// Large enough that no arm ever stops for lack of it.
const LIMITS: Limits = Limits {
    fuel: 1 << 32,
    nodes: 1 << 24,
};
const ARMS: [&str; 6] = [
    "incremental",
    "rebuild",
    "rebind",
    "rebind-again",
    "cache",
    "closure",
];

/// Counts live heap bytes while `COUNTING` is set, which it never is in a
/// timed run. Unlike the resident set, this does not depend on what the
/// construction of the workload left behind.
struct Counter;
static COUNTING: AtomicBool = AtomicBool::new(false);
static LIVE: AtomicIsize = AtomicIsize::new(0);
static PEAK: AtomicIsize = AtomicIsize::new(0);

fn count(bytes: isize) {
    if COUNTING.load(Ordering::Relaxed) {
        let live = LIVE.fetch_add(bytes, Ordering::Relaxed) + bytes;
        PEAK.fetch_max(live, Ordering::Relaxed);
    }
}

// SAFETY: every call goes unchanged to `System`; counting allocates nothing.
unsafe impl GlobalAlloc for Counter {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        count(layout.size() as isize);
        // SAFETY: the caller keeps the contract of `GlobalAlloc::alloc`.
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        count(-(layout.size() as isize));
        // SAFETY: `ptr` came from `System` with this layout.
        unsafe { System.dealloc(ptr, layout) }
    }
}

#[global_allocator]
static ALLOCATOR: Counter = Counter;

struct Lcg(u64);

impl Lcg {
    fn below(&mut self, n: usize) -> usize {
        self.0 = self
            .0
            .wrapping_mul(6_364_136_223_846_793_005)
            .wrapping_add(1_442_695_040_888_963_407);
        (self.0 >> 33) as usize % n
    }
}

type Clause = (usize, Vec<usize>);

/// Rules over atoms `0..n`, and the atoms that no rule derives.
fn graph(shape: &str, n: usize, rng: &mut Lcg) -> (Vec<Clause>, Vec<usize>) {
    let mut clauses: Vec<Clause> = Vec::new();
    match shape {
        // Layers of 64 with joins, alternatives and two-atom cycles.
        "layers" => {
            for h in 64..n {
                let below = (h / 64 - 1) * 64;
                let a = rng.below(64);
                let b = (a + 1 + rng.below(63)) % 64;
                clauses.push((h, vec![below + a, below + b]));
                if h % 3 == 0 {
                    clauses.push((h, vec![below + rng.below(64)]));
                }
                if h % 4 < 2 {
                    clauses.push((h, vec![h ^ 1]));
                }
            }
            (clauses, (0..64).collect())
        }
        // Chains of 256 with a second way in half way.
        "chains" => {
            for h in 0..n {
                match h % 256 {
                    0 | 1 => {}
                    128 => clauses.extend([(h, vec![h - 1]), (h, vec![h - 127])]),
                    2 => clauses.push((h, vec![h - 2])),
                    _ => clauses.push((h, vec![h - 1])),
                }
            }
            let ends = (0..n).filter(|h| h % 256 < 2).collect();
            (clauses, ends)
        }
        // Independent groups of 16: four base atoms and a small tree of joins.
        "islands" => {
            for h in (0..n).filter(|h| h % 16 >= 4) {
                let first = h - h % 16;
                let a = rng.below(h % 16);
                let b = rng.below(h % 16);
                let body = BTreeSet::from([first + a, first + b]);
                clauses.push((h, body.into_iter().collect()));
            }
            let ends = (0..n).filter(|h| h % 16 < 4).collect();
            (clauses, ends)
        }
        _ => panic!("unknown shape {shape}"),
    }
}

/// One change, with evidence named by its position in the history.
enum Op {
    Support(Evidence),
    Withdraw(usize),
    Clock(u64),
    Theory(Arc<Content>),
}

/// A theory with its axioms and rules, which the crate keeps private.
struct Content {
    theory: Arc<Theory>,
    axioms: BTreeSet<Atom>,
    rules: Vec<Rule>,
}

struct Turn {
    ops: Vec<Op>,
    queries: Vec<Atom>,
    /// The same for the audit: axioms, dropped rule, supported atoms, queries.
    axioms: BTreeSet<usize>,
    dropped: Option<usize>,
    supported: BTreeSet<usize>,
    /// Atoms without an axiom that lost their last evidence to the clock.
    expired: usize,
    asked: Vec<usize>,
}

struct Workload {
    first: Arc<Content>,
    clauses: Vec<Clause>,
    turns: Vec<Turn>,
}

fn atom(i: usize) -> Atom {
    Atom::new(Predicate::Likes, &format!("n{i}"), "z").expect("a valid token")
}

fn theory(
    kernel: &TrustedKernel,
    axioms: &BTreeSet<usize>,
    clauses: &[Clause],
    dropped: Option<usize>,
) -> Arc<Content> {
    let kept = clauses
        .iter()
        .enumerate()
        .filter(|(i, _)| Some(*i) != dropped);
    // The order in which the kernel lists approved rules.
    let rules: BTreeSet<(Atom, Vec<Atom>)> = kept
        .map(|(_, (h, body))| (atom(*h), body.iter().map(|&b| atom(b)).collect()))
        .collect();
    let rules: Vec<Rule> = rules
        .into_iter()
        .map(|(head, body)| Rule::new(head, body).expect("a rule within the limits"))
        .collect();
    let axioms: BTreeSet<Atom> = axioms.iter().map(|&a| atom(a)).collect();
    let theory = kernel.theory(axioms.clone(), rules.clone());
    Arc::new(Content {
        theory: Arc::new(theory.expect("a theory number")),
        axioms,
        rules,
    })
}

impl Workload {
    fn new(kernel: &TrustedKernel, spec: &[String]) -> Self {
        let [shape, n, asked, pattern, change, seed] = spec else {
            panic!("six workload arguments expected, got {spec:?}")
        };
        let n: usize = n.parse().expect("number of atoms");
        let asked: usize = asked.parse().expect("queries per commit");
        let mut rng = Lcg(seed.parse().expect("seed"));
        let (clauses, ends) = graph(shape, n, &mut rng);
        // A quarter of the base atoms are axioms, the others need evidence.
        let mut axioms: BTreeSet<usize> =
            ends.iter().copied().filter(|_| rng.below(4) == 0).collect();
        let first = theory(kernel, &axioms, &clauses, None);
        let hot: Vec<usize> = (0..32).map(|_| rng.below(n)).collect();
        let mut dropped = None;
        // Atom, expiry, whether still in use.
        let mut told: Vec<(usize, Option<u64>, bool)> = Vec::new();
        let mut clock = 0;
        let mut turns = Vec::new();
        for turn in 0..=COMMITS {
            let mut ops = Vec::new();
            let tell = |told: &mut Vec<_>, x: usize, until: Option<u64>| {
                let origin = format!("e{}", told.len());
                told.push((x, until, true));
                Op::Support(Evidence {
                    origin,
                    atom: atom(x),
                    expires_at: until,
                })
            };
            if turn == 0 {
                for &x in ends.iter().filter(|x| !axioms.contains(x)) {
                    if rng.below(3) != 0 {
                        ops.push(tell(&mut told, x, None));
                    }
                }
            } else if change == "theory" && turn % 8 == 0 {
                // Swap one axiom, and drop one rule or bring it back.
                let x = ends[rng.below(ends.len())];
                if !axioms.remove(&x) {
                    axioms.insert(x);
                }
                dropped = match dropped {
                    None => Some(rng.below(clauses.len())),
                    Some(_) => None,
                };
                ops.push(Op::Theory(theory(kernel, &axioms, &clauses, dropped)));
            }
            let before = clock;
            let mut gone = BTreeSet::new();
            for _ in 0..1 + rng.below(3) {
                match rng.below(8) {
                    0..=3 => {
                        let until = (rng.below(2) == 0).then(|| clock + 1 + rng.below(4) as u64);
                        // Prefer an atom that this makes a difference to.
                        let idle = |x: &usize| {
                            let used = |t: &(usize, Option<u64>, bool)| {
                                t.0 == *x && t.2 && t.1.is_none_or(|u| clock < u)
                            };
                            !axioms.contains(x) && !told.iter().any(used)
                        };
                        let mut picks = (0..8).map(|_| ends[rng.below(ends.len())]);
                        let first = picks.next().expect("eight picks");
                        let x = if idle(&first) {
                            first
                        } else {
                            picks.find(idle).unwrap_or(first)
                        };
                        ops.push(tell(&mut told, x, until));
                    }
                    4..=6 if turn > 0 => {
                        // Only evidence of earlier commits can be withdrawn.
                        let earlier =
                            told.len() - ops.iter().filter(|o| matches!(o, Op::Support(_))).count();
                        let i = rng.below(earlier.max(1));
                        if i < earlier && told[i].2 && gone.insert(i) {
                            ops.push(Op::Withdraw(i));
                        }
                    }
                    _ => {
                        clock += 1;
                        ops.push(Op::Clock(clock));
                    }
                }
            }
            if ops.is_empty() {
                clock += 1;
                ops.push(Op::Clock(clock));
            }
            gone.into_iter().for_each(|i| told[i].2 = false);
            let at = |clock: u64| -> BTreeSet<usize> {
                let active = told.iter().filter(|t| t.2 && t.1.is_none_or(|u| clock < u));
                active.map(|t| t.0).collect()
            };
            let supported = at(clock);
            let expired = at(before)
                .difference(&supported)
                .filter(|x| !axioms.contains(x))
                .count();
            let asked: Vec<usize> = (0..asked)
                .map(|_| match pattern.as_str() {
                    "hot" => hot[rng.below(hot.len())],
                    "uniform" => rng.below(n),
                    _ => panic!("unknown pattern {pattern}"),
                })
                .collect();
            turns.push(Turn {
                ops,
                queries: asked.iter().map(|&i| atom(i)).collect(),
                axioms: axioms.clone(),
                dropped,
                supported,
                expired,
                asked,
            });
        }
        Self {
            first,
            clauses,
            turns,
        }
    }
}

/// `C`ertain, `S`upported with the premises that need evidence, or `N`ot
/// derived.
type Reply = (char, Option<Arc<ProvenCert>>);

trait Arm {
    fn commit(&mut self, ops: &[Op]);
    fn ask(&mut self, query: &Atom) -> Reply;
}

struct Incremental<'k> {
    kernel: &'k TrustedKernel,
    base: EvidenceBase<'k>,
}

impl Arm for Incremental<'_> {
    fn commit(&mut self, ops: &[Op]) {
        let changes = ops.iter().map(|op| match op {
            Op::Support(e) => Change::Support(e.clone()),
            Op::Withdraw(i) => Change::Withdraw(self.base.evidence_id(*i).expect("known evidence")),
            Op::Clock(tick) => Change::Clock(*tick),
            Op::Theory(t) => Change::Theory(Arc::clone(&t.theory)),
        });
        let changes = changes.collect();
        let seen = self.base.revision();
        let report = self.base.revise(self.kernel, seen, changes, LIMITS.fuel);
        assert!(report.expect("a valid commit").settled);
    }
    fn ask(&mut self, query: &Atom) -> Reply {
        match self.base.ask(query, LIMITS).verdict() {
            Verdict::Certain(cert) => ('C', Some(Arc::clone(cert))),
            Verdict::Supported { cert, .. } => ('S', Some(Arc::clone(cert))),
            Verdict::NotDerived => ('N', None),
            Verdict::Unknown(hold) => panic!("no answer: {hold:?}"),
        }
    }
}

/// What every baseline needs besides its way to find proofs: the history, the
/// active evidence and the snapshots. It checks no commit, which favours the
/// baselines.
struct Ledger<'k> {
    kernel: &'k TrustedKernel,
    content: Arc<Content>,
    log: Vec<Evidence>,
    active: BTreeMap<Atom, BTreeSet<usize>>,
    expiring: BTreeMap<u64, Vec<usize>>,
    clock: u64,
    revision: u64,
    /// Whether the last commit brought another theory or another active atom.
    replaced: bool,
    gained: bool,
}

impl<'k> Ledger<'k> {
    fn new(kernel: &'k TrustedKernel, content: &Arc<Content>) -> Self {
        Self {
            kernel,
            content: Arc::clone(content),
            log: Vec::new(),
            active: BTreeMap::new(),
            expiring: BTreeMap::new(),
            clock: 0,
            revision: 0,
            replaced: true,
            gained: false,
        }
    }
    fn end(&mut self, i: usize) {
        let atom = &self.log[i].atom;
        if let Some(ids) = self.active.get_mut(atom) {
            ids.remove(&i);
            if ids.is_empty() {
                self.active.remove(atom);
            }
        }
    }
    fn commit(&mut self, ops: &[Op]) {
        self.revision += 1;
        (self.replaced, self.gained) = (false, false);
        for op in ops {
            match op {
                Op::Support(e) => {
                    let i = self.log.len();
                    self.log.push(e.clone());
                    if e.expires_at.is_none_or(|t| self.clock < t) {
                        self.gained |= !self.active.contains_key(&e.atom);
                        self.active.entry(e.atom.clone()).or_default().insert(i);
                        if let Some(t) = e.expires_at {
                            self.expiring.entry(t).or_default().push(i);
                        }
                    }
                }
                Op::Withdraw(i) => self.end(*i),
                Op::Clock(tick) => {
                    self.clock = *tick;
                    while let Some(due) = self.expiring.first_entry().filter(|d| d.key() <= tick) {
                        due.remove().into_iter().for_each(|i| self.end(i));
                    }
                }
                Op::Theory(t) => {
                    self.content = Arc::clone(t);
                    self.replaced = true;
                }
            }
        }
    }
    fn formal(&self) -> Arc<Snapshot> {
        Snapshot::new(
            self.revision,
            self.content.axioms.clone(),
            self.content.rules.clone(),
        )
    }
    fn world(&self) -> Arc<Snapshot> {
        let facts = self
            .content
            .axioms
            .iter()
            .chain(self.active.keys())
            .cloned()
            .collect();
        Snapshot::new(self.revision, facts, self.content.rules.clone())
    }
    /// Check a proof as the evidence base does.
    fn check(&self, query: &Atom, proof: &Proof) -> (bool, Arc<ProvenCert>) {
        let snapshot = &proof.snapshot;
        let cert = admit(
            self.kernel,
            &self.content.theory,
            snapshot,
            query,
            proof,
            LIMITS,
        );
        let cert = Arc::new(cert.expect("a valid proof"));
        let certain =
            Confidence::Proven(Arc::clone(&cert)).is_certain(&self.content.theory, snapshot);
        (certain, cert)
    }
    /// Search the world first: nothing is derivable without being so there.
    fn answer(
        &self,
        query: &Atom,
        find: impl Fn(Side) -> Outcome,
    ) -> (char, Option<(Proof, Arc<ProvenCert>)>) {
        let proof = match find(Side::World) {
            Outcome::Candidate(proof) => proof,
            Outcome::Nonderived => return ('N', None),
            Outcome::Unknown => panic!("out of fuel"),
        };
        let (certain, cert) = self.check(query, &proof);
        if certain {
            return ('C', Some((proof, cert)));
        }
        match find(Side::Formal) {
            Outcome::Candidate(proof) => {
                let (certain, cert) = self.check(query, &proof);
                assert!(certain, "a proof from axioms alone");
                ('C', Some((proof, cert)))
            }
            Outcome::Nonderived => ('S', Some((proof, cert))),
            Outcome::Unknown => panic!("out of fuel"),
        }
    }
}

#[derive(Clone, Copy)]
enum Side {
    World,
    Formal,
}

/// Index both snapshots, anew for every commit or keeping the rule index while
/// the rules are the same, and search backward from every query.
struct Search<'k> {
    ledger: Ledger<'k>,
    keep: bool,
    indexes: Option<(PreparedIndex, PreparedIndex)>,
}

impl<'k> Search<'k> {
    fn new(kernel: &'k TrustedKernel, content: &Arc<Content>, keep: bool) -> Self {
        Self {
            ledger: Ledger::new(kernel, content),
            keep,
            indexes: None,
        }
    }
    fn commit(&mut self, ops: &[Op]) {
        self.ledger.commit(ops);
        let fresh = |s| PreparedIndex::build(s, LIMITS.fuel).expect("enough fuel");
        let world = self.ledger.world();
        self.indexes = Some(match self.indexes.take() {
            Some((old, formal)) if self.keep && !self.ledger.replaced => (
                old.rebind(world, LIMITS.fuel).expect("the same rules"),
                formal,
            ),
            _ => (fresh(world), fresh(self.ledger.formal())),
        });
    }
    fn find(&self, query: &Atom) -> (char, Option<(Proof, Arc<ProvenCert>)>) {
        let (world, formal) = self.indexes.as_ref().expect("a first commit");
        self.ledger.answer(query, |side| {
            let index = match side {
                Side::World => world,
                Side::Formal => formal,
            };
            index.derive(query, LIMITS, Mode::Demand)
        })
    }
}

impl Arm for Search<'_> {
    fn commit(&mut self, ops: &[Op]) {
        Search::commit(self, ops);
    }
    fn ask(&mut self, query: &Atom) -> Reply {
        let (kind, found) = self.find(query);
        (kind, found.map(|(_, cert)| cert))
    }
}

/// The search with a kept rule index, and the last proof of every query. A
/// proof is used again if all its facts still hold, after a new check.
struct Cache<'k> {
    search: Search<'k>,
    proofs: BTreeMap<Atom, (char, Vec<Step>)>,
}

/// The steps that the last one rests on, with their premises renumbered.
fn trim(steps: &[Step]) -> Vec<Step> {
    let mut needed = vec![false; steps.len()];
    if let Some(last) = needed.last_mut() {
        *last = true;
    }
    for (i, step) in steps.iter().enumerate().rev() {
        if let (true, Step::Rule { premises, .. }) = (needed[i], step) {
            premises.iter().for_each(|&p| needed[p] = true);
        }
    }
    let mut place = vec![0; steps.len()];
    let mut kept = Vec::new();
    for (i, step) in steps.iter().enumerate().filter(|(i, _)| needed[*i]) {
        place[i] = kept.len();
        let mut step = step.clone();
        if let Step::Rule { premises, .. } = &mut step {
            premises.iter_mut().for_each(|p| *p = place[*p]);
        }
        kept.push(step);
    }
    kept
}

impl Arm for Cache<'_> {
    fn commit(&mut self, ops: &[Op]) {
        self.search.commit(ops);
        if self.search.ledger.replaced {
            self.proofs.clear();
        } else if self.search.ledger.gained {
            // What was not derivable may be now. Certain and supported stay
            // apart while the theory stays.
            self.proofs.retain(|_, (kind, _)| *kind != 'N');
        }
    }
    fn ask(&mut self, query: &Atom) -> Reply {
        let ledger = &self.search.ledger;
        if let Some((kind, steps)) = self.proofs.get(query) {
            let holds = |step: &Step| match step {
                Step::Fact(a) => ledger.content.axioms.contains(a) || ledger.active.contains_key(a),
                Step::Rule { .. } => true,
            };
            if *kind == 'N' {
                return ('N', None);
            }
            if steps.iter().all(holds) {
                let (world, _) = self.search.indexes.as_ref().expect("a first commit");
                let proof = Proof {
                    snapshot: Arc::clone(world.snapshot()),
                    steps: steps.clone(),
                };
                return (*kind, Some(ledger.check(query, &proof).1));
            }
        }
        let (kind, found) = self.search.find(query);
        let (steps, cert) = match found {
            Some((proof, cert)) => (trim(&proof.steps), Some(cert)),
            None => (Vec::new(), None),
        };
        self.proofs.insert(query.clone(), (kind, steps));
        (kind, cert)
    }
}

/// The complete closures of both snapshots, updated by the existing
/// [`ClosureCache`] of #17.
struct Closure<'k> {
    ledger: Ledger<'k>,
    closures: Option<(ClosureCache, ClosureCache)>,
}

impl Arm for Closure<'_> {
    fn commit(&mut self, ops: &[Op]) {
        self.ledger.commit(ops);
        let world = self.ledger.world();
        let fuel = LIMITS.fuel;
        let fresh = |s| ClosureCache::build(s, fuel, LIMITS).expect("enough fuel").0;
        self.closures = Some(match self.closures.take() {
            Some((old, formal)) if !self.ledger.replaced => {
                let next = old.rebind(world, fuel, LIMITS).expect("the same rules");
                (next.0, formal)
            }
            _ => (fresh(world), fresh(self.ledger.formal())),
        });
    }
    fn ask(&mut self, query: &Atom) -> Reply {
        let (world, formal) = self.closures.as_ref().expect("a first commit");
        let (kind, found) = self.ledger.answer(query, |side| match side {
            Side::World => world.derive(query, LIMITS),
            Side::Formal => formal.derive(query, LIMITS),
        });
        (kind, found.map(|(_, cert)| cert))
    }
}

fn arm<'k>(name: &str, kernel: &'k TrustedKernel, first: &Arc<Content>) -> Box<dyn Arm + 'k> {
    let search = |keep| Search::new(kernel, first, keep);
    match name {
        "incremental" => {
            let mut base = EvidenceBase::new(kernel, Arc::clone(&first.theory));
            assert!(base.settle(&mut LIMITS.fuel.clone()));
            Box::new(Incremental { kernel, base })
        }
        "rebuild" => Box::new(search(false)),
        "rebind" | "rebind-again" => Box::new(search(true)),
        "cache" => Box::new(Cache {
            search: search(true),
            proofs: BTreeMap::new(),
        }),
        "closure" => Box::new(Closure {
            ledger: Ledger::new(kernel, first),
            closures: None,
        }),
        _ => panic!("unknown arm {name}"),
    }
}

/// Everything derivable from `facts`: all rules again until nothing changes.
fn saturate(
    clauses: &[Clause],
    dropped: Option<usize>,
    facts: impl Iterator<Item = usize>,
    n: usize,
) -> Vec<bool> {
    let mut known = vec![false; n];
    facts.for_each(|f| known[f] = true);
    loop {
        let mut changed = false;
        for (i, (head, body)) in clauses.iter().enumerate() {
            if Some(i) != dropped && !known[*head] && body.iter().all(|&b| known[b]) {
                known[*head] = true;
                changed = true;
            }
        }
        if !changed {
            return known;
        }
    }
}

/// Compare every answer of every arm with the saturation, and the premises of
/// every certificate with the axioms and the active evidence. Not timed.
///
/// The active assessments behind the bounds are compared as well.
fn audit(kernel: &TrustedKernel, load: &Workload, n: usize) {
    let index: BTreeMap<Atom, usize> = (0..n).map(|i| (atom(i), i)).collect();
    let mut arms: Vec<_> = ARMS.iter().map(|a| arm(a, kernel, &load.first)).collect();
    let mut seen = BTreeMap::from([('C', 0), ('S', 0), ('N', 0)]);
    let (mut gained, mut lost) = (0, 0);
    let mut chance = Chance::new(kernel, &load.first);
    let ends: BTreeSet<usize> = load.clauses.iter().map(|(h, _)| *h).collect();
    let ends: Vec<usize> = (0..n).filter(|i| !ends.contains(i)).collect();
    let mut faded = 0;
    let mut last: Option<Vec<bool>> = None;
    for turn in &load.turns {
        let axioms = || turn.axioms.iter().copied();
        let from = |facts: &mut dyn Iterator<Item = usize>| {
            saturate(&load.clauses, turn.dropped, facts, n)
        };
        let certain = from(&mut axioms());
        let supported = from(&mut axioms().chain(turn.supported.iter().copied()));
        if let Some(last) = last.replace(supported.clone()) {
            let moved = |from: &[bool], to: &[bool]| {
                from.iter().zip(to).filter(|(f, t)| !**f && **t).count()
            };
            gained += moved(&last, &supported);
            lost += moved(&supported, &last);
        }
        arms.iter_mut().for_each(|a| a.commit(&turn.ops));
        faded += chance.commit(&turn.ops)[1].expired;
        for &i in &ends {
            // No rule derives it, so its bounds rest on its own assessments,
            // which are active exactly when the supports are.
            let told = chance.behind(&atom(i)) > 0;
            assert_eq!(told, turn.supported.contains(&i), "assessments of atom {i}");
        }
        for (query, &i) in turn.queries.iter().zip(&turn.asked) {
            let expected = if certain[i] {
                'C'
            } else if supported[i] {
                'S'
            } else {
                'N'
            };
            for (name, arm) in ARMS.iter().zip(&mut arms) {
                let (kind, cert) = arm.ask(query);
                assert_eq!(kind, expected, "{name}, atom {i}");
                assert_eq!(cert.is_some(), kind != 'N', "{name}, atom {i}");
                let Some(cert) = cert else { continue };
                let premises =
                    |set: &BTreeSet<Atom>| -> Vec<usize> { set.iter().map(|a| index[a]).collect() };
                let (given, assumed) = (premises(cert.axioms()), premises(cert.empirical()));
                assert!(given.iter().all(|a| turn.axioms.contains(a)), "{name}");
                assert!(assumed.iter().all(|a| turn.supported.contains(a)), "{name}");
                assert_eq!(assumed.is_empty(), kind == 'C', "{name}");
                let enough = from(&mut given.into_iter().chain(assumed));
                assert!(enough[i], "{name}: the premises do not give atom {i}");
            }
            *seen.entry(expected).or_default() += 1;
        }
    }
    let answers: usize = seen.values().sum();
    let expired: usize = load.turns.iter().map(|t| t.expired).sum();
    println!(
        "{{\"answers\":{answers},\"certain\":{},\"supported\":{},\"not_derived\":{},\"gained\":{gained},\"lost\":{lost},\"expired\":{expired},\"bounds_expired\":{faded},\"arms\":{}}}",
        seen[&'C'],
        seen[&'S'],
        seen[&'N'],
        ARMS.len()
    );
}

fn measure(name: &str, kernel: &TrustedKernel, load: &Workload) {
    let (mut commits, mut queries) = (Vec::new(), Vec::new());
    let mut kinds = String::new();
    let start = Instant::now();
    let mut arm = arm(name, kernel, &load.first);
    let setup = start.elapsed().as_nanos();
    for turn in &load.turns {
        let start = Instant::now();
        arm.commit(&turn.ops);
        let committed = start.elapsed().as_nanos();
        for query in &turn.queries {
            kinds.push(arm.ask(query).0);
        }
        queries.push(start.elapsed().as_nanos() - committed);
        commits.push(committed);
    }
    let start = Instant::now();
    drop(arm);
    let teardown = start.elapsed().as_nanos();
    let count = |k| kinds.matches(k).count();
    println!(
        "{{\"setup_ns\":{setup},\"commit_ns\":{commits:?},\"query_ns\":{queries:?},\"teardown_ns\":{teardown},\"certain\":{},\"supported\":{},\"not_derived\":{}}}",
        count('C'), count('S'), count('N')
    );
}

/// Peak and final live bytes that an arm adds to the workload.
fn weigh(name: &str, kernel: &TrustedKernel, load: &Workload) {
    COUNTING.store(true, Ordering::Relaxed);
    let mut arm = arm(name, kernel, &load.first);
    for turn in &load.turns {
        arm.commit(&turn.ops);
        for query in &turn.queries {
            arm.ask(query);
        }
    }
    COUNTING.store(false, Ordering::Relaxed);
    let read = |n: &AtomicIsize| n.load(Ordering::Relaxed);
    println!(
        "{{\"peak_bytes\":{},\"kept_bytes\":{}}}",
        read(&PEAK),
        read(&LIVE)
    );
}

/// Work on the bounds of one stream of commits.
#[derive(Clone, Copy, Default)]
struct Work {
    nanos: u128,
    fuel: usize,
    /// Bounds removed, and how many of them because an assessment expired.
    removed: usize,
    expired: usize,
}

/// A base that gets an assessment wherever the stream has a support, with the
/// same atom, expiry and withdrawal, and nothing else. So its commits cost
/// what the probability bounds cost, with the certain layer that every base
/// has. The changes of one turn go in up to three commits, to time them apart:
/// new and withdrawn assessments, the clock, and the theory.
struct Chance<'k> {
    kernel: &'k TrustedKernel,
    base: EvidenceBase<'k>,
    assessments: Vec<EvidenceId>,
}

impl<'k> Chance<'k> {
    fn new(kernel: &'k TrustedKernel, first: &Content) -> Self {
        let mut base = EvidenceBase::new(kernel, Arc::clone(&first.theory));
        assert!(base.settle(&mut LIMITS.fuel.clone()));
        Self {
            kernel,
            base,
            assessments: Vec::new(),
        }
    }

    fn revise(&mut self, changes: Vec<Change>) -> Work {
        if changes.is_empty() {
            return Work::default();
        }
        let seen = self.base.revision();
        let start = Instant::now();
        let report = self.base.revise(self.kernel, seen, changes, LIMITS.fuel);
        let nanos = start.elapsed().as_nanos();
        let report = report.expect("a valid commit");
        assert!(report.settled);
        let expired = |c: &&Cause| matches!(c, Cause::Expired(_));
        let work = Work {
            nanos,
            fuel: report.fuel_used,
            removed: report.bounds.len(),
            expired: report.bounds.values().filter(expired).count(),
        };
        self.assessments.extend(report.recorded);
        work
    }

    /// Records, clock and theory of one turn.
    fn commit(&mut self, ops: &[Op]) -> [Work; 3] {
        // A lower bound of 1 less one unit reaches as far as possible, and an
        // upper bound of 1 contradicts nothing.
        let range = Range::new(ONE - 1, ONE).expect("a range");
        let (mut records, mut clock, mut theory) = (Vec::new(), None, None);
        for op in ops {
            match op {
                Op::Support(e) => records.push(Change::Assess(e.clone(), range)),
                Op::Withdraw(i) => records.push(Change::Withdraw(self.assessments[*i].clone())),
                Op::Clock(tick) => clock = Some(Change::Clock(*tick)),
                Op::Theory(t) => theory = Some(Change::Theory(Arc::clone(&t.theory))),
            }
        }
        [
            records,
            clock.into_iter().collect(),
            theory.into_iter().collect(),
        ]
        .map(|changes| self.revise(changes))
    }

    /// Assessments that the bounds of `query` rest on.
    fn behind(&self, query: &Atom) -> usize {
        match self.base.estimate(query, LIMITS).finding() {
            Finding::Within { evidence, .. } => evidence.len(),
            Finding::Unknown(hold) => panic!("no estimate: {hold:?}"),
        }
    }
}

/// Time the commits and estimates of [`Chance`].
fn chance(kernel: &TrustedKernel, load: &Workload) {
    let mut arm = Chance::new(kernel, &load.first);
    let mut total = [Work::default(); 3];
    let (mut estimate, mut bounded) = (0, 0);
    for turn in &load.turns {
        for (sum, work) in total.iter_mut().zip(arm.commit(&turn.ops)) {
            sum.nanos += work.nanos;
            sum.fuel += work.fuel;
            sum.removed += work.removed;
            sum.expired += work.expired;
        }
        let start = Instant::now();
        for query in &turn.queries {
            bounded += usize::from(arm.behind(query) > 0);
        }
        estimate += start.elapsed().as_nanos();
    }
    let parts = ["record", "clock", "theory"].into_iter().zip(total);
    let parts = parts.map(|(name, w)| {
        format!(
            "\"{name}_ns\":{},\"{name}_fuel\":{},\"{name}_removed\":{},\"{name}_expired\":{},",
            w.nanos, w.fuel, w.removed, w.expired
        )
    });
    let parts: String = parts.collect();
    println!("{{{parts}\"estimate_ns\":{estimate},\"bounded\":{bounded}}}");
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let Some((mode, spec)) = args.split_first() else {
        eprintln!(
            "usage: evidence_cost <arm|audit> <shape> <atoms> <asked> <pattern> <theory> <seed>"
        );
        std::process::exit(2);
    };
    let kernel = TrustedKernel::bootstrap().expect("the first bootstrap");
    let load = Workload::new(&kernel, spec);
    match mode.as_str() {
        "audit" => audit(&kernel, &load, spec[1].parse().expect("number of atoms")),
        "chance" => chance(&kernel, &load),
        name => match name.strip_prefix("memory:") {
            Some(name) => weigh(name, &kernel, &load),
            None => measure(name, &kernel, &load),
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Every arm gives the answers of the saturation on small workloads.
    #[test]
    fn arms_agree_with_saturation() {
        let kernel = TrustedKernel::bootstrap().expect("the first bootstrap");
        for shape in ["layers", "chains", "islands"] {
            for (pattern, change) in [("hot", "theory"), ("uniform", "evidence")] {
                let spec = [shape, "256", "8", pattern, change, "3"].map(String::from);
                audit(&kernel, &Workload::new(&kernel, &spec), 256);
            }
        }
    }
}
