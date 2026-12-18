//! Pure body candidate for the finite Ledger ancestor-closure-v1 profile.
//! Not wired into Python authority, the kernel core, transport, or storage.
use std::collections::{BTreeMap, BTreeSet};
use std::io::Write;
type Active = BTreeMap<i64, (String, String)>;
type Facts = BTreeMap<(String, String), BTreeSet<i64>>;

// Inputs are already projected; preserve pinned Python pair iteration and first support.
fn closure(active: &Active, budget: i64) -> Option<Facts> {
    let mut facts = Facts::new();
    for (&id, edge) in active {
        facts
            .entry(edge.clone())
            .or_insert_with(|| BTreeSet::from([id]));
    }
    let mut remaining = budget;
    loop {
        let mut changed = false;
        let outer = facts.clone();
        for ((x, y), left) in outer {
            // Captured once per outer row, not once per pass.
            for ((yy, z), right) in facts.clone() {
                if remaining <= 0 {
                    return None;
                }
                remaining -= 1;
                if yy == y {
                    if let std::collections::btree_map::Entry::Vacant(v) =
                        facts.entry((x.clone(), z))
                    {
                        v.insert(left.union(&right).copied().collect());
                        changed = true;
                    }
                }
            }
        }
        if !changed {
            return Some(facts);
        }
    }
}

#[derive(Debug)]
struct Row<'a> {
    pub atom: [&'a str; 3],
    pub support: &'a [i64],
}

#[derive(Debug, PartialEq, Eq)]
pub enum Reject {
    Admitted,
    RowCount,
    Atom,
    RowOrder,
    Support,
}

fn ascending_ids(ids: &[i64]) -> bool {
    ids.len() <= 127
        && ids.iter().all(|id| (1..=127).contains(id))
        && ids.windows(2).all(|pair| pair[0] < pair[1])
}

fn endpoint(s: &str) -> Option<u8> {
    match s.as_bytes() {
        &[b @ b'a'..=b'h'] => Some(b),
        _ => None,
    }
}

/// Preserve exact row/support order; reject rather than sort or deduplicate.
/// This checks shape and admitted-reference membership, not logical derivation.
/// Budget/abstention, Python transport, hashing and snapshots are outside this API.
fn encode(admitted: &[i64], rows: &[Row<'_>]) -> Result<Vec<u8>, Reject> {
    if !ascending_ids(admitted) {
        return Err(Reject::Admitted);
    }
    if rows.len() > 64 {
        return Err(Reject::RowCount);
    }
    let mut out = Vec::from(&b"{\"facts\":["[..]);
    let mut prev = None;
    for (i, row) in rows.iter().enumerate() {
        let ["ancestor", x, y] = row.atom else {
            return Err(Reject::Atom);
        };
        let (Some(x), Some(y)) = (endpoint(x), endpoint(y)) else {
            return Err(Reject::Atom);
        };
        if prev.is_some_and(|p| p >= (x, y)) {
            return Err(Reject::RowOrder);
        }
        prev = Some((x, y));
        if row.support.is_empty()
            || !ascending_ids(row.support)
            || row
                .support
                .iter()
                .any(|id| admitted.binary_search(id).is_err())
        {
            return Err(Reject::Support);
        }
        if i > 0 {
            out.push(b',');
        }
        out.extend_from_slice(b"[[\"ancestor\",\"");
        out.push(x);
        out.extend_from_slice(b"\",\"");
        out.push(y);
        out.extend_from_slice(b"\"],[");
        for (j, id) in row.support.iter().enumerate() {
            if j > 0 {
                out.push(b',');
            }
            write!(&mut out, "{id}").expect("writing to Vec<u8> is infallible");
        }
        out.extend_from_slice(b"]]");
    }
    out.extend_from_slice(b"],\"operator\":\"ancestor-closure-v1\"}");
    Ok(out)
}

/// Parent fact projected from a trusted synthetic Ledger replay.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Parent<'a> {
    pub raw_id: i64,
    pub left: &'a str,
    pub right: &'a str,
}

