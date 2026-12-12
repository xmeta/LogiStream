//! Versioned finite typed rule lowering. Ground snapshots are the verifier's trust input.
use super::{charge, valid_token, Atom, Predicate, Rule};
use std::collections::{BTreeMap, BTreeSet};

pub const IR_VERSION: &str = "typed-ground-v1";

#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub enum Sort {
    Entity,
    Person,
    Object,
}

pub type Domain = BTreeMap<String, Sort>;
pub type Schema = BTreeMap<Predicate, [Sort; 2]>;

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Term {
    Constant(String),
    Variable(usize),
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Pattern {
    pub predicate: Predicate,
    pub args: [Term; 2],
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Template {
    pub source_id: u64,
    pub variables: Vec<Sort>,
    pub head: Pattern,
    pub body: Vec<Pattern>,
}

#[derive(Clone, Copy, Debug)]
pub struct GroundLimits {
    pub fuel: usize,
    pub rules: usize,
}

#[derive(Debug, Eq, PartialEq)]
pub enum GroundError {
    Invalid,
    Exhausted,
}

#[derive(Debug, Eq, PartialEq)]
pub struct Grounded {
    pub rules: Vec<Rule>,
    /// One source ID and ordered variable substitution per ground rule.
    pub origins: Vec<(u64, Vec<String>)>,
}

fn spend(fuel: &mut usize) -> Result<(), GroundError> {
    if charge(fuel) {
        Ok(())
    } else {
        Err(GroundError::Exhausted)
    }
}

fn check_pattern(
    pattern: &Pattern,
    schema: &Schema,
    domain: &Domain,
    variables: &[Sort],
    used: &mut BTreeSet<usize>,
    fuel: &mut usize,
) -> Result<(), GroundError> {
    spend(fuel)?;
    let signature = schema.get(&pattern.predicate).ok_or(GroundError::Invalid)?;
    for (term, sort) in pattern.args.iter().zip(signature) {
        spend(fuel)?;
        match term {
            Term::Constant(c) if domain.get(c) == Some(sort) => {}
            Term::Variable(i) if variables.get(*i) == Some(sort) => {
                used.insert(*i);
            }
            _ => return Err(GroundError::Invalid),
        }
    }
    Ok(())
}

fn instantiate(pattern: &Pattern, bindings: &[String]) -> Result<Atom, GroundError> {
    let resolve = |term: &Term| match term {
        Term::Constant(c) => c.clone(),
        Term::Variable(i) => bindings[*i].clone(),
    };
    Atom::new(
        pattern.predicate,
        &resolve(&pattern.args[0]),
        &resolve(&pattern.args[1]),
    )
    .map_err(|_| GroundError::Invalid)
}

/// Strict, exact sorts (no subtyping); range-restricted positive rules.
/// Exhaustion returns no partial result. Fuel bounds counted operations only.
pub fn ground(
    schema: &Schema,
    domain: &Domain,
    templates: &[Template],
    limits: GroundLimits,
) -> Result<Grounded, GroundError> {
    let mut fuel = limits.fuel;
    let mut by_sort: BTreeMap<Sort, Vec<&String>> = BTreeMap::new();
    for (constant, sort) in domain {
        spend(&mut fuel)?;
        if !valid_token(constant) {
            return Err(GroundError::Invalid);
        }
        by_sort.entry(*sort).or_default().push(constant);
    }
    let mut ids = BTreeSet::new();
    let mut result = Grounded {
        rules: Vec::new(),
        origins: Vec::new(),
    };
    for template in templates {
        spend(&mut fuel)?;
        if !ids.insert(template.source_id) || template.body.is_empty() {
            return Err(GroundError::Invalid);
        }
        let mut head_vars = BTreeSet::new();
        let mut body_vars = BTreeSet::new();
        check_pattern(
            &template.head,
            schema,
            domain,
            &template.variables,
            &mut head_vars,
            &mut fuel,
        )?;
        for pattern in &template.body {
            check_pattern(
                pattern,
                schema,
                domain,
                &template.variables,
                &mut body_vars,
                &mut fuel,
            )?;
        }
        if !head_vars.is_subset(&body_vars) || body_vars.len() != template.variables.len() {
            return Err(GroundError::Invalid);
        }
        let mut choices = Vec::new();
        for sort in &template.variables {
            spend(&mut fuel)?;
            choices.push(by_sort.get(sort).map_or(&[][..], Vec::as_slice));
        }
        if choices.iter().any(|c| c.is_empty()) {
            continue;
        }
        let mut positions = vec![0; choices.len()];
        loop {
            spend(&mut fuel)?;
            if result.rules.len() >= limits.rules {
                return Err(GroundError::Exhausted);
            }
            let mut bindings = Vec::new();
            for (choice, index) in choices.iter().zip(&positions) {
                spend(&mut fuel)?;
                bindings.push((*choice[*index]).clone());
            }
            let head = instantiate(&template.head, &bindings)?;
            let mut body = Vec::new();
            for pattern in &template.body {
                spend(&mut fuel)?;
                body.push(instantiate(pattern, &bindings)?);
            }
            result
                .rules
                .push(Rule::new(head, body).map_err(|_| GroundError::Invalid)?);
            result.origins.push((template.source_id, bindings));
            let mut advanced = false;
            for (position, choice) in positions.iter_mut().zip(&choices).rev() {
                spend(&mut fuel)?;
                *position += 1;
                if *position < choice.len() {
                    advanced = true;
                    break;
                }
                *position = 0;
            }
            if !advanced {
                break;
            }
        }
    }
    Ok(result)
}

/// Check a ground fact against the same declared schema and domain before use.
pub fn fact(
    schema: &Schema,
    domain: &Domain,
    predicate: Predicate,
    x: &str,
    y: &str,
) -> Result<Atom, GroundError> {
    let signature = schema.get(&predicate).ok_or(GroundError::Invalid)?;
    if domain.get(x) != Some(&signature[0]) || domain.get(y) != Some(&signature[1]) {
        return Err(GroundError::Invalid);
    }
    Atom::new(predicate, x, y).map_err(|_| GroundError::Invalid)
}

mod checked;
pub use checked::{
    check_lowering, decode_typed, encode_typed, Admission, TypedKnowledge, TypedProof,
    TypedRevisionError,
};
