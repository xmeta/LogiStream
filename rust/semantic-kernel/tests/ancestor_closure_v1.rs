use logistream_semantic_kernel::ancestor_closure_v1::{derive_body, Parent, Reject};

const FIXTURE: &str = include_str!("fixtures/ancestor_closure_v1.tsv");

fn vectors() -> impl Iterator<Item = (&'static str, Vec<Parent<'static>>, i64, &'static [u8])> {
    FIXTURE.lines().filter(|s| !s.starts_with('#')).map(|line| {
        let fields: Vec<_> = line.split('\t').collect();
        assert_eq!(fields.len(), 4);
        let active = fields[1]
            .split(';')
            .filter(|s| !s.is_empty())
            .map(|spec| {
                let f: Vec<_> = spec.split(':').collect();
                assert_eq!(f.len(), 3);
                Parent {
                    raw_id: f[0].parse().unwrap(),
                    left: f[1],
                    right: f[2],
                }
            })
            .collect();
        (
            fields[0],
            active,
            fields[2].parse().unwrap(),
            fields[3].as_bytes(),
        )
    })
}

#[test]
fn agrees_with_pinned_ordered_support_body_bytes_and_budget() {
    assert_eq!(vectors().count(), 8);
    let mut checked = 0;
    for (scenario, active, threshold, bytes) in vectors() {
        let mut budgets = vec![
            i64::MIN,
            -1,
            0,
            threshold.saturating_sub(1),
            threshold,
            threshold + 1,
            i64::MAX,
        ];
        budgets.sort_unstable();
        budgets.dedup();
        for budget in budgets {
            let expected = if active.is_empty() || budget >= threshold {
                Some(bytes)
            } else {
                None
            };
            assert_eq!(
                derive_body(&active, budget).unwrap().as_deref(),
                expected,
                "{scenario} @ {budget}"
            );
            checked += 1;
        }
    }
    assert_eq!(checked, 53);
}

#[test]
fn projection_rejects_unordered_out_of_range_duplicate_or_malformed() {
    let p = Parent {
        raw_id: 1,
        left: "a",
        right: "h",
    };
    let two = Parent { raw_id: 2, ..p };
    for refs in [
        vec![two, p],
        vec![p, p],
        vec![Parent { raw_id: 0, ..p }],
        vec![Parent { raw_id: 128, ..p }],
        vec![Parent {
            raw_id: i64::MAX,
            ..p
        }],
        vec![p; 128],
    ] {
        assert_eq!(derive_body(&refs, -1), Err(Reject::Admitted));
    }
    for row in [
        Parent { left: "i", ..p },
        Parent { left: "", ..p },
        Parent { right: "aa", ..p },
        Parent { left: "é", ..p },
        Parent { right: "\0", ..p },
    ] {
        assert_eq!(derive_body(&[row], -1), Err(Reject::Atom));
    }
}

#[test]
fn pinned_maximum_ledger_history_has_sixty_four_admissions_up_to_127() {
    let (_, data, t, expected) = vectors().find(|v| v.0 == "events-128").unwrap();
    assert_eq!(data.len(), 64);
    assert_eq!(data.first().unwrap().raw_id, 1);
    assert_eq!(data.last().unwrap().raw_id, 127);
    assert_eq!(t, 4096);
    assert_eq!(derive_body(&data, t - 1), Ok(None));
    assert_eq!(derive_body(&data, t).unwrap().as_deref(), Some(expected));
}
