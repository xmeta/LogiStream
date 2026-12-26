# Selector private candidate: guarded early mismatch only

## Status and frozen identities
- PM card: private separate candidate, not r5 rewrite, not release, not promotion, no GitHub writes or CI.
- Latest verified main at start: 8b6563569619293e07e4c111ed198d2b5f88cc09; tree 8765f996986ed7848253e296682696124f4ab231. All six existing/native module Git blobs equal frozen source pins, candidate-selector paths absent from main. Open #523 (36 paths) and #525 (5) change neither these six files nor selector path. No intervention.
- Read-only original draft note recovered and reconstructed exact old two-file text from its unified diff; old/source and test equal frozen values. Original note SHA-256 2d325eca27679d9a31457d0bafe157c0380d1a00037195574acb066c86311acd, 44741 bytes. Old source 963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165, Git blob 3cf4aec557ccef44792a4fce63c4dfe983bcc872, 5636 bytes. Original tests 81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847, Git blob fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e, 20623 bytes. Neither old draft nor r5 source/test changed.
- New private source SHA-256 0dec9caeac0ad2c9339711d639934bf7a89c3465e79dc92bcaf117f0b056b6bc; Git blob 55eb827ac82d448fb3c93ed680b5e508b5b62b76; 6373 bytes. The only text difference lies in `_same_key`: independently verified byte equality of prefix/suffix and AST equality excluding that function. Original test source remains identical. New candidate exists only as separate source text in this private note and payload. No existing repository/core/adapter/CI/index or r5 files touched.

## Implementation and verification boundaries
Both operands must have exact tuple type and exactly seven entries. Validate each pair's exact field types immediately before that pair's safe comparison. Exact built-in str or None by safe equality, exact native enums and bool by identity. True requires all seven pairs. False on earlier mismatch may skip later fields entirely; even malformed later fields cannot produce a true answer or foreign equality/hash/str/repr/indexing. Containing scope labels are only trusted-caller guards, not authentication; no ACL/evidence import/persistence/authorization changes. `_exact_key`, `_key_shape`, selector step including actual native recheck and fallback remaining cap, receipt clearing, routes, metadata and decision semantics are byte-identical. Native cap is logical tick budget, not physical workload cost.

## Executed result
Actual fixed six Python modules from source in memory; Python 3.12.16, isolated `-I -S -B`, no file writes/pycache/dependency installs/network from process; dedicated authorized Dot Cloud only. Existing six tests run unchanged against each selector: 6/6 old, 6/6 new; no skip. Actual 72 fixed requests across A/B/C and whole/cone/suspended through each old/new selector; direct native, unconditional recheck, old selector, new selector compare full status/reason/binding/proof/cut; both selectors also actual native trace order/calls/cap/mode, all result fields including operation costs, preserved receipt and key state exactly equal. 66 decided, 6 UNKNOWN, no evidence for UNKNOWN. Row digest 30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930, exact previous fixture digest. Direct ticks 22371; unconditional and both selectors 15806. Unconditional rechecks 57, both selectors 24; full evaluate calls 48 each; no new logical savings. No status/quality/route/call/used/cap discrepancy.
- 111 direct comparator cases: {"exact":1,"distinct":14,"foreign_each_side":14,"different_then_later_foreign":42,"shape_right":7,"shape_left":7,"spoof_left":10,"spoof_right":10,"optional_none_same":2,"optional_none_distinct":4}.
- 207 paired actual-step cases including setup (87) and explicit poison/scope/budget/fallback/receipt failures: {"setup":87,"poison_prior_key":21,"poison_current_input":21,"poison_outer":12,"scope":12,"bad_cap":9,"initial_budget":9,"recheck_budget":9,"corrupt_receipt":18,"fallback_boundary":6,"normal_after_faults":3}. All old/new exact; no hostile method invocations. Old and new fixture state clearing and exact fallback residual cap enforced.
- 42 earlier-distinct/later-poison pairs instrumented: later fields never validated by new comparator, comparison stopped at first difference. No arbitrary callback.
- Structural (separate AST instrumentation, no timing) counts: counted field-validity predicates, not machine operations. Fixed hand-listed first distinct slot visits A=[7,7,7,7,7,7,7], B=[1,3,1,1,3,1,1], C=[7,3,5,3,4] per mode. For all nine cells old/new actual counts match expectations. Each valid current key still invokes original full shape validation.
- Per-mode A: full shape calls 22→8, total field-validity predicates 154→154, value comparisons 49→49; B 22→8, 154→78, 11→11; C 18→8, 126→100, 22→22. Combined 186→72 shape calls (−114), field predicates 1302→996 (−306), comparands 246→246, same-key calls 57→57. Extra pairs maintain exact type checks. Optional None-or-str counts as a field predicate, not a count of primitive type opcodes. No claim that Python physical time is proportional. A has identical number of field validations and compare count; new expression shape may be slower. First profile diagnostics are not reused as physical evidence for candidate.
- All instrumented cells' output/route trace checked pairwise. Original six tests were not modified; new standalone functional harness is not CI.
- Recorded stdout test durations not benchmark results. Physical remeasurement, CPU/RSS/wall and p95: NOT_RUN. No speedup/quality guarantee on general input, production adoption, version promotion, or authorization claim. Direct remains default. Prior fixed three-arm study remains NO-GO for unconditional/general selector adoption. Recommend independent functional review first; only if authorized and direction useful, pre-fix same 9-cell/3-arm repeated independent physical protocol including all failure/quality/CPU/p95/RSS non-inferiority gates. If mandatory non-inferiority fails, stop repeated micro refinements.

## Reproduction
Fixed inputs from `functional-author-payload.json` (exact concatenated JSON bytes). The six source paths and pins are included in its payload, also listed below. Execute exact runner in memory with the payload JSON as single argument and interpreter `python3 -I -S -B -c <runner> <payload>`. Exact runner SHA-256 b8955ff881f69881b5752135d61d0613fa042a8e940011f4793dfac4595cc5a7, 17572 bytes incl terminal newline; exact payload SHA-256 d65a58e1fec50258b9dbf486c00da7938fd24458a510f902899ceafca867ac47. Exact combined captured stdout/stderr in `functional-author-stdout.txt` SHA-256 6436ee28c31c07a9f508a104f1acbb2f3f13ae8c9c63667bb1fa05977adb070b with terminal newline, exit 0. Independent reviewers may rerun functional checks under matching authorized isolated conditions; no physical experiment authorized by this note.

