"""Check two archived experiment sections without executing any experiment."""
import argparse
import hashlib
import json
from decimal import Decimal, ROUND_HALF_EVEN
from pathlib import Path
from statistics import median

PINS = {
    "docs/LogiStream_Paper_v02_ja.md": "a79133a969f8e1928ab61ca099156b21e42951bb",
    "results/subspace_benchmark_results.json": "9ebc97c7c5b3790347be678a71d4001de14c9aab",
    "results/subspace_results.json": "7bea67d78cc0fc155d7712c972bba3723d9a1afb",
    "results/transition_benchmark_results.json": "5385a3aec941c295b5060bdd5e973c976e28078b",
    "results/transition_results.json": "dd5ef290db476f198b2413193689e921da5a3e3e"
}
SPEC = {"1205":[[1207,["0","2","0","0"]],[1208,["0","2","0","0"]],[1209,["0","2","0","0"]]],"1213":[[1215,["0","0"]],[1216,["0","0"]],[1217,["0","0"]],[1218,["0","0"]]],"1224":[[1226,["3","3","3","3"]],[1227,["3","3","3","3"]],[1228,["3","3","3","3"]],[1229,["3","3","3","3"]],[1230,["3","3","3","3"]]],"1236":[[1238,["3e","approx","3e"]],[1239,["6","3","4"]],[1240,["6","3","4"]],[1241,["6","3","4"]],[1242,["6","3","4"]],[1243,["6","3","4"]]],"1255":[[1257,["2","3","2"]],[1258,["2","3","0"]],[1259,["2","3","0"]],[1260,["2","3","0"]],[1261,["2","3","0"]],[1262,["2","3","0"]],[1263,["2","3","2"]],[1264,["2","3","0"]],[1265,["2","3","2"]],[1266,["0","0","0"]],[1267,["2","3","0"]],[1268,["2","3","0"]]],"1274":[[1276,["0","0","0","0"]],[1277,["0","0","0","0"]],[1278,["0","0","0","0"]],[1279,["0","0","0","0"]],[1280,["0","0","0","0"]],[1281,["0","0","0","0"]]],"1285":[[1287,["6","6","6"]],[1288,["6","6","6"]]],"1294":[[1296,["3","3","0"]],[1297,["3","3","2"]],[1298,["3","3","2"]],[1299,["3","3","2"]],[1300,["3","3","2"]],[1301,["3","3","0"]],[1302,["3","3","2"]],[1303,["3","3","2"]],[1304,["3","3","2"]],[1305,["3","3","2"]],[1306,["3","3","2"]],[1307,["3","3","2"]],[1308,["3","3","2"]],[1309,["3","3","0"]],[1310,["3","3","2"]],[1311,["3","3","0"]],[1312,["3","3","2"]]],"1318":[[1320,["3","3","3","3","3"]],[1321,["3","3","3","3","3"]],[1322,["3","3","3","3","3"]],[1323,["3","3","3","3","3"]],[1324,["3","3","3","3","3"]]]}
LABELS = {"1207":["先頭1/8"],"1208":["全体"],"1209":["末尾1/8"],"1215":["密遷移木"],"1216":["共有基底遷移木"],"1217":["通常チェックポイント"],"1218":["共有基底チェックポイント"],"1226":["全再生"],"1227":["通常チェックポイント"],"1228":["共有基底チェックポイント"],"1229":["密遷移木"],"1230":["共有基底遷移木"],"1238":["0"],"1239":["0.001"],"1240":["0.01"],"1241":["0.1"],"1242":["0.5"],"1243":["1"],"1257":["安定","局所木 cap8"],"1258":["安定","局所木 cap16"],"1259":["安定","葉のみ cap16"],"1260":["移動","局所木 cap16"],"1261":["移動","局所木 cap32"],"1262":["移動","葉のみ cap16"],"1263":["拡大","局所木 cap16"],"1264":["拡大","局所木 cap32"],"1265":["拡大","葉のみ cap16"],"1266":["全次元","局所木 cap16"],"1267":["全次元","局所木 cap32"],"1268":["全条件","密木"],"1276":["安定"],"1277":["移動"],"1278":["拡大"],"1279":["雑音"],"1280":["全次元"],"1281":["合計"],"1287":["雑音"],"1288":["全次元"],"1296":["安定","全再生"],"1297":["安定","チェックポイント"],"1298":["安定","密木"],"1299":["安定","局所木 cap16"],"1300":["安定","葉のみ cap16"],"1301":["移動","全再生"],"1302":["移動","チェックポイント"],"1303":["移動","密木"],"1304":["移動","局所木 cap16"],"1305":["移動","葉のみ cap16"],"1306":["拡大","密木"],"1307":["拡大","局所木 cap32"],"1308":["拡大","葉のみ cap16"],"1309":["全次元","全再生"],"1310":["全次元","密木"],"1311":["全次元","局所木 cap16"],"1312":["全次元","局所木 cap32"],"1320":["安定"],"1321":["移動"],"1322":["拡大"],"1323":["雑音"],"1324":["全次元"]}
BANDS = ("early", "uniform", "late")
KINDS = ("stable", "shift", "rank_change", "noise", "full")
WAYS = ("fixed_safe", "local8_safe", "local16_safe", "adaptive")
TREE = (("stable","cap8"),("stable","cap16"),("stable","leaves16"),
        ("shift","cap16"),("shift","cap32"),("shift","leaves16"),
        ("rank_change","cap16"),("rank_change","cap32"),("rank_change","leaves16"),
        ("full","cap16"),("full","cap32"),(None,"dense"))
