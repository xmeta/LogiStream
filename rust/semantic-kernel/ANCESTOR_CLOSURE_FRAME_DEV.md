# Offline ancestor-closure development frame

This example invokes the already present ancestor_closure_v1::derive_body without
changing the library or any normal Python/SQLite/CI path. Run the existing-target
test with `cargo test --locked --offline --test ancestor_closure_frame_dev`
(the default `cargo test --locked --offline` also discovers it)
from rust/semantic-kernel. The example accepts one request and emits one result.
It is not a service, a public product wire contract, or a verifier.

Input: LS99REQ1, big-endian u32 payload length, and a maximum 1300-byte ASCII
payload of a canonical signed i64 budget followed by zero or more |id:left:right
fields and exactly one LF. IDs must be strictly increasing in 1..127. Endpoints
are encoded as lowercase ASCII hex (61..68). The read takes at most one byte
beyond the maximum complete request; malformed/trailing data is rejected.

Output: LS99BODY1, B/U/R tag, big-endian u32 length, and up to 28000 body bytes.
B is generated candidate bytes, U is generation abstention, and R is framed
input/body rejection; U/R carry no body. Partial replies or nonzero exits are
not completed responses. The budget is an input to the pure function, not a
certificate. The receiver must not treat any status or body as authoritative.
Independent budget and semantic checks remain separate.

The program only performs fixed-profile offline dev I/O on standard streams.
The byte bounds do not limit elapsed time: reading can block before EOF and
writing can block under backpressure. Any test-only parent must bound capture
and supervise its direct child and refuse incomplete or unsuccessful output.
Neither host/descendant isolation nor time, memory, performance, production
integration, public Python APIs, SQLite, or deployment is covered.
