# Finite CELLxGENE receipt dispatch selector: private draft

Fixed source base: c2e66e2c528a73f243c54d7cd88c32712cffe788. The frozen r3 experiment uses f06caa62b418f3c6d280a46b4362709b1b485c9c. The six original modules at both commits were fetched read-only, matched each other and the pinned r3 plan's Git blob and SHA-256, then loaded in memory. No GitHub changes, no existing adapter/rules/source/CI/index changes, no #535 interference. This is a two-new-file development experiment, not a product integration or architecture promotion.

## Exact candidate identity

- reproduction/cellxgene_recheck_selector_dev.py: 5636 bytes, 122 LF-terminated lines; SHA-256 963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165; computed Git blob 3cf4aec557ccef44792a4fce63c4dfe983bcc872.
- tests/test_cellxgene_recheck_selector_dev.py: 20623 bytes, 394 LF-terminated lines; SHA-256 81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847; computed Git blob fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e.

The unified diff was reconstructed byte-for-byte to both source strings. Python 3.12.16 -I -S -B compiled and executed these exact draft sources and the fixed original six source blobs, in memory on the dedicated read-only Dot Cloud. No filesystem write, pycache, dependency installation or network operation during Python execution. unittest: 6/6 tests passed, 0 errors/failures/skips. No physical benchmark was run.

## Mechanism and scope

Capture a key only from exact FieldInput and seven exact-typed primitive/enum fields. All seven comparisons are explicit; enum and bool identity, str/None built-ins only. Check the shape of both keys before comparing, no foreign equality/hash/representation. This is an attempt selector, not acceptance: a matching input must run the existing native recheck on the immediately prior own decided receipt. On UNKNOWN recheck, execute the real evaluate with the remaining logical tick budget, preserve final native output/reason, report both operation costs. Unmatched/uncertain input uses evaluate. Final UNKNOWN or rejected scope clears prior state. An instance is serial and label-scoped to one trusted caller's stream/principal/mode; no receipt ingress, persistence, shared cache, authorization, ACL enforcement or authentication (labels are not identity proof). Deliberate private memory/class mutation is outside trust boundary; tests can inject a corrupted internal own receipt to verify actual fallback. Product and real-world external authorization are NOT_RUN.

## Measured finite functional/tick results

Exact r3 case/sequence/mode/cap fixture (72 requests; 3 modes; A/B/C 8 per mode; cap 4096 each). Direct, historical unconditional recheck, selector, all same original adapter: 72/72 same status, reason, binding, proof/cut (66 decided and 6 UNKNOWN per track; independent manual facts/closure and original-rule certificate assertions). Same cap bound. Negative tests: all seven fields, primitive spoofed equality/hash/str/subclass and invalid types, different version/context, immutable key capture, another stream/principal/instance, no receipt import, internally corrupted proof and old binding actual recheck/fallback, exact and necessary tick minus one for initial, recheck, and fallback; UNKNOWN clears evidence and prior receipt.

Totals: direct 22,371 logical ticks, unconditional recheck 15,806, selector 15,806. Thus no additional logical tick improvement from selector compared with unconditional recheck; the 6,565 tick difference versus direct is inherited recheck behavior. Dispatch count unconditional recheck 57 -> selector 24 (33 avoided; all were zero-metered binding refusals). Full eval dispatch remains 48. Each mode A recheck 7 -> 7; B 7 -> 0 (all seven changes); C 5 -> 1. C exact selector route list INITIAL, RECHECKED, UNMATCHED, UNMATCHED, UNMATCHED, INITIAL, UNMATCHED, INITIAL. No timing/CPU/RSS/p95/binding-preparation physical costs or product performance measured. Dispatch savings do not certify speedup or authorize a new LSA version.

Measured rows digest SHA-256 `30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930`. This is the author runner's canonical row summary digest, not a Git object or independent acceptance.

### Actual in-memory run receipt