/// Generate the canonical body for the fixed ancestor-closure-v1 profile.
///
/// IDs must be distinct, ascending, and in 1..=127; endpoints must be exactly
/// one of a..=h. This function does not validate a Ledger history or any
/// public Python budget type. `Ok(None)` means the ordered pair-comparison
/// budget was exceeded, not malformed data. An empty active set costs no
/// comparisons, even when the budget is negative.
pub fn derive_body(active: &[Parent<'_>], budget: i64) -> Result<Option<Vec<u8>>, Reject> {
    if active.len() > 127 {
        return Err(Reject::Admitted);
    }
    let admitted: Vec<_> = active.iter().map(|f| f.raw_id).collect();
    if !ascending_ids(&admitted) {
        return Err(Reject::Admitted);
    }
    let mut input = Active::new();
    for fact in active {
        if endpoint(fact.left).is_none() || endpoint(fact.right).is_none() {
            return Err(Reject::Atom);
        }
        input.insert(fact.raw_id, (fact.left.to_owned(), fact.right.to_owned()));
    }

    let Some(facts) = closure(&input, budget) else {
        return Ok(None);
    };
    // Do not reorder this output before validation or encoding.
    let supports: Vec<Vec<_>> = facts
        .values()
        .map(|ids| ids.iter().copied().collect())
        .collect();
    let rows: Vec<_> = facts
        .keys()
        .zip(supports.iter())
        .map(|((x, y), ids)| Row {
            atom: ["ancestor", x.as_str(), y.as_str()],
            support: ids,
        })
        .collect();
    encode(&admitted, &rows).map(Some)
}

#[cfg(test)]
mod tests {
    use super::{encode, Reject, Row};

    fn row<'a>(x: &'a str, y: &'a str, ids: &'a [i64]) -> Row<'a> {
        Row {
            atom: ["ancestor", x, y],
            support: ids,
        }
    }

    #[test]
    fn known_empty() {
        assert_eq!(
            encode(&[], &[]).unwrap(),
            br#"{"facts":[],"operator":"ancestor-closure-v1"}"#
        );
    }

    #[test]
    fn known_one_with_multiple_digits() {
        assert_eq!(
            encode(&[1, 9, 10, 99, 100, 127], &[row("a", "h", &[1, 10, 127])]).unwrap(),
            br#"{"facts":[[["ancestor","a","h"],[1,10,127]]],"operator":"ancestor-closure-v1"}"#
        );
    }

    #[test]
    fn rejects_unsorted_or_duplicate_rows_without_repair() {
        assert_eq!(
            encode(&[1, 2], &[row("b", "a", &[1]), row("a", "b", &[2])]),
            Err(Reject::RowOrder)
        );
        assert_eq!(
            encode(&[1, 2], &[row("a", "b", &[1]), row("a", "b", &[2])]),
            Err(Reject::RowOrder)
        );
    }

    #[test]
    fn rejects_wrong_predicate_or_endpoint_no_escaping_branch() {
        assert_eq!(
            encode(
                &[1],
                &[Row {
                    atom: ["parent", "a", "b"],
                    support: &[1]
                }]
            ),
            Err(Reject::Atom)
        );
        for invalid in ["", "aa", "z", "A", "é", "🙂", "\"", "\0", "a\n", "ⱥ"] {
            assert_eq!(encode(&[1], &[row(invalid, "b", &[1])]), Err(Reject::Atom));
            assert_eq!(encode(&[1], &[row("a", invalid, &[1])]), Err(Reject::Atom));
        }
    }

    #[test]
    fn rejects_missing_unordered_duplicate_or_nonadmitted_support() {
        for invalid in [
            &[][..],
            &[2, 1],
            &[1, 1],
            &[3],
            &[0],
            &[-1],
            &[128],
            &[i64::MAX],
            &[i64::MIN],
        ] {
            assert_eq!(
                encode(&[1, 2], &[row("a", "b", invalid)]),
                Err(Reject::Support)
            );
        }
        assert_eq!(
            encode(&[1], &[row("a", "b", &[1; 128])]),
            Err(Reject::Support)
        );
    }

    #[test]
    fn rejects_bad_admission_even_for_empty_payload() {
        for invalid in [
            &[2, 1][..],
            &[1, 1],
            &[0],
            &[-1],
            &[128],
            &[i64::MAX],
            &[i64::MIN],
            &[1; 128],
        ] {
            assert_eq!(encode(invalid, &[]), Err(Reject::Admitted));
        }
    }

    #[test]
    fn rejects_too_many_rows_before_content() {
        let rows: Vec<_> = (0..65).map(|_| row("a", "b", &[1])).collect();
        assert_eq!(encode(&[1], &rows), Err(Reject::RowCount));
    }

    #[test]
    fn no_usable_partial_bytes_on_error_after_valid_prefix() {
        assert_eq!(
            encode(&[1], &[row("a", "a", &[1]), row("h", "h", &[2])]),
            Err(Reject::Support)
        );
    }

    #[test]
    fn accepts_distinct_rows_that_share_same_support() {
        let bytes = encode(&[1], &[row("a", "a", &[1]), row("a", "b", &[1])]).unwrap();
        assert_eq!(&bytes, br#"{"facts":[[["ancestor","a","a"],[1]],[["ancestor","a","b"],[1]]],"operator":"ancestor-closure-v1"}"#);
    }
}
