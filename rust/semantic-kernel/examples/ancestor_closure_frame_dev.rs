use logistream_semantic_kernel::ancestor_closure_v1::{derive_body, Parent};
#[cfg(not(test))]
use std::io::{self, Read, Write};
type Active = std::collections::BTreeMap<i64, (String, String)>;

const REQ: &[u8; 8] = b"LS99REQ1";
const RESP: &[u8; 9] = b"LS99BODY1";
const REQ_CAP: usize = 1300;
const BODY_CAP: usize = 28_000;

fn parse(input: &[u8]) -> Option<(Active, i64)> {
    let (header, payload) = input.split_at_checked(12)?;
    if &header[..8] != REQ {
        return None;
    }
    let declared = u32::from_be_bytes(header[8..].try_into().ok()?) as usize;
    if declared != payload.len() || declared > REQ_CAP {
        return None;
    }
    let text = std::str::from_utf8(payload.strip_suffix(b"\n")?).ok()?;
    let mut parts = text.split('|');
    let number = parts.next()?;
    let budget: i64 = number.parse().ok()?;
    if budget.to_string() != number {
        return None;
    }
    let mut active = Active::new();
    let mut previous = 0;
    for entry in parts {
        let mut cols = entry.split(':');
        let lexical = cols.next()?;
        let id: i64 = lexical.parse().ok()?;
        if !(previous < id && id <= 127 && id.to_string() == lexical) {
            return None;
        }
        let x = endpoint(cols.next()?)?;
        let y = endpoint(cols.next()?)?;
        if cols.next().is_some() {
            return None;
        }
        active.insert(id, (x, y));
        previous = id;
    }
    Some((active, budget))
}

fn endpoint(hex: &str) -> Option<String> {
    match hex.as_bytes() {
        &[b'6', n @ b'1'..=b'8'] => Some(((b'a' + n - b'1') as char).to_string()),
        _ => None,
    }
}

fn response(status: u8, bytes: &[u8]) -> Vec<u8> {
    assert!(bytes.len() <= BODY_CAP);
    let mut out = Vec::from(RESP.as_slice());
    out.push(status);
    out.extend_from_slice(&(bytes.len() as u32).to_be_bytes());
    out.extend_from_slice(bytes);
    out
}

fn evaluate(input: &[u8]) -> Vec<u8> {
    let Some((a, b)) = parse(input) else {
        return response(b'R', &[]);
    };
    let rows: Vec<_> = a
        .iter()
        .map(|(&id, (x, y))| Parent {
            raw_id: id,
            left: x,
            right: y,
        })
        .collect();
    match derive_body(&rows, b) {
        Ok(Some(body)) if body.len() <= BODY_CAP => response(b'B', &body),
        Ok(None) => response(b'U', &[]),
        _ => response(b'R', &[]),
    }
}

#[cfg(not(test))]
fn main() -> io::Result<()> {
    let mut request = Vec::new();
    io::stdin()
        .lock()
        .take((12 + REQ_CAP + 1) as u64)
        .read_to_end(&mut request)?;
    let frame = evaluate(&request);
    io::stdout().lock().write_all(&frame)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn req(b: &[u8]) -> Vec<u8> {
        [REQ.as_slice(), &(b.len() as u32).to_be_bytes(), b].concat()
    }
    #[test]
    fn distinct_body_unknown_and_rejected() {
        assert_eq!(
            evaluate(&req(b"-1\n")),
            response(b'B', br#"{"facts":[],"operator":"ancestor-closure-v1"}"#)
        );
        assert_eq!(evaluate(&req(b"0|1:61:62\n")), response(b'U', b""));
        assert_eq!(evaluate(&req(b"1|1:61:69\n")), response(b'R', b""));
    }
    #[test]
    fn rejects_noncanonical_or_corrupt_requests() {
        for s in [
            "",
            "1",
            "01\n",
            "-0\n",
            "+1\n",
            "9223372036854775808\n",
            "1|0:61:62\n",
            "1|128:61:62\n",
            "1|1:61:62|1:62:63\n",
            "1|2:61:62|1:62:63\n",
            "1|1:61:62:x\n",
            "1|1:61:62\n\n",
            "1|1:ff:62\n",
        ] {
            assert_eq!(evaluate(&req(s.as_bytes())), response(b'R', b""), "{s:?}");
        }
        assert_eq!(evaluate(&req(&[b'x'; REQ_CAP + 1])), response(b'R', b""));
        let mut req = req(b"1\n");
        req.push(b'\n');
        assert_eq!(evaluate(&req), response(b'R', b""));
        req[0] ^= 1;
        assert_eq!(evaluate(&req), response(b'R', b""));
    }
}