```json
{
  "python": "3.12.16",
  "tests_run": 6,
  "failures": 0,
  "errors": 0,
  "skipped": 0,
  "source_checks": [
    {
      "path": "reproduction/horn_budget_solver.py",
      "sha256": "3b69f4adf9923dfcaf89a8bd00e77d9bf45ce2bed9f453fadefb247d7bee1eb2",
      "blob": "db5908e663d9007e5a39425be1e3450a5a4ef9c5",
      "bytes": 11912
    },
    {
      "path": "logistream/core/_horn_original_evidence.py",
      "sha256": "570e4eb8f4b52d9d45d13fa73475c691283026b635d2c5072e44039b844de17f",
      "blob": "2755ab3b8cf2a865fb274454dcb4cc490d4a8faf",
      "bytes": 1601
    },
    {
      "path": "logistream/core/semantic_core.py",
      "sha256": "19cb4f2a078a84d2dbacc74ae37c6d84866e434fbec4cf1a91a884ea755274fa",
      "blob": "48374f835b3554c767af78c69c5a308b1169def4",
      "bytes": 6138
    },
    {
      "path": "reproduction/horn_original_check.py",
      "sha256": "08720c1e474b94b6da2bf4418e611c2987ce3b85a0620b57eb87cc999619d1ab",
      "blob": "45c85dedc6c1507ff0f8a42437195303d973bac5",
      "bytes": 1658
    },
    {
      "path": "reproduction/horn_indexed_original_dev.py",
      "sha256": "9aa7353f8a44fb42d2d6465f8849a8ce28588a0a6e449eb51aef185aa76a072e",
      "blob": "52b2a4b7d63134c49483c363b2335d8c88f7d0b1",
      "bytes": 3303
    },
    {
      "path": "reproduction/cellxgene_sex_profile_dev.py",
      "sha256": "602596184bd4eb11913fc6fc377830e07e224acfa3d20c590b5e71a966b1a2b4",
      "blob": "b949e18c7a07187b7cb0ae1bb79a411fccfdd220",
      "bytes": 11211
    }
  ],
  "draft": [
    {
      "path": "reproduction/cellxgene_recheck_selector_dev.py",
      "sha256": "963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165",
      "blob": "3cf4aec557ccef44792a4fce63c4dfe983bcc872",
      "bytes": 5636
    },
    {
      "path": "tests/test_cellxgene_recheck_selector_dev.py",
      "sha256": "81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847",
      "blob": "fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e",
      "bytes": 20623
    }
  ],
  "summary": [
    {
      "series": "A_same_valid",
      "mode": "whole",
      "requests": 8,
      "decided": 8,
      "unknown": 0,
      "direct_ticks": 2440,
      "unconditional_ticks": 494,
      "selector_ticks": 494,
      "unconditional_rechecks": 7,
      "unconditional_fallbacks": 0,
      "unconditional_recheck_ticks": 189,
      "unconditional_initial_ticks": 305,
      "unconditional_fallback_ticks": 0,
      "selector_rechecks": 7,
      "selector_recheck_ticks": 189,
      "selector_full": 1,
      "selector_full_ticks": 305,
      "selector_route_INITIAL": 1,
      "selector_route_RECHECKED": 7
    },
    {
      "series": "A_same_valid",
      "mode": "cone",
      "requests": 8,
      "decided": 8,
      "unknown": 0,
      "direct_ticks": 3160,
      "unconditional_ticks": 584,
      "selector_ticks": 584,
      "unconditional_rechecks": 7,
      "unconditional_fallbacks": 0,
      "unconditional_recheck_ticks": 189,
      "unconditional_initial_ticks": 395,
      "unconditional_fallback_ticks": 0,
      "selector_rechecks": 7,
      "selector_recheck_ticks": 189,
      "selector_full": 1,
      "selector_full_ticks": 395,
      "selector_route_INITIAL": 1,
      "selector_route_RECHECKED": 7
    },
    {
      "series": "A_same_valid",
      "mode": "suspended",
      "requests": 8,
      "decided": 8,
      "unknown": 0,
      "direct_ticks": 1576,
      "unconditional_ticks": 386,
      "selector_ticks": 386,
      "unconditional_rechecks": 7,
      "unconditional_fallbacks": 0,
      "unconditional_recheck_ticks": 189,
      "unconditional_initial_ticks": 197,
      "unconditional_fallback_ticks": 0,
      "selector_rechecks": 7,
      "selector_recheck_ticks": 189,
      "selector_full": 1,
      "selector_full_ticks": 197,
      "selector_route_INITIAL": 1,
      "selector_route_RECHECKED": 7
    },
    {
      "series": "B_version_context_alternation",
      "mode": "whole",
      "requests": 8,
      "decided": 8,
      "unknown": 0,
      "direct_ticks": 2552,
      "unconditional_ticks": 2552,
      "selector_ticks": 2552,
      "unconditional_rechecks": 7,
      "unconditional_fallbacks": 7,
      "unconditional_recheck_ticks": 0,
      "unconditional_initial_ticks": 305,
      "unconditional_fallback_ticks": 2247,
      "selector_rechecks": 0,
      "selector_recheck_ticks": 0,
      "selector_full": 8,
      "selector_full_ticks": 2552,
      "selector_route_INITIAL": 1,
      "selector_route_UNMATCHED": 7
    },
    {
      "series": "B_version_context_alternation",
      "mode": "cone",
      "requests": 8,
      "decided": 8,
      "unknown": 0,
      "direct_ticks": 3282,
      "unconditional_ticks": 3282,
      "selector_ticks": 3282,
      "unconditional_rechecks": 7,
      "unconditional_fallbacks": 7,
      "unconditional_recheck_ticks": 0,
      "unconditional_initial_ticks": 395,
      "unconditional_fallback_ticks": 2887,
      "selector_rechecks": 0,
      "selector_recheck_ticks": 0,
      "selector_full": 8,
      "selector_full_ticks": 3282,
      "selector_route_INITIAL": 1,
      "selector_route_UNMATCHED": 7
    },
    {
      "series": "B_version_context_alternation",
      "mode": "suspended",
      "requests": 8,
      "decided": 8,
      "unknown": 0,
      "direct_ticks": 1675,
      "unconditional_ticks": 1675,
      "selector_ticks": 1675,
      "unconditional_rechecks": 7,
      "unconditional_fallbacks": 7,
      "unconditional_recheck_ticks": 0,
      "unconditional_initial_ticks": 197,
      "unconditional_fallback_ticks": 1478,
      "selector_rechecks": 0,
      "selector_recheck_ticks": 0,
      "selector_full": 8,
      "selector_full_ticks": 1675,
      "selector_route_INITIAL": 1,
      "selector_route_UNMATCHED": 7
    },
    {
      "series": "C_same_version_mixed",
      "mode": "whole",
      "requests": 8,
      "decided": 6,
      "unknown": 2,
      "direct_ticks": 2585,
      "unconditional_ticks": 2295,
      "selector_ticks": 2295,
      "unconditional_rechecks": 5,
      "unconditional_fallbacks": 4,
      "unconditional_recheck_ticks": 31,
      "unconditional_initial_ticks": 954,
      "unconditional_fallback_ticks": 1310,
      "selector_rechecks": 1,
      "selector_recheck_ticks": 31,
      "selector_full": 7,
      "selector_full_ticks": 2264,
      "selector_route_INITIAL": 3,
      "selector_route_RECHECKED": 1,
      "selector_route_UNMATCHED": 4
    },
    {
      "series": "C_same_version_mixed",
      "mode": "cone",
      "requests": 8,
      "decided": 6,
      "unknown": 2,
      "direct_ticks": 3316,
      "unconditional_ticks": 2934,
      "selector_ticks": 2934,
      "unconditional_rechecks": 5,
      "unconditional_fallbacks": 4,
      "unconditional_recheck_ticks": 31,
      "unconditional_initial_ticks": 1227,
      "unconditional_fallback_ticks": 1676,
      "selector_rechecks": 1,
      "selector_recheck_ticks": 31,
      "selector_full": 7,
      "selector_full_ticks": 2903,
      "selector_route_INITIAL": 3,
      "selector_route_RECHECKED": 1,
      "selector_route_UNMATCHED": 4
    },
    {
      "series": "C_same_version_mixed",
      "mode": "suspended",
      "requests": 8,
      "decided": 6,
      "unknown": 2,
      "direct_ticks": 1785,
      "unconditional_ticks": 1604,
      "selector_ticks": 1604,
      "unconditional_rechecks": 5,
      "unconditional_fallbacks": 4,
      "unconditional_recheck_ticks": 31,
      "unconditional_initial_ticks": 647,
      "unconditional_fallback_ticks": 926,
      "selector_rechecks": 1,
      "selector_recheck_ticks": 31,
      "selector_full": 7,
      "selector_full_ticks": 1573,
      "selector_route_INITIAL": 3,
      "selector_route_RECHECKED": 1,
      "selector_route_UNMATCHED": 4
    }
  ],
  "rows_sha256": "30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930"
}
```

