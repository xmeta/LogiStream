"""Development-only bounded two-process age replay, not an authority service."""
from dataclasses import asdict, fields, replace
from datetime import date, datetime
from hashlib import sha256
import json
import sys

from logistream.core import gkr as g, gkr_month_age as m, gkr_replay as local
from logistream.core.gkr_clock import query_at_utc_v1

WIRE = "gkr-age-wire-dev/1"
MAX = 65536
CLASSES = {cls.__name__: cls for cls in (g.Rule, g.Fact, g.Retraction)}
DATE_FIELDS = {"known_at", "effective_from", "valid_from", "valid_to"}

def canonical(x):
    return json.dumps(x, ensure_ascii=True, separators=(",", ":"), sort_keys=True,
                      allow_nan=False).encode("ascii")

def parse(raw):
    if type(raw) is not bytes or len(raw) > MAX:
        raise ValueError("invalid frame size")
    obj = json.loads(raw)
    if canonical(obj) != raw:
        raise ValueError("noncanonical frame")
    return obj

def exact(obj, names):
    if type(obj) is not dict or obj.keys() != set(names.split()):
        raise ValueError("incorrect fields")
    return obj

def day(s):
    v = date.fromisoformat(s)
    if str(v) != s:
        raise ValueError("noncanonical date")
    return v

def instant(s):
    v = datetime.fromisoformat(s)
    if v.isoformat() != s:
        raise ValueError("noncanonical instant")
    return v

def encode(rows):
    ret = []
    for row in rows:
        d = asdict(row)
        for k in DATE_FIELDS & d.keys():
            if d[k] is not None:
                d[k] = d[k].isoformat()
        if type(row) is g.Fact and type(d["value"]) is date:
            d["value"] = d["value"].isoformat()
        ret.append([type(row).__name__, d])
    return ret

def restore(raw, digest, ends, selected):
    if sha256(raw).hexdigest() != digest:
        raise ValueError("archive mismatch")
    records = parse(raw)
    if type(records) is not list or not 1 <= len(records) <= 96:
        raise ValueError("invalid bounded archive")
    if (type(ends) is not list or not ends or any(type(n) is not int for n in ends)
            or ends != sorted(set(ends)) or ends[0] <= 0 or ends[-1] != len(records)
            or type(selected) is not int or selected not in ends):
        raise ValueError("invalid commit boundary")
    checked = g.Store()
    for tag, source in records:
        cls = CLASSES[tag]
        d = exact(source, " ".join(f.name for f in fields(cls))).copy()
        for k in DATE_FIELDS & d.keys():
            if d[k] is not None:
                d[k] = day(d[k])
        if cls is g.Fact:
            if d["attribute"] == "birth_date":
                d["value"] = day(d["value"])
            elif d["attribute"] == "birth_month":
                ym = d["value"]
                if type(ym) is not list or len(ym) != 2 or any(type(n) is not int for n in ym):
                    raise ValueError("invalid month")
                date(*ym, 1)
                d["value"] = tuple(ym)
            else:
                raise ValueError("unsupported fact")
            if d["kind"] != "BaseHistorical":
                raise ValueError("unsupported historical type")
        elif cls is g.Rule and (d["attribute"], d["function"]) != ("age", "completed_years"):
            raise ValueError("unsupported age rule")
        checked.append(cls(**d))
    if canonical(encode(checked.log)) != raw:
        raise ValueError("noncanonical archive")
    cut = g.Store()
    for row in checked.log[:selected]:
        cut.append(row)
    return cut

def derive(raw, scope):
    s = exact(scope, "digest ends selected entity valid_utc known_through clock tz calendar leap budget")
    c = exact(s["clock"], "version switch_utc before after")
    if type(c["version"]) is not str or not 1 <= len(c["version"]) <= 32 or not c["version"].isascii():
        raise ValueError("invalid clock version")
    if any(type(c[k]) is not int or abs(c[k]) > 840 for k in ("before", "after")):
        raise ValueError("invalid offsets")
    v, switch = instant(s["valid_utc"]), instant(c["switch_utc"])
    if switch.utcoffset() is None or switch.isoformat()[-6:] != "+00:00":
        raise ValueError("expected UTC switch")
    offset = c["after"] if v >= switch else c["before"]
    hours, minutes = divmod(abs(offset), 60)
    tz = f"UTC{'+' if offset >= 0 else '-'}{hours:02}:{minutes:02}"
    q = query_at_utc_v1(s["entity"], "age", valid_utc=v, known_through=day(s["known_through"]),
                        context=g.Context(tz, s["calendar"], s["leap"]))
    q = replace(q, context=g.Context(s["tz"], s["calendar"], s["leap"]))
    store = restore(raw, s["digest"], s["ends"], s["selected"])
    if type(s["budget"]) is not int or not 0 <= s["budget"] <= 10000:
        raise ValueError("invalid budget")
    item = m.bind_month_age_v1(store, local.pin(store), q, s["budget"])
    if item is None:
        raise ValueError("cannot bind")
    response = canonical({"wire": WIRE, "evaluator": m.VERSION, "scope": s,
                          "valid_day": q.t_valid.isoformat(), "precision": item.precision,
                          "result": asdict(item.result), "sources": encode(item.inputs)})
    if len(response) > MAX:
        raise ValueError("response frame too large")
    return response

def check(raw, scope, candidate):
    try:
        if type(candidate) is not bytes or len(candidate) > MAX:
            return None
        fresh = derive(raw, scope)
        return fresh if candidate == fresh else None
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError, AttributeError):
        return None

def main():
    # Explicit producer/consumer transport: expected scope from trusted caller,
    # source and claim on independent descriptors; never parse or adopt claim fields.
    if len(sys.argv) != 3:
        return 2
    try:
        fd = int(sys.argv[2])
        if fd < 3:
            return 2
        with open(fd, "rb", closefd=False) as pinned_source:
            raw = pinned_source.read(MAX + 1)
        result = check(raw, parse(sys.argv[1].encode("ascii")), sys.stdin.buffer.read(MAX + 1))
    except (ValueError, OSError, RecursionError):
        return 2
    if result is None:
        return 1
    sys.stdout.buffer.write(result)
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