- reproduction/horn_budget_solver.py — Git blob db5908e663d9007e5a39425be1e3450a5a4ef9c5; SHA-256 3b69f4adf9923dfcaf89a8bd00e77d9bf45ce2bed9f453fadefb247d7bee1eb2
- logistream/core/_horn_original_evidence.py — Git blob 2755ab3b8cf2a865fb274454dcb4cc490d4a8faf; SHA-256 570e4eb8f4b52d9d45d13fa73475c691283026b635d2c5072e44039b844de17f
- logistream/core/semantic_core.py — Git blob 48374f835b3554c767af78c69c5a308b1169def4; SHA-256 19cb4f2a078a84d2dbacc74ae37c6d84866e434fbec4cf1a91a884ea755274fa
- reproduction/horn_original_check.py — Git blob 45c85dedc6c1507ff0f8a42437195303d973bac5; SHA-256 08720c1e474b94b6da2bf4418e611c2987ce3b85a0620b57eb87cc999619d1ab
- reproduction/horn_indexed_original_dev.py — Git blob 52b2a4b7d63134c49483c363b2335d8c88f7d0b1; SHA-256 9aa7353f8a44fb42d2d6465f8849a8ce28588a0a6e449eb51aef185aa76a072e
- reproduction/cellxgene_sex_profile_dev.py — Git blob b949e18c7a07187b7cb0ae1bb79a411fccfdd220; SHA-256 602596184bd4eb11913fc6fc377830e07e224acfa3d20c590b5e71a966b1a2b4

## Exact replacement diff boundary
Old function body:
```python
def _same_key(left, right):
    # Enum members and completeness are checked by identity; all other
    # members are exact built-in str or None. No arbitrary comparison/hash.
    return (_key_shape(left) and _key_shape(right)
            and left[0] == right[0] and left[1] == right[1]
            and left[2] == right[2] and left[3] is right[3]
            and left[4] == right[4] and left[5] is right[5]
            and left[6] is right[6])
```
New function body:
```python
def _same_key(left, right):
    # Validate each pair before comparing it; exact built-in strings or None
    # only, and enum/bool members by identity. A mismatch never touches later
    # fields, while a match must validate all seven pairs.
    if (type(left) is not tuple or type(right) is not tuple
            or len(left) != 7 or len(right) != 7):
        return False
    return (
        (type(left[0]) is str and type(right[0]) is str and left[0] == right[0])
        and (type(left[1]) is str and type(right[1]) is str and left[1] == right[1])
        and ((left[2] is None or type(left[2]) is str)
             and (right[2] is None or type(right[2]) is str) and left[2] == right[2])
        and (type(left[3]) is native.Presence and type(right[3]) is native.Presence
             and left[3] is right[3])
        and ((left[4] is None or type(left[4]) is str)
             and (right[4] is None or type(right[4]) is str) and left[4] == right[4])
        and (type(left[5]) is native.Availability and type(right[5]) is native.Availability
             and left[5] is right[5])
        and (type(left[6]) is bool and type(right[6]) is bool and left[6] is right[6])
    )
```

## Complete private candidate source

```python
"""Opt-in selector for the existing, finite CELLxGENE recheck experiment.

One instance is confined to one trusted caller's stream label, principal label
and mode. Labels are only scope guards, not authentication or production
authorization; the existing profile has no ACL. There is no receipt import,
shared cache, persistent state, or external evidence ingestion API. An exact
input comparison only selects whether to attempt the native recheck. It never
establishes an answer, validity, authorization, or historic receipt custody.

Budget counts the native adapter's logical search/check ticks only. Python
comparison, dispatch, binding/preparation and physical CPU/RSS/wall costs are
not measured by these counters.
"""
from dataclasses import dataclass

from reproduction import cellxgene_sex_profile_dev as native


def _exact_key(case):
    """Capture only immutable, exactly typed input values; do not compare case.

    No arbitrary equality, hashing, conversion, or display representation.
    The seven fields are the fixed native FieldInput contract. Unsupported or
    incomplete inputs still go through native evaluate, which defines scope.
    """
    if type(case) is not native.FieldInput:
        return None
    key = (case.schema, case.tissue, case.organism, case.presence, case.value,
           case.availability, case.profile_complete)
    return key if _key_shape(key) else None


def _key_shape(key):
    # Guard even internal keys before indexing/comparing arbitrary objects.
    return (type(key) is tuple and len(key) == 7
            and type(key[0]) is str and type(key[1]) is str
            and (key[2] is None or type(key[2]) is str)
            and type(key[3]) is native.Presence
            and (key[4] is None or type(key[4]) is str)
            and type(key[5]) is native.Availability and type(key[6]) is bool)


def _same_key(left, right):
    # Validate each pair before comparing it; exact built-in strings or None
    # only, and enum/bool members by identity. A mismatch never touches later
    # fields, while a match must validate all seven pairs.
    if (type(left) is not tuple or type(right) is not tuple
            or len(left) != 7 or len(right) != 7):
        return False
    return (
        (type(left[0]) is str and type(right[0]) is str and left[0] == right[0])
        and (type(left[1]) is str and type(right[1]) is str and left[1] == right[1])
        and ((left[2] is None or type(left[2]) is str)
             and (right[2] is None or type(right[2]) is str) and left[2] == right[2])
        and (type(left[3]) is native.Presence and type(right[3]) is native.Presence
             and left[3] is right[3])
        and ((left[4] is None or type(left[4]) is str)
             and (right[4] is None or type(right[4]) is str) and left[4] == right[4])
        and (type(left[5]) is native.Availability and type(right[5]) is native.Availability
             and left[5] is right[5])
        and (type(left[6]) is bool and type(right[6]) is bool and left[6] is right[6])
    )


@dataclass(frozen=True)
class Selection:
    decision: native.Decision
    # INITIAL, UNMATCHED, RECHECKED, FALLBACK, or OUTSIDE_STREAM.
    route: str
    recheck_calls: int = 0
    recheck_ticks: int = 0
    full_calls: int = 0
    full_ticks: int = 0
    recheck_reason: str | None = None

    @property
    def used(self):
        """Combined actual logical ticks, not only the final Decision's used."""
        return self.recheck_ticks + self.full_ticks


class RecheckSelector:
    """Serial trusted-caller experiment; not safe for concurrent use/mutation."""

    def __init__(self, *, stream, principal, mode="whole"):
        if (type(stream) is not str or not stream
                or type(principal) is not str or not principal):
            raise ValueError("nonempty exact stream and principal labels required")
        if type(mode) is not str or mode not in native.MODES:
            raise ValueError("unknown mode")
        self._stream, self._principal, self._mode = stream, principal, mode
        self._key = None
        self._receipt = None

    def step(self, case, cap, *, stream, principal):
        """Only this instance's immediately preceding decided result is eligible.

        Scope mismatch abstains without dispatch. Any unsuccessful step loses
        the old state. An exact match still calls native.recheck on the actual
        receipt. A failed check yields only a new native evaluate with the
        remaining cap. The final native Decision (including its own reason and
        operation cost) is returned unchanged, together with total cost/counts.
        """
        previous, receipt = self._key, self._receipt
        # Clear before any failure/exception; never keep earlier state on
        # UNKNOWN. There is no publicly supplied receipt to restore.
        self._key = self._receipt = None
        if type(cap) is not int or cap < 0:
            raise ValueError("nonnegative integer work budget required")
        if (type(stream) is not str or type(principal) is not str
                or stream != self._stream or principal != self._principal):
            return Selection(native.Decision("UNKNOWN", "outside selector stream",
                                             0), "OUTSIDE_STREAM")

        key = _exact_key(case)
        if receipt is not None and _same_key(previous, key):
            checked = native.recheck(case, receipt, cap)
            if checked.status == "UNKNOWN":
                decision = native.evaluate(case, cap - checked.used, mode=self._mode)
                result = Selection(decision, "FALLBACK", recheck_calls=1,
                                   recheck_ticks=checked.used, full_calls=1,
                                   full_ticks=decision.used, recheck_reason=checked.reason)
            else:
                result = Selection(checked, "RECHECKED", recheck_calls=1,
                                   recheck_ticks=checked.used)
        else:
            decision = native.evaluate(case, cap, mode=self._mode)
            result = Selection(decision, "INITIAL" if receipt is None else "UNMATCHED",
                               full_calls=1, full_ticks=decision.used)

        if result.decision.status in ("ALLOW", "DENY") and key is not None:
            self._key = key
            self._receipt = result.decision
        return result
```