## Reproduction

For the normal test once authorized in a checkout of the two new files: python -m unittest discover -s tests -p 'test_cellxgene_recheck_selector_dev.py'. The author in-memory runner below is separate private evidence, not a new repo file. Invoke Python -I -S -B -c with the runner and a single JSON argument containing:
- sources: ordered objects path, source, blob, sha256 from the raw fixed original six modules listed in the receipt (read and compare both fixed SHAs first).
- draft: path/source contents of the two complete new-file diffs below.
- plan: parsed research/architecture_versions/evidence/LSA-0-candidate-001-r3/plan.json at c2e66e2c...
- historical: the parsed same directory result.json's summaries at c2e66e2c...
The runner checks all six Git blob/SHA pins and independently matches the frozen plan inputs, labels, facts, and sequences. It runs unittest in memory and a small functional counter pass, not a physical benchmark. Read-only execution was authorized; the physical measurement team had already finished, and no physical timing was collected.

```python
import sys,json,hashlib,types,unittest,collections
assert sys.dont_write_bytecode
data=json.loads(sys.argv[1])
for package in ("reproduction","logistream","logistream.core","tests"):
    m=types.ModuleType(package);m.__path__=[];m.__package__=package;sys.modules[package]=m
    if "." in package:
        parent,child=package.rsplit(".",1);setattr(sys.modules[parent],child,m)
def load(item, pinned):
    path=item["path"]; raw=item["source"].encode()
    sha=hashlib.sha256(raw).hexdigest()
    blob=hashlib.sha1(("blob "+str(len(raw))+"\0").encode("ascii")+raw).hexdigest()
    if pinned:
        assert (sha,blob)==(item["sha256"],item["blob"]),path
    name=path[:-3].replace("/",".");parent,child=name.rsplit(".",1)
    mod=types.ModuleType(name);mod.__package__=parent;mod.__file__="<memory:"+path+">"
    sys.modules[name]=mod;setattr(sys.modules[parent],child,mod)
    exec(compile(raw,mod.__file__,"exec"),mod.__dict__)
    return mod,dict(path=path,sha256=sha,blob=blob,bytes=len(raw))
source_checks=[]
for item in data["sources"]:
    _,digest=load(item,True);source_checks.append(digest)
draft=[]
for item in data["draft"]:
    _,digest=load(item,False);draft.append(digest)
p=sys.modules["reproduction.cellxgene_sex_profile_dev"]
s=sys.modules["reproduction.cellxgene_recheck_selector_dev"]
t=sys.modules["tests.test_cellxgene_recheck_selector_dev"]
plan=data["plan"]
assert list(t.SEQUENCES)==list(plan["sequences"])
assert {k:list(v) for k,v in t.SEQUENCES.items()}==plan["sequences"]
assert list(t.MODES)==plan["modes"] and t.CAP==plan["cap"]
for name,(c,label,rule,facts) in t.CASES.items():
    expected=plan["cases"][name]
    assert [c.schema,c.tissue,c.organism,c.presence.name,c.value,c.availability.name,c.profile_complete]==expected["input"]
    assert (label,rule,sorted(facts))==(expected["expect"],expected["positive_rule"],expected["facts"])
suite=unittest.defaultTestLoader.loadTestsFromModule(t)
result=unittest.TextTestRunner(verbosity=2).run(suite)
assert result.wasSuccessful(), "unit tests failed"
summaries=[]
row_digest=[]
for series,seq in t.SEQUENCES.items():
    for mode in t.MODES:
        runner=s.RecheckSelector(stream=t.STREAM,principal=t.PRINCIPAL,mode=mode)
        prev=None; stats=collections.Counter()
        for i,name in enumerate(seq,1):
            case=t.CASES[name][0]
            direct=p.evaluate(case,t.CAP,mode=mode)
            old,used,retry,fallback,rt,it,ft=t.unconditional(case,prev,mode,t.CAP)
            selected=runner.step(case,t.CAP,stream=t.STREAM,principal=t.PRINCIPAL)
            assert t.quality(direct)==t.quality(old)==t.quality(selected.decision)
            stats.update(requests=1,decided=int(direct.status!="UNKNOWN"),unknown=int(direct.status=="UNKNOWN"),
                         direct_ticks=direct.used,unconditional_ticks=used,selector_ticks=selected.used,
                         unconditional_rechecks=retry,unconditional_fallbacks=fallback,
                         unconditional_recheck_ticks=rt,unconditional_initial_ticks=it,unconditional_fallback_ticks=ft,
                         selector_rechecks=selected.recheck_calls,selector_recheck_ticks=selected.recheck_ticks,
                         selector_full=selected.full_calls,selector_full_ticks=selected.full_ticks)
            stats["selector_route_"+selected.route]+=1
            row_digest.append([series,mode,i,name,direct.status,direct.reason,
                               hashlib.sha256(direct.binding).hexdigest(),direct.used,used,selected.used,selected.route])
            prev=old if old.status!="UNKNOWN" else None
        hist=next(x for x in data["historical"] if x["series"]==series and x["mode"]==mode)
        assert stats["direct_ticks"]==hist["baseline_ticks"] and stats["unconditional_ticks"]==hist["trial_ticks"]
        assert stats["selector_ticks"]==stats["unconditional_ticks"]
        summaries.append(dict(series=series,mode=mode,**dict(stats)))
print(json.dumps(dict(python=sys.version.split()[0],tests_run=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped),source_checks=source_checks,draft=draft,summary=summaries,rows_sha256=hashlib.sha256(json.dumps(row_digest,separators=(",",":")).encode()).hexdigest()),separators=(",",":")))

```