BENCH = tuple((k,m) for k in KINDS[:2] for m in ("replay","cp","dense","local16","leaf16")) + tuple(
        ("rank_change",m) for m in ("dense","local32","leaf16")) + tuple(
        ("full",m) for m in ("replay","dense","local16","local32"))


def need(value, why):
    if not value:
        raise ValueError(why)


def pinned(root, p):
    b = (root / p).read_bytes()
    need(hashlib.sha1(f"blob {len(b)}\0".encode()+b).hexdigest() == PINS[p], p+" blob")
    return b.decode("utf-8")


def unique(xs, keys, count):
    need(len(xs) == count and len({tuple(x[k] for k in keys) for x in xs}) == count,
         "archive key/count "+str(keys))


def select(xs, count, **match):
    found = [x for x in xs if all(x[k] == v for k,v in match.items())]
    need(len(found) == count, "subset denominator "+str(match))
    return found


def mean(xs):
    return sum(map(Decimal,xs))/len(xs)


def col(xs, name):
    return [x[name] for x in xs]


def flat(xs, name, length):
    need(all(len(x[name])==length for x in xs), "observations per seed "+name)
    return [v for x in xs for v in x[name]]


def render(v, fmt):
    v = Decimal(v)
    if fmt == "approx":
        need(v != 0 and abs(v) < Decimal("0.0005"), "near-zero annotation")
        return "約0"
    if fmt.endswith("e"):
        m,ex = format(v,f".{fmt[:-1]}e").lower().split("e")
        return f"{m}e{int(ex)}"
    return format(v.quantize(Decimal(1).scaleb(-int(fmt)), rounding=ROUND_HALF_EVEN), "f")


TRANSITION_METHODS = ("replay","checkpoint","reduced_checkpoint","dense_tree","subspace_tree")


def build_median(rows, method):
    all_edits = select(rows,180,method=method)
    seed_values = []
    for seed in range(3200,3205):
        copies = select(all_edits,36,seed=seed)
        observed = set(col(copies,"build_ms"))
        need(len(observed)==1, f"build_ms copies disagree: {method} seed {seed}")
        seed_values.append(observed.pop())
    return median(seed_values)