## Complete executed functional harness

```python
import ast,collections,dataclasses,enum,hashlib,json,sys,types,unittest
from unittest.mock import patch
from dataclasses import replace
assert sys.dont_write_bytecode and sys.flags.isolated and sys.flags.no_site
payload=json.loads(sys.argv[1])
for package in ("reproduction","logistream","logistream.core","tests"):
    m=types.ModuleType(package);m.__path__=[];m.__package__=package;sys.modules[package]=m
    if "." in package:
        parent,child=package.rsplit(".",1);setattr(sys.modules[parent],child,m)
def digest(source):
    raw=source.encode()
    return dict(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),
                blob=hashlib.sha1(("blob "+str(len(raw))+"\0").encode("ascii")+raw).hexdigest())
def module(name,source,tree=None):
    parent,child=name.rsplit(".",1)
    m=types.ModuleType(name);m.__package__=parent;m.__file__="<memory:"+name+">"
    sys.modules[name]=m;setattr(sys.modules[parent],child,m)
    exec(compile(source if tree is None else tree,m.__file__,"exec"),m.__dict__)
    return m
pins=[]
for item in payload["sources"]:
    d=digest(item["source"])
    assert (d["sha256"],d["blob"])==(item["sha256"],item["blob"]),item["path"]
    module(item["path"][:-3].replace("/","."),item["source"])
    pins.append(dict(path=item["path"],**d))
old_text,new_text,test_text=payload["old"],payload["new"],payload["tests"]
old_d,new_d,test_d=map(digest,(old_text,new_text,test_text))
assert old_d["sha256"]=="963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165"
assert test_d["sha256"]=="81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847"
# Verify byte identity outside exactly one function, and AST elsewhere.
split=lambda text:(text[:text.index("def _same_key(")],text[text.index("\n\n@dataclass",text.index("def _same_key(")):])
assert split(old_text)==split(new_text)
def noncomparison_tree(source):
    tree=ast.parse(source)
    tree.body=[n for n in tree.body if not (isinstance(n,ast.FunctionDef) and n.name=="_same_key")]
    return ast.dump(tree)
assert noncomparison_tree(old_text)==noncomparison_tree(new_text)

p=sys.modules["reproduction.cellxgene_sex_profile_dev"]
old=module("reproduction.cellxgene_recheck_selector_dev",old_text)
new=module("reproduction.cellxgene_recheck_selector_early_private",new_text)
t=module("tests.test_cellxgene_recheck_selector_dev",test_text)
suite_counts={}
for name,selector in (("old",old),("new",new)):
    t.selector=selector
    result=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromModule(t))
    assert result.wasSuccessful() and result.testsRun==6 and not result.skipped
    suite_counts[name]=result.testsRun
t.selector=old
plan=payload["plan"]
assert {k:list(v) for k,v in t.SEQUENCES.items()}==plan["sequences"]
assert list(t.MODES)==plan["modes"] and t.CAP==plan["cap"]==4096
for name,(c,label,rule,facts) in t.CASES.items():
    expected=plan["cases"][name]
    assert [c.schema,c.tissue,c.organism,c.presence.name,c.value,c.availability.name,c.profile_complete]==expected["input"]
    assert (label,rule,sorted(facts))==(expected["expect"],expected["positive_rule"],expected["facts"])

def fresh(s,mode):
    return s.RecheckSelector(stream=t.STREAM,principal=t.PRINCIPAL,mode=mode)
def snapshot(r):
    return (r.decision,r.route,r.recheck_calls,r.recheck_ticks,r.full_calls,r.full_ticks,r.recheck_reason,r.used)
actual_eval=p.evaluate;actual_recheck=p.recheck
def traced_step(r,case,cap,stream=t.STREAM,principal=t.PRINCIPAL):
    trace=[]
    def full(c,b,*,mode="whole"):
        assert c is case
        d=actual_eval(c,b,mode=mode)
        trace.append(("evaluate",b,mode,d))
        return d
    def recheck(c,receipt,b):
        assert c is case
        d=actual_recheck(c,receipt,b)
        trace.append(("recheck",b,d))
        return d
    with patch.object(p,"evaluate",full),patch.object(p,"recheck",recheck):
        try:
            result=r.step(case,cap,stream=stream,principal=principal)
        except (TypeError,ValueError) as exc:
            return ("EXCEPTION",type(exc).__name__,str(exc)),trace
    assert result.recheck_calls==sum(x[0]=="recheck" for x in trace)
    assert result.full_calls==sum(x[0]=="evaluate" for x in trace)
    assert result.used==sum(x[-1].used for x in trace) <= cap
    assert all(x[-1].used<=x[1] for x in trace)
    if result.decision.status=="UNKNOWN":
        assert result.decision.allow is result.decision.deny is None
        assert r._key is r._receipt is None
    if result.route=="FALLBACK":
        assert len(trace)==2 and trace[0][0]=="recheck" and trace[1][0]=="evaluate"
        assert trace[1][1]==cap-trace[0][-1].used
    return snapshot(result),trace
def equal_step(pair,case,cap=t.CAP,stream=t.STREAM,principal=t.PRINCIPAL):
    a,at=traced_step(pair[0],case,cap,stream,principal)
    b,bt=traced_step(pair[1],case,cap,stream,principal)
    assert a==b and at==bt
    # Only valid retained keys/actual native immutable Decision, never compare a poison.
    assert pair[0]._key==pair[1]._key and pair[0]._receipt==pair[1]._receipt
    return a,at
rows=[]; cells=[]
for series,names in t.SEQUENCES.items():
    for mode in t.MODES:
        pair=(fresh(old,mode),fresh(new,mode));prev=None;counts=collections.Counter()
        for i,name in enumerate(names,1):
            c=t.CASES[name][0]
            direct=actual_eval(c,t.CAP,mode=mode)
            unconditional,ut,retry,fb,rt,it,ft=t.unconditional(c,prev,mode,t.CAP)
            res,tr=equal_step(pair,c)
            d,route,rcc,rct,fc,ftc,rr,used=res
            assert t.quality(direct)==t.quality(unconditional)==t.quality(d)
            assert used==ut and route==t.EXPECTED_ROUTES[series][i-1]
            counts.update(requests=1,decided=int(d.status!="UNKNOWN"),unknown=int(d.status=="UNKNOWN"),
                          direct_ticks=direct.used,unconditional_ticks=ut,selector_ticks=used,
                          unconditional_rechecks=retry,unconditional_fallbacks=fb,
                          selector_rechecks=rcc,selector_full=fc)
            counts["route_"+route]+=1
            rows.append([series,mode,i,name,d.status,d.reason,hashlib.sha256(d.binding).hexdigest(),
                         direct.used,ut,used,route])
            prev=unconditional if unconditional.status!="UNKNOWN" else None
        assert (counts["unconditional_rechecks"],counts["unconditional_fallbacks"])==t.UNCONDITIONAL_COUNTS[series]
        cells.append(dict(series=series,mode=mode,**counts))
rows_sha=hashlib.sha256(json.dumps(rows,separators=(",",":")).encode()).hexdigest()
assert rows_sha=="30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930"
assert sum(x["requests"] for x in cells)==72
assert sum(x["decided"] for x in cells)==66 and sum(x["unknown"] for x in cells)==6

# Explicit hostile-key boundary: no foreign comparison, hashing, conversion or indexing.
hostile_calls=collections.Counter()
def prohibited(name):
    hostile_calls[name]+=1
    raise AssertionError("foreign "+name)
class Bomb:
    def __eq__(self,other): return prohibited("eq")
    def __ne__(self,other): return prohibited("ne")
    def __hash__(self): return prohibited("hash")
    def __str__(self): return prohibited("str")
    def __repr__(self): return prohibited("repr")
    def __bool__(self): return prohibited("bool")
    def __len__(self): return prohibited("len")
    def __getitem__(self,index): return prohibited("getitem")
    def __iter__(self): return prohibited("iter")
class FakeStr(str):
    __eq__=Bomb.__eq__;__ne__=Bomb.__ne__;__hash__=Bomb.__hash__
    __str__=Bomb.__str__;__repr__=Bomb.__repr__;__bool__=Bomb.__bool__
class FakeTuple(tuple):
    __eq__=Bomb.__eq__;__ne__=Bomb.__ne__;__hash__=Bomb.__hash__
    __str__=Bomb.__str__;__repr__=Bomb.__repr__;__bool__=Bomb.__bool__
    __len__=Bomb.__len__;__getitem__=Bomb.__getitem__;__iter__=Bomb.__iter__
class ForeignPresence(enum.Enum):
    PRESENT=p.Presence.PRESENT.value
class ForeignAvailability(enum.Enum):
    AVAILABLE=p.Availability.AVAILABLE.value
good=t.CASES["old_worm_female"][0]
key=old._exact_key(good)
assert key==new._exact_key(good)
different=(t.NEW,"cell line",t.HUMAN,p.Presence.ABSENT,"unknown",p.Availability.UNASSESSED,False)
def change(key,i,v):
    return key[:i]+(v,)+key[i+1:]
comparisons=collections.Counter()
def compare(a,b,expected,label):
    assert old._same_key(a,b) is new._same_key(a,b) is expected
    comparisons[label]+=1
compare(key,key,True,"exact")
for i in range(7):
    altered=change(key,i,different[i])
    compare(key,altered,False,"distinct")
    compare(altered,key,False,"distinct")
    for side in (0,1):
        bad=change(key,i,Bomb())
        both=[key,key];both[side]=bad
        compare(*both,False,"foreign_each_side")
        # Each possible early mismatch with a later poison, both orientations.
        for j in range(i+1,7):
            bad=change(altered,j,Bomb())
            both=[key,key];both[side]=bad
            compare(*both,False,"different_then_later_foreign")
for bad in (None,[],Bomb(),FakeTuple(key),(),key[:-1],key+(False,)):
    compare(key,bad,False,"shape_right")
    compare(bad,key,False,"shape_left")
for i,bad in ((0,FakeStr(t.OLD)),(1,FakeStr("tissue")),(2,FakeStr(t.WORM)),
              (3,ForeignPresence.PRESENT),(4,FakeStr(t.FEMALE)),
              (5,ForeignAvailability.AVAILABLE),(6,1),(6,0),(2,False),(4,False)):
    k=change(key,i,bad)
    compare(k,key,False,"spoof_left");compare(key,k,False,"spoof_right")
for i in (2,4):
    k=change(key,i,None)
    compare(k,k,True,"optional_none_same")
    compare(key,k,False,"optional_none_distinct");compare(k,key,False,"optional_none_distinct")
assert not hostile_calls
# Actual selector state injection and budget/receipt boundaries, not fabricated production auth.
boundaries=collections.Counter()
for mode in t.MODES:
    pair=(fresh(old,mode),fresh(new,mode))
    expected=actual_eval(good,t.CAP,mode=mode)
    other=actual_eval(t.CASES["new_worm_female"][0],t.CAP,mode=mode)
    full_need=expected.used;check_need=actual_recheck(good,expected,t.CAP).used
    def step(case=good,cap=t.CAP,stream=t.STREAM,principal=t.PRINCIPAL,tag="setup",route=None):
        res,_=equal_step(pair,case,cap,stream,principal)
        if route is not None:
            assert res[1]==route
        boundaries[tag]+=1
        return res
    def seed():
        step()
    for i in range(7):
        seed()
        for r in pair: r._key=change(key,i,Bomb())
        assert step(tag="poison_prior_key",route="UNMATCHED")[0].status=="ALLOW"
        # A current wrong type must not dispatch any recheck.
        r=step(replace(good,**{dataclasses.fields(good)[i].name:Bomb()}),
               tag="poison_current_input",route="UNMATCHED")
        assert r[0].status=="UNKNOWN" and r[2]==0 and r[4]==1
    for bad in (None,FakeTuple(key),Bomb(),key[:-1]):
        seed()
        for r in pair:r._key=bad
        step(tag="poison_outer",route="UNMATCHED")
    for scope in (("other",t.PRINCIPAL),(t.STREAM,"other"),(Bomb(),t.PRINCIPAL),(t.STREAM,FakeStr(t.PRINCIPAL))):
        seed()
        res=step(stream=scope[0],principal=scope[1],tag="scope",route="OUTSIDE_STREAM")
        assert res[0].status=="UNKNOWN" and res[-1]==0
    for cap in (True,-1,2.0):
        seed()
        res=step(cap=cap,tag="bad_cap")
        assert res[0]=="EXCEPTION" and res[1]=="ValueError"
    for cap in (0,full_need-1,full_need):
        for r in pair:r._key=r._receipt=None
        res=step(cap=cap,tag="initial_budget",route="INITIAL")
        assert (res[0].status=="ALLOW")== (cap==full_need)
    for cap in (0,check_need-1,check_need):
        seed();res=step(cap=cap,tag="recheck_budget")
        assert res[1]==("RECHECKED" if cap==check_need else "FALLBACK")
        assert (res[0].status=="ALLOW")== (cap==check_need)
    invalid=replace(expected,allow=replace(expected.allow,certificate=(5,)))
    wrong=replace(expected,binding=other.binding)
    for bad in (invalid,wrong,object()):
        for cap in (0,t.CAP):
            seed()
            for r in pair:r._receipt=bad
            res=step(cap=cap,tag="corrupt_receipt",route="FALLBACK")
            assert (res[0].status=="ALLOW")== (cap==t.CAP)
    bad_check=actual_recheck(good,invalid,t.CAP)
    required=bad_check.used+full_need
    for cap in (required-1,required):
        seed()
        for r in pair:r._receipt=invalid
        res=step(cap=cap,tag="fallback_boundary",route="FALLBACK")
        assert (res[0].status=="ALLOW")== (cap==required)
    assert step(tag="normal_after_faults")[0].status=="ALLOW"
assert not hostile_calls

# Separately AST-instrument both frozen functions, never use counters as physical costs.
# Each counted validation is one whole field predicate (optional None-or-type counts as one).
# A compare is one guarded comparison of the two slots, not a machine-level operation.
def instrument(source,variant):
    tree=ast.parse(source)
    shape=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_key_shape")
    same=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_same_key")
    def mark(expr,label,i):
        return ast.copy_location(ast.Call(ast.Name("_record",ast.Load()),[ast.Constant(label),ast.Constant(i),expr],[]),expr)
    def entry(f,label):
        f.body.insert(0,ast.Expr(ast.Call(ast.Name("_entry",ast.Load()),[ast.Constant(label)],[])))
    shape_ret=shape.body[-1].value
    assert isinstance(shape_ret,ast.BoolOp) and len(shape_ret.values)==9
    for i in range(7):shape_ret.values[i+2]=mark(shape_ret.values[i+2],"shape_field",i)
    entry(shape,"shape_calls")
    same_ret=same.body[-1].value
    assert isinstance(same_ret,ast.BoolOp)
    if variant=="old":
        assert len(same_ret.values)==9
        for i in range(7):same_ret.values[i+2]=mark(same_ret.values[i+2],"comparison",i)
    else:
        assert len(same_ret.values)==7
        for i,group in enumerate(same_ret.values):
            assert isinstance(group,ast.BoolOp) and len(group.values)==3
            for k,label in ((0,"paired_left"),(1,"paired_right"),(2,"comparison")):
                group.values[k]=mark(group.values[k],label,i)
    entry(same,"same_calls")
    ast.fix_missing_locations(tree)
    m=module("reproduction.instrumented_"+variant,source,tree)
    counts=collections.Counter()
    def rec(label,i,value):
        counts[label]+=1;counts[label+"_"+str(i)]+=1
        return value
    def ent(label):counts[label]+=1
    m._record=rec;m._entry=ent
    return m,counts
old_i,oc=instrument(old_text,"old");new_i,nc=instrument(new_text,"new")
# Hand-listed first distinct field positions (1-based) and eligible full matches = 7.
positions={"A_same_valid":[7]*7,"B_version_context_alternation":[1,3,1,1,3,1,1],
           "C_same_version_mixed":[7,3,5,3,4]}
struct=[]
for series,names in t.SEQUENCES.items():
    visit=positions[series]
    for mode in t.MODES:
        oc.clear();nc.clear()
        runners=(fresh(old_i,mode),fresh(new_i,mode))
        for i,name in enumerate(names):
            actual=equal_step(runners,t.CASES[name][0])
            # Uninstrumented comparison in separate fixed stream is already proved above.
            assert actual[0][1]==t.EXPECTED_ROUTES[series][i]
        assert oc["same_calls"]==nc["same_calls"]==len(visit)
        assert oc["shape_calls"]==8+2*len(visit) and nc["shape_calls"]==8
        assert oc["shape_field"]==7*(8+2*len(visit)) and nc["shape_field"]==56
        assert nc["paired_left"]==nc["paired_right"]==sum(visit)
        assert oc["comparison"]==nc["comparison"]==sum(visit)
        for i in range(7):
            expected_visits=sum(v>i for v in visit)
            assert oc["comparison_"+str(i)]==nc["comparison_"+str(i)]==expected_visits
            assert nc["paired_left_"+str(i)]==nc["paired_right_"+str(i)]==expected_visits
        struct.append(dict(series=series,mode=mode,old=dict(oc),new=dict(nc)))
# Distinct slot means trailing invalid left or right fields not even validated by new comparator.
early_checks=0
for first in range(6):
    for late in range(first+1,7):
        for side in (0,1):
            oc.clear();nc.clear()
            a,b=key,key
            if side==0:a=change(change(key,first,different[first]),late,Bomb())
            else:b=change(change(key,first,different[first]),late,Bomb())
            assert old_i._same_key(a,b) is new_i._same_key(a,b) is False
            assert nc["paired_left"]==nc["paired_right"]==nc["comparison"]==first+1
            assert nc["paired_left_"+str(late)]==nc["paired_right_"+str(late)]==0
            early_checks+=1
assert not hostile_calls
totals={v:{k:sum(s[v].get(k,0) for s in struct) for k in ("shape_calls","same_calls","shape_field","paired_left","paired_right","comparison")} for v in ("old","new")}
assert totals["old"]==dict(shape_calls=186,same_calls=57,shape_field=1302,paired_left=0,paired_right=0,comparison=246)
assert totals["new"]==dict(shape_calls=72,same_calls=57,shape_field=504,paired_left=246,paired_right=246,comparison=246)
print(json.dumps(dict(python=sys.version.split()[0],no_bytecode=sys.dont_write_bytecode,pins=pins,
                      identity=dict(old=old_d,new=new_d,test=test_d,only_function="_same_key"),
                      original_suite=suite_counts,rows_sha256=rows_sha,cells=cells,
                      comparison=dict(comparisons),boundaries=dict(boundaries),
                      hostile_calls=dict(hostile_calls),structural=struct,structural_totals=totals,
                      early_suffix_validation_checks=early_checks,physical="NOT_RUN"),
                 separators=(",",":")))
```