## Complete unified diff (two new files)

```diff
diff --git a/reproduction/cellxgene_recheck_selector_dev.py b/reproduction/cellxgene_recheck_selector_dev.py
new file mode 100644
--- /dev/null
+++ b/reproduction/cellxgene_recheck_selector_dev.py
@@ -0,0 +1,122 @@
+"""Opt-in selector for the existing, finite CELLxGENE recheck experiment.
+
+One instance is confined to one trusted caller's stream label, principal label
+and mode. Labels are only scope guards, not authentication or production
+authorization; the existing profile has no ACL. There is no receipt import,
+shared cache, persistent state, or external evidence ingestion API. An exact
+input comparison only selects whether to attempt the native recheck. It never
+establishes an answer, validity, authorization, or historic receipt custody.
+
+Budget counts the native adapter's logical search/check ticks only. Python
+comparison, dispatch, binding/preparation and physical CPU/RSS/wall costs are
+not measured by these counters.
+"""
+from dataclasses import dataclass
+
+from reproduction import cellxgene_sex_profile_dev as native
+
+
+def _exact_key(case):
+    """Capture only immutable, exactly typed input values; do not compare case.
+
+    No arbitrary equality, hashing, conversion, or display representation.
+    The seven fields are the fixed native FieldInput contract. Unsupported or
+    incomplete inputs still go through native evaluate, which defines scope.
+    """
+    if type(case) is not native.FieldInput:
+        return None
+    key = (case.schema, case.tissue, case.organism, case.presence, case.value,
+           case.availability, case.profile_complete)
+    return key if _key_shape(key) else None
+
+
+def _key_shape(key):
+    # Guard even internal keys before indexing/comparing arbitrary objects.
+    return (type(key) is tuple and len(key) == 7
+            and type(key[0]) is str and type(key[1]) is str
+            and (key[2] is None or type(key[2]) is str)
+            and type(key[3]) is native.Presence
+            and (key[4] is None or type(key[4]) is str)
+            and type(key[5]) is native.Availability and type(key[6]) is bool)
+
+
+def _same_key(left, right):
+    # Enum members and completeness are checked by identity; all other
+    # members are exact built-in str or None. No arbitrary comparison/hash.
+    return (_key_shape(left) and _key_shape(right)
+            and left[0] == right[0] and left[1] == right[1]
+            and left[2] == right[2] and left[3] is right[3]
+            and left[4] == right[4] and left[5] is right[5]
+            and left[6] is right[6])
+
+
+@dataclass(frozen=True)
+class Selection:
+    decision: native.Decision
+    # INITIAL, UNMATCHED, RECHECKED, FALLBACK, or OUTSIDE_STREAM.
+    route: str
+    recheck_calls: int = 0
+    recheck_ticks: int = 0
+    full_calls: int = 0
+    full_ticks: int = 0
+    recheck_reason: str | None = None
+
+    @property
+    def used(self):
+        """Combined actual logical ticks, not only the final Decision's used."""
+        return self.recheck_ticks + self.full_ticks
+
+
+class RecheckSelector:
+    """Serial trusted-caller experiment; not safe for concurrent use/mutation."""
+
+    def __init__(self, *, stream, principal, mode="whole"):
+        if (type(stream) is not str or not stream
+                or type(principal) is not str or not principal):
+            raise ValueError("nonempty exact stream and principal labels required")
+        if type(mode) is not str or mode not in native.MODES:
+            raise ValueError("unknown mode")
+        self._stream, self._principal, self._mode = stream, principal, mode
+        self._key = None
+        self._receipt = None
+
+    def step(self, case, cap, *, stream, principal):
+        """Only this instance's immediately preceding decided result is eligible.
+
+        Scope mismatch abstains without dispatch. Any unsuccessful step loses
+        the old state. An exact match still calls native.recheck on the actual
+        receipt. A failed check yields only a new native evaluate with the
+        remaining cap. The final native Decision (including its own reason and
+        operation cost) is returned unchanged, together with total cost/counts.
+        """
+        previous, receipt = self._key, self._receipt
+        # Clear before any failure/exception; never keep earlier state on
+        # UNKNOWN. There is no publicly supplied receipt to restore.
+        self._key = self._receipt = None
+        if type(cap) is not int or cap < 0:
+            raise ValueError("nonnegative integer work budget required")
+        if (type(stream) is not str or type(principal) is not str
+                or stream != self._stream or principal != self._principal):
+            return Selection(native.Decision("UNKNOWN", "outside selector stream",
+                                             0), "OUTSIDE_STREAM")
+
+        key = _exact_key(case)
+        if receipt is not None and _same_key(previous, key):
+            checked = native.recheck(case, receipt, cap)
+            if checked.status == "UNKNOWN":
+                decision = native.evaluate(case, cap - checked.used, mode=self._mode)
+                result = Selection(decision, "FALLBACK", recheck_calls=1,
+                                   recheck_ticks=checked.used, full_calls=1,
+                                   full_ticks=decision.used, recheck_reason=checked.reason)
+            else:
+                result = Selection(checked, "RECHECKED", recheck_calls=1,
+                                   recheck_ticks=checked.used)
+        else:
+            decision = native.evaluate(case, cap, mode=self._mode)
+            result = Selection(decision, "INITIAL" if receipt is None else "UNMATCHED",
+                               full_calls=1, full_ticks=decision.used)
+
+        if result.decision.status in ("ALLOW", "DENY") and key is not None:
+            self._key = key
+            self._receipt = result.decision
+        return result
diff --git a/tests/test_cellxgene_recheck_selector_dev.py b/tests/test_cellxgene_recheck_selector_dev.py
new file mode 100644
--- /dev/null
+++ b/tests/test_cellxgene_recheck_selector_dev.py
@@ -0,0 +1,394 @@
+"""Finite fixed-profile contrasts against direct and unconditional recheck."""
+from collections import Counter
+from dataclasses import replace
+from enum import Enum
+import json
+from unittest import TestCase
+from unittest.mock import patch
+
+from reproduction import cellxgene_sex_profile_dev as native
+from reproduction import cellxgene_recheck_selector_dev as selector
+
+
+CAP = 4096
+STREAM, PRINCIPAL = "fixture-stream", "trusted-fixture-principal"
+MODES = ("whole", "cone", "suspended")
+OLD, NEW = "5.2.0", "7.1.0"
+WORM, HUMAN = "NCBITaxon:6239", "NCBITaxon:9606"
+FEMALE = "PATO:0000383"
+P, A = native.Presence, native.Availability
+
+
+def input_case(schema, organism, presence=P.PRESENT, value=FEMALE,
+               availability=A.AVAILABLE):
+    return native.FieldInput(schema, "tissue", organism, presence, value,
+                             availability, True)
+
+
+# Independently labelled original finite queries, as in the frozen r3 plan.
+# Do not build the expected facts by calling native._compile.
+B5 = frozenset({1, 3, 12, 14, 15, 18})
+B7 = frozenset({2, 3, 13, 16, 17, 18})
+CASES = {
+    "old_worm_female": (input_case(OLD, WORM), "ALLOW", 0, B5 | {4, 6, 9}),
+    "new_worm_female": (input_case(NEW, WORM), "DENY", 5, B7 | {4, 6, 9}),
+    "new_human_female": (input_case(NEW, HUMAN), "ALLOW", 4, B7 | {5, 6, 9}),
+    "new_explicit_unknown": (input_case(NEW, WORM, P.PRESENT, "unknown", A.UNAVAILABLE),
+                             "ALLOW", 7, B7 | {4, 8, 10}),
+    "new_observed_absence": (input_case(NEW, WORM, P.ABSENT, None, A.UNASSESSED),
+                             "DENY", 8, B7 | {4, 11}),
+    "new_unobserved_field": (input_case(NEW, WORM, P.UNOBSERVED, None, A.UNASSESSED),
+                             "UNKNOWN", None, B7 | {4}),
+    "new_unobserved_organism_female": (input_case(NEW, None),
+                                      "UNKNOWN", None, B7 | {6, 9}),
+}
+SEQUENCES = {
+    "A_same_valid": ("old_worm_female",) * 8,
+    "B_version_context_alternation": (
+        "old_worm_female", "new_worm_female", "new_human_female",
+        "old_worm_female", "new_human_female", "new_worm_female",
+        "old_worm_female", "new_human_female"),
+    "C_same_version_mixed": (
+        "new_human_female", "new_human_female", "new_explicit_unknown",
+        "new_worm_female", "new_unobserved_organism_female", "new_observed_absence",
+        "new_unobserved_field", "new_human_female"),
+}
+RULES = (
+    (20, (1, 3, 6, 9, 12, 14, 18)),
+    (20, (1, 3, 7, 9, 12, 15, 18)),
+    (20, (1, 3, 8, 10, 12, 18)),
+    (21, (1, 3, 11, 12, 18)),
+    (20, (2, 3, 5, 6, 9, 13, 16, 18)),
+    (21, (2, 3, 4, 6, 9, 13, 16, 18)),
+    (20, (2, 3, 7, 9, 13, 17, 18)),
+    (20, (2, 3, 8, 10, 13, 18)),
+    (21, (2, 3, 11, 13, 18)),
+)
+ATOM_IDS = frozenset(range(1, 19)) | {20, 21}
+EXPECTED_ROUTES = {
+    "A_same_valid": ("INITIAL",) + ("RECHECKED",) * 7,
+    "B_version_context_alternation": ("INITIAL",) + ("UNMATCHED",) * 7,
+    "C_same_version_mixed": ("INITIAL", "RECHECKED", "UNMATCHED", "UNMATCHED",
+                             "UNMATCHED", "INITIAL", "UNMATCHED", "INITIAL"),
+}
+# Unconditional attempted rechecks and fallback dispatches, no prior UNKNOWN.
+UNCONDITIONAL_COUNTS = {
+    "A_same_valid": (7, 0),
+    "B_version_context_alternation": (7, 7),
+    "C_same_version_mixed": (5, 4),
+}
+
+
+def quality(decision):
+    return (decision.status, decision.reason, decision.binding,
+            decision.allow, decision.deny)
+
+
+def unconditional(case, prior, mode, cap):
+    """Reference dispatch from the r3 historical plan, independent of selector."""
+    if prior is None:
+        initial = native.evaluate(case, cap, mode=mode)
+        return initial, initial.used, 0, 0, 0, initial.used, 0
+    checked = native.recheck(case, prior, cap)
+    if checked.status != "UNKNOWN":
+        return checked, checked.used, 1, 0, checked.used, 0, 0
+    full = native.evaluate(case, cap - checked.used, mode=mode)
+    return full, checked.used + full.used, 1, 1, checked.used, 0, full.used
+
+
+class CellxgeneRecheckSelectorTests(TestCase):
+    def new(self, mode="whole", stream=STREAM, principal=PRINCIPAL):
+        return selector.RecheckSelector(stream=stream, principal=principal, mode=mode)
+
+    def step(self, runner, case, cap=CAP, stream=STREAM, principal=PRINCIPAL):
+        return runner.step(case, cap, stream=stream, principal=principal)
+
+    def assertUnknown(self, decision):
+        self.assertEqual(decision.status, "UNKNOWN")
+        self.assertIsNone(decision.allow)
+        self.assertIsNone(decision.deny)
+
+    def verify_fixed(self, name, decision):
+        case, expected, rule, facts = CASES[name]
+        self.assertEqual(decision.status, expected)
+        self.assertIs(type(decision.binding), bytes)
+        bind = json.loads(decision.binding)
+        self.assertEqual(bind[0], "cellxgene-sex-tissue-hand-grounded/1")
+        self.assertEqual(bind[1][0], case.schema)
+        self.assertEqual({x[0] for x in bind[2]}, ATOM_IDS)
+        self.assertEqual(tuple((h, tuple(body)) for h, body in bind[3]), RULES)
+        self.assertEqual(bind[4], [
+            case.schema, case.tissue, case.organism, case.presence.value,
+            case.value, case.availability.value, True])
+        self.assertEqual(bind[5], sorted(facts))
+        self.assertEqual(bind[6], [20, 21])
+        reached = set(facts)
+        while True:
+            new = {head for head, body in RULES if set(body) <= reached} - reached
+            if not new:
+                break
+            reached.update(new)
+        self.assertEqual((20 in reached, 21 in reached),
+                         {"ALLOW": (True, False), "DENY": (False, True),
+                          "UNKNOWN": (False, False)}[expected])
+        if expected == "UNKNOWN":
+            self.assertUnknown(decision)
+            return
+        self.assertEqual(decision.reason, "")
+        for goal, evidence in ((20, decision.allow), (21, decision.deny)):
+            self.assertIs(type(evidence), native.Evidence)
+            cert = evidence.certificate
+            if goal == (20 if expected == "ALLOW" else 21):
+                self.assertEqual(evidence.status, "VERIFIED")
+                self.assertIs(type(cert), tuple)
+                self.assertEqual(cert, (rule,))
+                current = set(facts)
+                for i in cert:
+                    self.assertIs(type(i), int)
+                    self.assertTrue(0 <= i < len(RULES))
+                    head, body = RULES[i]
+                    self.assertTrue(set(body) <= current)
+                    current.add(head)
+                self.assertIn(goal, current)
+            else:
+                self.assertEqual(evidence.status, "NONDERIVED")
+                self.assertIs(type(cert), frozenset)
+                self.assertTrue(all(type(x) is int and x in ATOM_IDS for x in cert))
+                self.assertIn(goal, cert)
+                self.assertTrue(facts.isdisjoint(cert))
+                self.assertTrue(all(h not in cert or bool(cert.intersection(body))
+                                    for h, body in RULES))
+
+    def test_fixed_r3_72_requests_all_modes_and_dispatch(self):
+        self.assertEqual(native.RULES, RULES)
+        for series, names in SEQUENCES.items():
+            for mode in MODES:
+                with self.subTest(series=series, mode=mode):
+                    runner = self.new(mode)
+                    prev = None
+                    routes = []
+                    counts = Counter()
+                    for name in names:
+                        case = CASES[name][0]
+                        baseline = native.evaluate(case, CAP, mode=mode)
+                        old, used, retry, fallback, rt, it, ft = unconditional(
+                            case, prev, mode, CAP)
+                        counts.update(baseline=baseline.used, old=used,
+                                      old_recheck=retry, old_fallback=fallback,
+                                      old_recheck_ticks=rt, old_initial_ticks=it,
+                                      old_fallback_ticks=ft)
+                        self.assertLessEqual(used, CAP)
+                        with (patch.object(native, "recheck", wraps=native.recheck) as rc,
+                              patch.object(native, "evaluate", wraps=native.evaluate) as full):
+                            actual = self.step(runner, case)
+                        self.assertEqual(actual.recheck_calls, rc.call_count)
+                        self.assertEqual(actual.full_calls, full.call_count)
+                        routes.append(actual.route)
+                        counts.update(selected=actual.used, selected_recheck=actual.recheck_calls,
+                                      selected_full=actual.full_calls)
+                        self.assertEqual(actual.used, actual.recheck_ticks + actual.full_ticks)
+                        self.assertLessEqual(actual.used, CAP)
+                        self.assertEqual(quality(actual.decision), quality(baseline))
+                        self.assertEqual(quality(old), quality(baseline))
+                        for result in (baseline, old, actual.decision):
+                            self.verify_fixed(name, result)
+                        prev = old if old.status != "UNKNOWN" else None
+                    self.assertEqual(tuple(routes), EXPECTED_ROUTES[series])
+                    self.assertEqual((counts["old_recheck"], counts["old_fallback"]),
+                                     UNCONDITIONAL_COUNTS[series])
+                    self.assertEqual(counts["selected_recheck"], routes.count("RECHECKED"))
+                    self.assertEqual(counts["selected_full"], 8 - routes.count("RECHECKED"))
+                    self.assertEqual(counts["old"], counts["old_recheck_ticks"]
+                                     + counts["old_initial_ticks"] + counts["old_fallback_ticks"])
+                    # Rejecting a mismatching binding costs zero logical ticks
+                    # in the current adapter; skipping dispatch is not a new
+                    # measured wall-time benefit. Do not require a historic
+                    # absolute tick total on future kernels.
+                    self.assertLessEqual(counts["selected"], counts["old"])
+
+    def test_exact_comparison_no_spoofed_equality_hash_or_representation(self):
+        runner = self.new()
+        good = CASES["old_worm_female"][0]
+
+        class Bomb:
+            def __eq__(self, other):
+                raise AssertionError("arbitrary equality")
+            def __hash__(self):
+                raise AssertionError("arbitrary hash")
+            def __str__(self):
+                raise AssertionError("arbitrary stringification")
+
+        class FakeStr(str):
+            def __eq__(self, other):
+                raise AssertionError("str-subclass equality")
+            def __hash__(self):
+                raise AssertionError("str-subclass hash")
+
+        class FakeField(native.FieldInput):
+            def __eq__(self, other):
+                raise AssertionError("field-subclass equality")
+
+        class ForeignPresence(Enum):
+            PRESENT = "present"
+
+        for name in ("schema", "tissue", "organism", "presence", "value",
+                     "availability", "profile_complete"):
+            with self.subTest(field=name):
+                self.assertEqual(self.step(runner, good).decision.status, "ALLOW")
+                with patch.object(native, "recheck",
+                                  side_effect=AssertionError("unexpected recheck")):
+                    result = self.step(runner, replace(good, **{name: Bomb()}))
+                self.assertEqual(result.route, "UNMATCHED")
+                self.assertUnknown(result.decision)
+                self.assertEqual(result.recheck_calls, 0)
+                self.assertEqual(result.full_calls, 1)
+                self.assertEqual(self.step(runner, good).route, "INITIAL")
+        for malformed in (replace(good, schema=FakeStr(good.schema)),
+                          replace(good, organism=FakeStr(good.organism)),
+                          replace(good, profile_complete=1),
+                          replace(good, presence=ForeignPresence.PRESENT),
+                          Bomb(), FakeField(good.schema, good.tissue, good.organism,
+                                            good.presence, good.value, good.availability,
+                                            good.profile_complete)):
+            self.step(runner, good)
+            with patch.object(native, "recheck",
+                              side_effect=AssertionError("unexpected recheck")):
+                result = self.step(runner, malformed)
+            self.assertEqual(result.route, "UNMATCHED")
+            self.assertUnknown(result.decision)
+        # An internal, invalid comparison key is not accepted as equality.
+        self.assertFalse(selector._same_key((Bomb(),), selector._exact_key(good)))
+        self.assertFalse(selector._same_key(Bomb(), selector._exact_key(good)))
+        self.step(runner, good)
+        with (patch.object(native, "recheck", side_effect=AssertionError("scope recheck")),
+              patch.object(native, "evaluate", side_effect=AssertionError("scope evaluate"))):
+            self.assertUnknown(self.step(runner, good, stream=Bomb()).decision)
+            self.assertUnknown(self.step(runner, good, principal=FakeStr(PRINCIPAL)).decision)
+        self.assertEqual(self.step(runner, good).route, "INITIAL")
+
+    def test_all_seven_fields_gate_match_and_immutable_key_is_captured(self):
+        case = CASES["old_worm_female"][0]
+        k = selector._exact_key(case)
+        for name, other in (("schema", NEW), ("tissue", "cell line"),
+                            ("organism", HUMAN), ("presence", P.ABSENT),
+                            ("value", "unknown"), ("availability", A.UNASSESSED),
+                            ("profile_complete", False)):
+            with self.subTest(field=name):
+                self.assertFalse(selector._same_key(k, selector._exact_key(
+                    replace(case, **{name: other}))))
+        self.assertTrue(selector._same_key(k, selector._exact_key(replace(case))))
+        runner = self.new()
+        self.assertEqual(self.step(runner, case).route, "INITIAL")
+        self.assertEqual(self.step(runner, replace(case)).route, "RECHECKED")
+        # Deliberate in-process mutation of an otherwise frozen input object
+        # must not mutate our retained immutable comparison key.
+        copy = replace(case)
+        another = self.new()
+        self.step(another, copy)
+        object.__setattr__(copy, "schema", NEW)
+        result = self.step(another, copy)
+        self.assertEqual(result.route, "UNMATCHED")
+        self.assertEqual(result.decision.status, "DENY")
+
+    def test_scope_isolation_no_receipt_import_and_no_stale_state(self):
+        runner = self.new()
+        case = CASES["old_worm_female"][0]
+        original = self.step(runner, case)
+        for stream, principal in (("other", PRINCIPAL), (STREAM, "other"), (None, PRINCIPAL)):
+            self.step(runner, case)
+            with (patch.object(native, "recheck",
+                               side_effect=AssertionError("scope recheck")),
+                  patch.object(native, "evaluate",
+                               side_effect=AssertionError("scope evaluate"))):
+                result = self.step(runner, case, stream=stream, principal=principal)
+            self.assertEqual(result.route, "OUTSIDE_STREAM")
+            self.assertUnknown(result.decision)
+            self.assertEqual((result.recheck_calls, result.full_calls, result.used), (0, 0, 0))
+            self.assertEqual(self.step(runner, case).route, "INITIAL")
+        with self.assertRaises(TypeError):
+            runner.step(case, CAP, stream=STREAM, principal=PRINCIPAL,
+                        receipt=original.decision)
+        # A second instance starts independently even with the same label
+        # values; a different mode/principal/stream is also a new instance.
+        for fresh, stream, principal in (
+            (self.new(), STREAM, PRINCIPAL),
+            (self.new("cone"), STREAM, PRINCIPAL),
+            (self.new(stream="other"), "other", PRINCIPAL),
+            (self.new(principal="other"), STREAM, "other"),
+        ):
+            self.assertEqual(self.step(fresh, case, stream=stream,
+                                       principal=principal).route, "INITIAL")
+        for cap in (True, -1, 2.0):
+            self.step(runner, case)
+            with self.assertRaises(ValueError):
+                self.step(runner, case, cap)
+            self.assertEqual(self.step(runner, case).route, "INITIAL")
+
+    def test_same_input_corrupt_own_receipt_uses_real_recheck_and_fallback(self):
+        case = CASES["old_worm_female"][0]
+        other = CASES["new_worm_female"][0]
+        for mode in MODES:
+            with self.subTest(mode=mode):
+                runner = self.new(mode)
+                own = self.step(runner, case).decision
+                invalid_proof = replace(own, allow=replace(own.allow, certificate=(5,)))
+                old_binding = replace(own, binding=native.evaluate(other, CAP,
+                                                                  mode=mode).binding)
+                for bad in (invalid_proof, old_binding, object()):
+                    # Test-only injection into private state simulates an
+                    # in-process corrupt own receipt, not a receipt import API.
+                    runner._receipt = bad
+                    checked = native.recheck(case, bad, CAP)
+                    self.assertUnknown(checked)
+                    with (patch.object(native, "recheck", wraps=native.recheck) as rc,
+                          patch.object(native, "evaluate", wraps=native.evaluate) as run):
+                        result = self.step(runner, case)
+                    rc.assert_called_once_with(case, bad, CAP)
+                    run.assert_called_once_with(case, CAP - checked.used, mode=mode)
+                    self.assertEqual(result.route, "FALLBACK")
+                    self.assertEqual(result.recheck_reason, checked.reason)
+                    self.assertEqual(result.recheck_ticks, checked.used)
+                    self.assertEqual(result.used, checked.used + result.decision.used)
+                    self.assertEqual(quality(result.decision), quality(own))
+
+    def test_budget_bounds_and_unknown_erase_receipt(self):
+        case = CASES["old_worm_female"][0]
+        for mode in MODES:
+            baseline = native.evaluate(case, CAP, mode=mode)
+            full_need = baseline.used
+            check_need = native.recheck(case, baseline, CAP).used
+            self.assertGreater(full_need, 0)
+            self.assertGreater(check_need, 0)
+            runner = self.new(mode)
+            insufficient = self.step(runner, case, full_need - 1)
+            self.assertUnknown(insufficient.decision)
+            self.assertLessEqual(insufficient.used, full_need - 1)
+            self.assertTrue(insufficient.decision.reason)
+            enough = self.step(runner, case, full_need)
+            self.assertEqual(enough.route, "INITIAL")
+            self.assertEqual(quality(enough.decision), quality(baseline))
+            self.assertEqual(self.step(runner, case, check_need).route, "RECHECKED")
+            below = self.step(runner, case, check_need - 1)
+            self.assertEqual(below.route, "FALLBACK")
+            self.assertUnknown(below.decision)
+            self.assertLessEqual(below.used, check_need - 1)
+            self.assertTrue(below.recheck_reason)
+            self.assertTrue(below.decision.reason)
+            self.assertEqual(self.step(runner, case).route, "INITIAL")
+            # Independent boundary for the fallback after a metered invalid proof.
+            invalid = replace(baseline, allow=replace(baseline.allow, certificate=(5,)))
+            bad_check = native.recheck(case, invalid, CAP)
+            self.assertUnknown(bad_check)
+            self.assertGreater(bad_check.used, 0)
+            required = bad_check.used + full_need
+            runner._receipt = invalid
+            below = self.step(runner, case, required - 1)
+            self.assertEqual(below.route, "FALLBACK")
+            self.assertUnknown(below.decision)
+            self.assertLessEqual(below.used, required - 1)
+            self.assertEqual(self.step(runner, case).route, "INITIAL")
+            runner._receipt = invalid
+            exact = self.step(runner, case, required)
+            self.assertEqual(exact.route, "FALLBACK")
+            self.assertEqual(exact.used, required)
+            self.assertEqual(quality(exact.decision), quality(baseline))
```
