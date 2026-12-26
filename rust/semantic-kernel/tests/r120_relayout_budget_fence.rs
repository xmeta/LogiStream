//! Private R10 fixture: abstract capacity and work, not a physical allocator.
#[derive(Clone, Copy)]
enum Route {
    Keep,
    Stream,
    Bulk,
}

#[derive(Debug, PartialEq, Eq)]
struct ResultRow {
    gate: &'static str,
    stage: &'static str,
    charged: u64,
    visible: &'static str,
    raw: &'static str,
    resident_after: u64,
    verified: bool,
}

fn envelope(route: Route, old: u64, fixed: u64, scratch: Option<u64>) -> Option<(u64, u64)> {
    let pinned = old.checked_add(fixed)?;
    let mut peak = pinned;
    let mut work = 0u64;
    if !matches!(route, Route::Keep) {
        let scratch = scratch?;
        let writes: &[(u64, u64)] = match route {
            Route::Stream => &[(1, 1), (2, 1), (3, 1), (4, 1), (5, 1)],
            Route::Bulk => &[(5, 3)],
            Route::Keep => unreachable!(),
        };
        for &(formed, charge) in writes {
            peak = peak.max(pinned.checked_add(formed)?.checked_add(scratch)?);
            work = work.checked_add(charge)?;
        }
        // Scratch is gone during the final check, but old and new coexist.
        peak = peak.max(pinned.checked_add(5)?);
    }
    Some((peak, work.checked_add(1)?))
}

fn run(
    route: Route,
    byte_cap: u64,
    work_cap: u64,
    scratch: Option<u64>,
    check_passes: bool,
) -> ResultRow {
    let mut r = ResultRow {
        gate: "UNKNOWN",
        stage: "NOT_STARTED",
        charged: 0,
        visible: "layout/0",
        raw: "source/v1",
        resident_after: 7,
        verified: false,
    };
    let Some((peak, work)) = envelope(route, 5, 2, scratch) else {
        return r;
    };
    if peak > byte_cap {
        r.gate = "REFUSE_BYTES";
        return r;
    }
    if work > work_cap {
        r.gate = "REFUSE_WORK";
        return r;
    }
    r.gate = "ADMIT";
    // Synthetic check observation arrives at the end; failure cannot refund work.
    r.charged = work;
    if !check_passes {
        r.stage = "ABORTED_AFTER_CHECK";
        return r;
    }
    r.verified = true;
    if matches!(route, Route::Keep) {
        r.stage = "NO_MIGRATION"
    } else {
        r.stage = "SYNTHETIC_COMMIT_AFTER_CHECK";
        r.visible = "layout/1";
    }
    r
}
#[test]
fn fixed_eight_hand_rows() {
    let rows = [
        (
            "same-steady-different-peak",
            13,
            6,
            Route::Bulk,
            Some(2),
            true,
            "REFUSE_BYTES",
            "NOT_STARTED",
            0,
            "layout/0",
        ),
        (
            "two-inclusive-limits",
            13,
            6,
            Route::Stream,
            Some(1),
            true,
            "ADMIT",
            "SYNTHETIC_COMMIT_AFTER_CHECK",
            6,
            "layout/1",
        ),
        (
            "work-minus-one",
            13,
            5,
            Route::Stream,
            Some(1),
            true,
            "REFUSE_WORK",
            "NOT_STARTED",
            0,
            "layout/0",
        ),
        (
            "bytes-minus-one",
            12,
            6,
            Route::Stream,
            Some(1),
            true,
            "REFUSE_BYTES",
            "NOT_STARTED",
            0,
            "layout/0",
        ),
        (
            "same-budget-strong-fixed-control",
            13,
            5,
            Route::Keep,
            Some(0),
            true,
            "ADMIT",
            "NO_MIGRATION",
            1,
            "layout/0",
        ),
        (
            "opposite-crossover",
            14,
            4,
            Route::Bulk,
            Some(2),
            true,
            "ADMIT",
            "SYNTHETIC_COMMIT_AFTER_CHECK",
            4,
            "layout/1",
        ),
        (
            "check-rejects",
            13,
            6,
            Route::Stream,
            Some(1),
            false,
            "ADMIT",
            "ABORTED_AFTER_CHECK",
            6,
            "layout/0",
        ),
        (
            "unbound-scratch",
            13,
            6,
            Route::Stream,
            None,
            true,
            "UNKNOWN",
            "NOT_STARTED",
            0,
            "layout/0",
        ),
    ];
    for (id, b, w, route, scratch, pass, gate, stage, charged, visible) in rows {
        let actual = run(route, b, w, scratch, pass);
        assert_eq!(
            (actual.gate, actual.stage, actual.charged, actual.visible),
            (gate, stage, charged, visible),
            "{id}"
        );
        assert_eq!(
            (actual.raw, actual.resident_after),
            ("source/v1", 7),
            "{id}"
        );
        assert_eq!(actual.verified, gate == "ADMIT" && pass, "{id}");
    }
}
#[test]
fn coexistence_envelope_and_overflow_fail_closed() {
    assert_eq!(envelope(Route::Stream, 5, 2, Some(1)), Some((13, 6)));
    assert_eq!(envelope(Route::Bulk, 5, 2, Some(2)), Some((14, 4)));
    assert_eq!(envelope(Route::Keep, 5, 2, None), Some((7, 1)));
    assert_eq!(envelope(Route::Stream, 5, 2, None), None);
    assert_eq!(envelope(Route::Stream, 5, 2, Some(u64::MAX)), None);
    assert_eq!(envelope(Route::Keep, u64::MAX, 1, None), None);
    assert_eq!(
        envelope(Route::Keep, u64::MAX, 0, None),
        Some((u64::MAX, 1))
    );
    let failed = run(Route::Stream, 13, 6, Some(1), false);
    assert_eq!(6 - failed.charged, 0);
    assert_eq!(failed.visible, "layout/0");
    assert!(!failed.verified);
}