## Scope of raw result
The result JSON below is copied from captured stdout final line (formatting compact), including all per-cell structural counts. Exact combined raw output retained separately as above.

```json
{"python":"3.12.16","no_bytecode":true,"pins":[{"path":"reproduction/horn_budget_solver.py","bytes":11912,"sha256":"3b69f4adf9923dfcaf89a8bd00e77d9bf45ce2bed9f453fadefb247d7bee1eb2","blob":"db5908e663d9007e5a39425be1e3450a5a4ef9c5"},{"path":"logistream/core/_horn_original_evidence.py","bytes":1601,"sha256":"570e4eb8f4b52d9d45d13fa73475c691283026b635d2c5072e44039b844de17f","blob":"2755ab3b8cf2a865fb274454dcb4cc490d4a8faf"},{"path":"logistream/core/semantic_core.py","bytes":6138,"sha256":"19cb4f2a078a84d2dbacc74ae37c6d84866e434fbec4cf1a91a884ea755274fa","blob":"48374f835b3554c767af78c69c5a308b1169def4"},{"path":"reproduction/horn_original_check.py","bytes":1658,"sha256":"08720c1e474b94b6da2bf4418e611c2987ce3b85a0620b57eb87cc999619d1ab","blob":"45c85dedc6c1507ff0f8a42437195303d973bac5"},{"path":"reproduction/horn_indexed_original_dev.py","bytes":3303,"sha256":"9aa7353f8a44fb42d2d6465f8849a8ce28588a0a6e449eb51aef185aa76a072e","blob":"52b2a4b7d63134c49483c363b2335d8c88f7d0b1"},{"path":"reproduction/cellxgene_sex_profile_dev.py","bytes":11211,"sha256":"602596184bd4eb11913fc6fc377830e07e224acfa3d20c590b5e71a966b1a2b4","blob":"b949e18c7a07187b7cb0ae1bb79a411fccfdd220"}],"identity":{"old":{"bytes":5636,"sha256":"963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165","blob":"3cf4aec557ccef44792a4fce63c4dfe983bcc872"},"new":{"bytes":6373,"sha256":"0dec9caeac0ad2c9339711d639934bf7a89c3465e79dc92bcaf117f0b056b6bc","blob":"55eb827ac82d448fb3c93ed680b5e508b5b62b76"},"test":{"bytes":20623,"sha256":"81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847","blob":"fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e"},"only_function":"_same_key"},"original_suite":{"old":6,"new":6},"rows_sha256":"30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930","cells":[{"series":"A_same_valid","mode":"whole","requests":8,"decided":8,"unknown":0,"direct_ticks":2440,"unconditional_ticks":494,"selector_ticks":494,"unconditional_rechecks":7,"unconditional_fallbacks":0,"selector_rechecks":7,"selector_full":1,"route_INITIAL":1,"route_RECHECKED":7},{"series":"A_same_valid","mode":"cone","requests":8,"decided":8,"unknown":0,"direct_ticks":3160,"unconditional_ticks":584,"selector_ticks":584,"unconditional_rechecks":7,"unconditional_fallbacks":0,"selector_rechecks":7,"selector_full":1,"route_INITIAL":1,"route_RECHECKED":7},{"series":"A_same_valid","mode":"suspended","requests":8,"decided":8,"unknown":0,"direct_ticks":1576,"unconditional_ticks":386,"selector_ticks":386,"unconditional_rechecks":7,"unconditional_fallbacks":0,"selector_rechecks":7,"selector_full":1,"route_INITIAL":1,"route_RECHECKED":7},{"series":"B_version_context_alternation","mode":"whole","requests":8,"decided":8,"unknown":0,"direct_ticks":2552,"unconditional_ticks":2552,"selector_ticks":2552,"unconditional_rechecks":7,"unconditional_fallbacks":7,"selector_rechecks":0,"selector_full":8,"route_INITIAL":1,"route_UNMATCHED":7},{"series":"B_version_context_alternation","mode":"cone","requests":8,"decided":8,"unknown":0,"direct_ticks":3282,"unconditional_ticks":3282,"selector_ticks":3282,"unconditional_rechecks":7,"unconditional_fallbacks":7,"selector_rechecks":0,"selector_full":8,"route_INITIAL":1,"route_UNMATCHED":7},{"series":"B_version_context_alternation","mode":"suspended","requests":8,"decided":8,"unknown":0,"direct_ticks":1675,"unconditional_ticks":1675,"selector_ticks":1675,"unconditional_rechecks":7,"unconditional_fallbacks":7,"selector_rechecks":0,"selector_full":8,"route_INITIAL":1,"route_UNMATCHED":7},{"series":"C_same_version_mixed","mode":"whole","requests":8,"decided":6,"unknown":2,"direct_ticks":2585,"unconditional_ticks":2295,"selector_ticks":2295,"unconditional_rechecks":5,"unconditional_fallbacks":4,"selector_rechecks":1,"selector_full":7,"route_INITIAL":3,"route_RECHECKED":1,"route_UNMATCHED":4},{"series":"C_same_version_mixed","mode":"cone","requests":8,"decided":6,"unknown":2,"direct_ticks":3316,"unconditional_ticks":2934,"selector_ticks":2934,"unconditional_rechecks":5,"unconditional_fallbacks":4,"selector_rechecks":1,"selector_full":7,"route_INITIAL":3,"route_RECHECKED":1,"route_UNMATCHED":4},{"series":"C_same_version_mixed","mode":"suspended","requests":8,"decided":6,"unknown":2,"direct_ticks":1785,"unconditional_ticks":1604,"selector_ticks":1604,"unconditional_rechecks":5,"unconditional_fallbacks":4,"selector_rechecks":1,"selector_full":7,"route_INITIAL":3,"route_RECHECKED":1,"route_UNMATCHED":4}],"comparison":{"exact":1,"distinct":14,"foreign_each_side":14,"different_then_later_foreign":42,"shape_right":7,"shape_left":7,"spoof_left":10,"spoof_right":10,"optional_none_same":2,"optional_none_distinct":4},"boundaries":{"setup":87,"poison_prior_key":21,"poison_current_input":21,"poison_outer":12,"scope":12,"bad_cap":9,"initial_budget":9,"recheck_budget":9,"corrupt_receipt":18,"fallback_boundary":6,"normal_after_faults":3},"hostile_calls":{},"structural":[{"series":"A_same_valid","mode":"whole","old":{"shape_calls":22,"shape_field":154,"shape_field_0":22,"shape_field_1":22,"shape_field_2":22,"shape_field_3":22,"shape_field_4":22,"shape_field_5":22,"shape_field_6":22,"same_calls":7,"comparison":49,"comparison_0":7,"comparison_1":7,"comparison_2":7,"comparison_3":7,"comparison_4":7,"comparison_5":7,"comparison_6":7},"new":{"shape_calls":8,"shape_field":56,"shape_field_0":8,"shape_field_1":8,"shape_field_2":8,"shape_field_3":8,"shape_field_4":8,"shape_field_5":8,"shape_field_6":8,"same_calls":7,"paired_left":49,"paired_left_0":7,"paired_right":49,"paired_right_0":7,"comparison":49,"comparison_0":7,"paired_left_1":7,"paired_right_1":7,"comparison_1":7,"paired_left_2":7,"paired_right_2":7,"comparison_2":7,"paired_left_3":7,"paired_right_3":7,"comparison_3":7,"paired_left_4":7,"paired_right_4":7,"comparison_4":7,"paired_left_5":7,"paired_right_5":7,"comparison_5":7,"paired_left_6":7,"paired_right_6":7,"comparison_6":7}},{"series":"A_same_valid","mode":"cone","old":{"shape_calls":22,"shape_field":154,"shape_field_0":22,"shape_field_1":22,"shape_field_2":22,"shape_field_3":22,"shape_field_4":22,"shape_field_5":22,"shape_field_6":22,"same_calls":7,"comparison":49,"comparison_0":7,"comparison_1":7,"comparison_2":7,"comparison_3":7,"comparison_4":7,"comparison_5":7,"comparison_6":7},"new":{"shape_calls":8,"shape_field":56,"shape_field_0":8,"shape_field_1":8,"shape_field_2":8,"shape_field_3":8,"shape_field_4":8,"shape_field_5":8,"shape_field_6":8,"same_calls":7,"paired_left":49,"paired_left_0":7,"paired_right":49,"paired_right_0":7,"comparison":49,"comparison_0":7,"paired_left_1":7,"paired_right_1":7,"comparison_1":7,"paired_left_2":7,"paired_right_2":7,"comparison_2":7,"paired_left_3":7,"paired_right_3":7,"comparison_3":7,"paired_left_4":7,"paired_right_4":7,"comparison_4":7,"paired_left_5":7,"paired_right_5":7,"comparison_5":7,"paired_left_6":7,"paired_right_6":7,"comparison_6":7}},{"series":"A_same_valid","mode":"suspended","old":{"shape_calls":22,"shape_field":154,"shape_field_0":22,"shape_field_1":22,"shape_field_2":22,"shape_field_3":22,"shape_field_4":22,"shape_field_5":22,"shape_field_6":22,"same_calls":7,"comparison":49,"comparison_0":7,"comparison_1":7,"comparison_2":7,"comparison_3":7,"comparison_4":7,"comparison_5":7,"comparison_6":7},"new":{"shape_calls":8,"shape_field":56,"shape_field_0":8,"shape_field_1":8,"shape_field_2":8,"shape_field_3":8,"shape_field_4":8,"shape_field_5":8,"shape_field_6":8,"same_calls":7,"paired_left":49,"paired_left_0":7,"paired_right":49,"paired_right_0":7,"comparison":49,"comparison_0":7,"paired_left_1":7,"paired_right_1":7,"comparison_1":7,"paired_left_2":7,"paired_right_2":7,"comparison_2":7,"paired_left_3":7,"paired_right_3":7,"comparison_3":7,"paired_left_4":7,"paired_right_4":7,"comparison_4":7,"paired_left_5":7,"paired_right_5":7,"comparison_5":7,"paired_left_6":7,"paired_right_6":7,"comparison_6":7}},{"series":"B_version_context_alternation","mode":"whole","old":{"shape_calls":22,"shape_field":154,"shape_field_0":22,"shape_field_1":22,"shape_field_2":22,"shape_field_3":22,"shape_field_4":22,"shape_field_5":22,"shape_field_6":22,"same_calls":7,"comparison":11,"comparison_0":7,"comparison_1":2,"comparison_2":2},"new":{"shape_calls":8,"shape_field":56,"shape_field_0":8,"shape_field_1":8,"shape_field_2":8,"shape_field_3":8,"shape_field_4":8,"shape_field_5":8,"shape_field_6":8,"same_calls":7,"paired_left":11,"paired_left_0":7,"paired_right":11,"paired_right_0":7,"comparison":11,"comparison_0":7,"paired_left_1":2,"paired_right_1":2,"comparison_1":2,"paired_left_2":2,"paired_right_2":2,"comparison_2":2}},{"series":"B_version_context_alternation","mode":"cone","old":{"shape_calls":22,"shape_field":154,"shape_field_0":22,"shape_field_1":22,"shape_field_2":22,"shape_field_3":22,"shape_field_4":22,"shape_field_5":22,"shape_field_6":22,"same_calls":7,"comparison":11,"comparison_0":7,"comparison_1":2,"comparison_2":2},"new":{"shape_calls":8,"shape_field":56,"shape_field_0":8,"shape_field_1":8,"shape_field_2":8,"shape_field_3":8,"shape_field_4":8,"shape_field_5":8,"shape_field_6":8,"same_calls":7,"paired_left":11,"paired_left_0":7,"paired_right":11,"paired_right_0":7,"comparison":11,"comparison_0":7,"paired_left_1":2,"paired_right_1":2,"comparison_1":2,"paired_left_2":2,"paired_right_2":2,"comparison_2":2}},{"series":"B_version_context_alternation","mode":"suspended","old":{"shape_calls":22,"shape_field":154,"shape_field_0":22,"shape_field_1":22,"shape_field_2":22,"shape_field_3":22,"shape_field_4":22,"shape_field_5":22,"shape_field_6":22,"same_calls":7,"comparison":11,"comparison_0":7,"comparison_1":2,"comparison_2":2},"new":{"shape_calls":8,"shape_field":56,"shape_field_0":8,"shape_field_1":8,"shape_field_2":8,"shape_field_3":8,"shape_field_4":8,"shape_field_5":8,"shape_field_6":8,"same_calls":7,"paired_left":11,"paired_left_0":7,"paired_right":11,"paired_right_0":7,"comparison":11,"comparison_0":7,"paired_left_1":2,"paired_right_1":2,"comparison_1":2,"paired_left_2":2,"paired_right_2":2,"comparison_2":2}},{"series":"C_same_version_mixed","mode":"whole","old":{"shape_calls":18,"shape_field":126,"shape_field_0":18,"shape_field_1":18,"shape_field_2":18,"shape_field_3":18,"shape_field_4":18,"shape_field_5":18,"shape_field_6":18,"same_calls":5,"comparison":22,"comparison_0":5,"comparison_1":5,"comparison_2":5,"comparison_3":3,"comparison_4":2,"comparison_5":1,"comparison_6":1},"new":{"shape_calls":8,"shape_field":56,"shape_field_0":8,"shape_field_1":8,"shape_field_2":8,"shape_field_3":8,"shape_field_4":8,"shape_field_5":8,"shape_field_6":8,"same_calls":5,"paired_left":22,"paired_left_0":5,"paired_right":22,"paired_right_0":5,"comparison":22,"comparison_0":5,"paired_left_1":5,"paired_right_1":5,"comparison_1":5,"paired_left_2":5,"paired_right_2":5,"comparison_2":5,"paired_left_3":3,"paired_right_3":3,"comparison_3":3,"paired_left_4":2,"paired_right_4":2,"comparison_4":2,"paired_left_5":1,"paired_right_5":1,"comparison_5":1,"paired_left_6":1,"paired_right_6":1,"comparison_6":1}},{"series":"C_same_version_mixed","mode":"cone","old":{"shape_calls":18,"shape_field":126,"shape_field_0":18,"shape_field_1":18,"shape_field_2":18,"shape_field_3":18,"shape_field_4":18,"shape_field_5":18,"shape_field_6":18,"same_calls":5,"comparison":22,"comparison_0":5,"comparison_1":5,"comparison_2":5,"comparison_3":3,"comparison_4":2,"comparison_5":1,"comparison_6":1},"new":{"shape_calls":8,"shape_field":56,"shape_field_0":8,"shape_field_1":8,"shape_field_2":8,"shape_field_3":8,"shape_field_4":8,"shape_field_5":8,"shape_field_6":8,"same_calls":5,"paired_left":22,"paired_left_0":5,"paired_right":22,"paired_right_0":5,"comparison":22,"comparison_0":5,"paired_left_1":5,"paired_right_1":5,"comparison_1":5,"paired_left_2":5,"paired_right_2":5,"comparison_2":5,"paired_left_3":3,"paired_right_3":3,"comparison_3":3,"paired_left_4":2,"paired_right_4":2,"comparison_4":2,"paired_left_5":1,"paired_right_5":1,"comparison_5":1,"paired_left_6":1,"paired_right_6":1,"comparison_6":1}},{"series":"C_same_version_mixed","mode":"suspended","old":{"shape_calls":18,"shape_field":126,"shape_field_0":18,"shape_field_1":18,"shape_field_2":18,"shape_field_3":18,"shape_field_4":18,"shape_field_5":18,"shape_field_6":18,"same_calls":5,"comparison":22,"comparison_0":5,"comparison_1":5,"comparison_2":5,"comparison_3":3,"comparison_4":2,"comparison_5":1,"comparison_6":1},"new":{"shape_calls":8,"shape_field":56,"shape_field_0":8,"shape_field_1":8,"shape_field_2":8,"shape_field_3":8,"shape_field_4":8,"shape_field_5":8,"shape_field_6":8,"same_calls":5,"paired_left":22,"paired_left_0":5,"paired_right":22,"paired_right_0":5,"comparison":22,"comparison_0":5,"paired_left_1":5,"paired_right_1":5,"comparison_1":5,"paired_left_2":5,"paired_right_2":5,"comparison_2":5,"paired_left_3":3,"paired_right_3":3,"comparison_3":3,"paired_left_4":2,"paired_right_4":2,"comparison_4":2,"paired_left_5":1,"paired_right_5":1,"comparison_5":1,"paired_left_6":1,"paired_right_6":1,"comparison_6":1}}],"structural_totals":{"old":{"shape_calls":186,"same_calls":57,"shape_field":1302,"paired_left":0,"paired_right":0,"comparison":246},"new":{"shape_calls":72,"same_calls":57,"shape_field":504,"paired_left":246,"paired_right":246,"comparison":246}},"early_suffix_validation_checks":42,"physical":"NOT_RUN"}
```