def rebuild(t,b,u,v):
    need(len(t["edits"])==len({tuple(sorted(x.items(), key=lambda kv:kv[0])).__repr__()
                              for x in t["edits"]})==360, "transition edit duplicate/count")
    for seed in range(3100,3110):
        for band in BANDS:
            select(t["edits"],12,seed=seed,band=band)
    unique(t["approx"],("seed","noise"),60)
    need(len(b["rows"])==len({tuple(sorted(x.items())) for x in b["rows"]})==900,
         "transition benchmark duplicate/count")
    for seed in range(3200,3205):
        for method in TRANSITION_METHODS:
            for band in BANDS:
                select(b["rows"],12,seed=seed,method=method,band=band)
    unique(u["tree"],("seed","kind","edit","method"),2400)
    unique(u["bounds"],("seed","kind","method","block"),5600)
    unique(v["tree"],("seed","kind","method"),140)
    unique(v["router"],("seed","kind","method"),125)
    out = {k:[] for k in SPEC}
    for k in BANDS:
        g=select(t["edits"],120,band=k)
        N,B=t["config"]["N"],t["config"]["B"]
        need(all(x["checkpoint_replay"]==N-(x["index"]//B)*B for x in g),
             "checkpoint replay must include the edited block suffix")
        out["1205"].append([t["config"]["N"],*(mean(col(g,p)) for p in
                           ("checkpoint_replay","tree_leaf_events","tree_combines"))])
    for m in ("dense","subspace","checkpoint","reduced_checkpoint"):
        p=t["payload"]; n,d=t["config"]["N"],t["config"]["D"]
        out["1213"].append([p[m],p["shared_events"]+(p["reduced_keys"]-n*d*8 if
                            m=="reduced_checkpoint" else 0)])
    for m in TRANSITION_METHODS:
        g=select(b["rows"],180,method=m)
        out["1224"].append([build_median(b["rows"],m),*(median(col(select(g,60,band=k),"ms")) for k in BANDS)])
    for noise in map(Decimal,("0",".001",".01",".1",".5","1")):
        g=select(t["approx"],10,noise=noise)
        out["1236"].append([mean(col(g,"error")),100*mean(col(g,"relative_error")),mean(col(g,"bound"))])
    for k,m in TREE:
        g=select(u["tree"],120,kind=k,method=m) if k else select(u["tree"],480,method=m)
        out["1255"].append([mean(col(g,"payload"))/1024,mean(col(g,"visits")),mean(col(g,"raw"))])
    for k in KINDS:
        out["1274"].append([sum(x["rank"] is not None for x in select(u["bounds"],160,kind=k,method=m))
                           for m in WAYS])
    out["1274"].append([sum(x) for x in zip(*out["1274"])])
    for k in ("noise","full"):
        g=select(u["bounds"],10,kind=k,method="local8",block=0)
        out["1285"].append([mean(col(g,p)) for p in ("input_bound","bound","error")])
    for k,m in BENCH:
        g=select(v["tree"],5,kind=k,method=m)
        out["1294"].append([median(col(g,"build_ms")),median(flat(g,"latencies_ms",24)),
                            mean(flat(g,"payload",24))/1024])
    for k in KINDS:
        out["1318"].append([median(flat(select(v["router"],5,kind=k,method=m),"latencies_ms",16))
                           for m in ("replay",*WAYS)])
    adaptive=select(u["bounds"],800,method="adaptive")
    return out, [max(col(adaptive,k)) for k in ("error","bound")]


def compare(lines, tables):
    coords=[]
    for header, entries in SPEC.items():
        need(len(tables[header])==len(entries), "row count "+header)
        def cells(n):
            l=lines[n-1]
            need(l.startswith("|") and l.endswith("|"),f"table row L{n}")
            return [s.strip() for s in l.split("|")[1:-1]]
        width=len(cells(int(header)))
        for (n,form), data in zip(entries,tables[header]):
            row=cells(n)
            need(len(row)==width and len(data)==len(form), f"column count L{n}")
            need(row[:len(LABELS[str(n)])]==LABELS[str(n)], f"row key L{n}")
            for i,(fmt,v) in enumerate(zip(form,data),width-len(form)+1):
                want=render(v,fmt)
                if n==1281:
                    want+="/800"
                shown=row[i-1].replace(",","")
                need(shown==want,f"L{n}/C{i}: archive {want}, paper {shown}")
                coords.append((n,i,want))
    return coords


def audit(root):
    read=lambda n: json.loads(pinned(root,"results/"+n+".json"),parse_float=Decimal)
    t,b,u,v = map(read,("transition_results","transition_benchmark_results",
                        "subspace_results","subspace_benchmark_results"))
    data,maxima=rebuild(t,b,u,v)
    return compare(pinned(root,"docs/LogiStream_Paper_v02_ja.md").splitlines(),data),maxima


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    args=parser.parse_args()
    try:
        cells,maxima=audit(args.root)
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as err:
        parser.exit(1,f"audit: {err}\n")
    for n,c,v in cells:
        print(f"L{n}/C{c} {v}")
    print(f"matched {len(cells)} cells across {len(SPEC)} tables")
    print("L1283 outside tables: rounding unknown; archived maxima",*maxima)


if __name__=="__main__":
    main()
