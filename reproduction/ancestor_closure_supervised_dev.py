"""Fixed development-only comparison; no authority or storage mutation."""
import os
from pathlib import Path
import selectors
import subprocess
import time

from logistream.core.snapshot_txn import OPERATOR, _canon, closure

OUT_MAX = 28_014
ACTIVE = ((1, "a", "b"), (3, "b", "c"))


def capture(executable, payload):
    """Read bounded bytes from a trusted POSIX direct child; no sandbox."""
    if os.name != "posix" or not 12 <= len(payload) <= 1312:
        return None
    args = (str(Path(executable).resolve()),)
    out = bytearray()
    sent = 0
    kill_requested = False
    status = "transport-error"
    try:
        p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    except OSError:
        return None
    try:
        deadline = time.monotonic() + 3.0
        with selectors.DefaultSelector() as poll:
            os.set_blocking(p.stdin.fileno(), False)
            os.set_blocking(p.stdout.fileno(), False)
            poll.register(p.stdin, selectors.EVENT_WRITE)
            poll.register(p.stdout, selectors.EVENT_READ)
            while poll.get_map():
                remain = deadline - time.monotonic()
                if remain <= 0:
                    raise TimeoutError
                events = poll.select(remain)
                if not events:
                    raise TimeoutError
                for key, _ in events:
                    if key.fileobj is p.stdin:
                        try:
                            sent += os.write(key.fd, payload[sent:])
                        except BlockingIOError:
                            continue
                        except BrokenPipeError:
                            pass
                        else:
                            if sent < len(payload):
                                continue
                        poll.unregister(p.stdin)
                        p.stdin.close()
                    else:
                        try:
                            data = os.read(key.fd, min(4096, OUT_MAX + 1 - len(out)))
                        except BlockingIOError:
                            continue
                        if not data:
                            poll.unregister(p.stdout)
                            p.stdout.close()
                            continue
                        out.extend(data)
                        if len(out) > OUT_MAX:
                            raise OverflowError
        rc = p.wait(timeout=max(0, deadline - time.monotonic()))
        if rc != 0:
            status = "nonzero"
        elif sent != len(payload):
            status = "input-incomplete"
        else:
            status = "captured"
    except (TimeoutError, subprocess.TimeoutExpired):
        status = "timeout"
    except OverflowError:
        status = "stream-oversize"
    except OSError:
        status = "transport-error"
    finally:
        for fp in (p.stdin, p.stdout):
            fp.close()
        if p.poll() is None:
            try:
                p.kill()
                kill_requested = True
            except OSError:
                pass
        try:
            rc = p.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            status, rc = "cleanup-unverified", None
    return bytes(out) if status == "captured" and rc == 0 else None


def allowed(projection, cap):
    """Trust-side logical cap only; no candidate body, supports, or claimed ticks."""
    if type(cap) is not int or not -(1<<63)<=cap<(1<<63) or type(projection) is not tuple or len(projection)>127:
        return None
    masks=[0]*8
    prev=0
    for row in projection:
        if (type(row) is not tuple or len(row)!=3 or type(row[0]) is not int
            or not prev<row[0]<=127 or any(type(c) is not str or len(c)!=1 or c not in "abcdefgh" for c in row[1:])):
            return None
        i,x,y=row
        prev=i
        masks[ord(x)-97] |= 1 << (ord(y)-97)
    work=0
    while True:
        outer=tuple(masks)
        for x, mask in enumerate(outer):
            for y in range(8):
                if not (mask & (1<<y)):
                    continue
                work+=sum(m.bit_count() for m in masks)
                if work>cap:
                    return False
                masks[x] |= masks[y]  # read the inner row once for this outer row
        if tuple(masks)==outer:
            return True


def compare(cap, *, enabled=False, executable=None):
    """Return a diagnostic label only; never choose values for SnapshotStore."""
    if enabled is not True:
        return "OFF"
    permitted = allowed(ACTIVE, cap)
    if permitted is not True:
        return "UNKNOWN"
    active = {i: ("parent", x, y) for i, x, y in ACTIVE}
    expected = closure(active, cap)
    if expected is None:
        return "UNKNOWN"
    text = "|".join([str(cap), *(f"{i}:{x.encode().hex()}:{y.encode().hex()}" for i,x,y in ACTIVE)])
    payload = (text + "\n").encode("ascii")
    if executable is None:
        return "UNKNOWN"
    frame = capture(executable, b"LS99REQ1" + len(payload).to_bytes(4, "big") + payload)
    body = _canon({"operator": OPERATOR, "facts": expected}).encode()
    wanted = b"LS99BODY1B" + len(body).to_bytes(4, "big") + body
    if frame is None or frame == b"LS99BODY1U" + bytes(4):
        return "UNKNOWN"
    return "MATCH" if frame == wanted else "MISMATCH"
