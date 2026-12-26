/-
Independent recheck for #73 stage 2 (docs/lean-admission-contract.md, audit
step 4). Run with `lean --run verify.lean <args>`. This file imports only
`Lean`; the prelude and the artifact are loaded at run time as data with
`importModules`, so no macro, syntax extension or initializer of the
artifact runs here, and nothing the artifact declares can change how this
file is parsed.

Arguments: <init-modules file> <maxHeartbeats> <prelude> <artifact> <theorem> <check>
           (<pred> <arg> <arg>)+   -- hypotheses in order, query last.
Output, one item per line: `MODULE <name> <olean path>` for every loaded
module outside `Init`, `AXIOM <prelude|artifact|init> <name>` with the module
that declares it, then `STATUS <ok|error|limit>` and an optional
`ERROR <text>`. Names the artifact chose are printed only if `plain`.
-/
import Lean
open Lean

/-- `pred a b` built from prelude names only. -/
def atom (m : Name) (p a b : String) : Expr :=
  mkApp2 (mkConst (m ++ p.toName)) (mkConst (m ++ `C ++ a.toName))
    (mkConst (m ++ `C ++ b.toName))

/-- Hypotheses then query, as non-dependent arrows. -/
def expected (m : Name) : List String → Option Expr
  | [p, a, b] => some (atom m p a b)
  | p :: a :: b :: rest =>
      (expected m rest).map fun q => mkForall `h .default (atom m p a b) q
  | _ => none

/-- Every expression a constant carries: type, and body for definitions,
theorems and opaque constants. -/
def parts : ConstantInfo → Array Expr
  | .defnInfo v => #[v.type, v.value]
  | .thmInfo v => #[v.type, v.value]
  | .opaqueInfo v => #[v.type, v.value]
  | ci => #[ci.type]

/-- Axioms reachable from `root`, recomputed here instead of trusting any
cached extension data. Constructors and recursors are reached through the
inductive types they belong to and through the types that mention them. -/
partial def axiomsOf (env : Environment) (todo : List Name) (seen : NameSet)
    (out : Array Name) : Except String (Array Name) :=
  match todo with
  | [] => .ok out
  | n :: rest =>
    if seen.contains n then axiomsOf env rest seen out else
    match env.find? n with
    | none => .error s!"unknown constant {n}"
    | some ci =>
      let out := if ci matches .axiomInfo _ then out.push n else out
      let more := (parts ci).foldl (fun acc e => acc ++ e.getUsedConstants.toList) []
      let more := match ci with
        | .inductInfo v => v.ctors ++ more
        | .ctorInfo v => v.induct :: more
        | .recInfo v => v.all ++ more
        | _ => more
      axiomsOf env (more ++ rest) (seen.insert n) out


/-- Audit step 4, import closure: every loaded module is an `Init` module of
the pinned manifest (exact names, passed as a file), the prelude or the
artifact; the prelude imports only `Init`; the artifact imports only `Init`
and the prelude. The `.olean` headers are read as data, so a module
smuggled in by the artifact's elaboration-time code shows up here. -/
def closure (env : Environment) (isInit : Name → Bool) (prelude artifact : Name) :
    Except String Unit := do
  let h := env.header
  for i in [0:h.moduleNames.size] do
    let m := h.moduleNames[i]!
    let allowed : Name → Bool :=
      if m == prelude then isInit
      else if m == artifact then fun d => isInit d || d == prelude
      else if isInit m then isInit
      else fun _ => false
    unless isInit m || m == prelude || m == artifact do
      throw s!"import closure: unexpected module {m}"
    let some data := h.moduleData[i]? | throw s!"import closure: no data for {m}"
    for imp in data.imports do
      unless allowed imp.module do
        throw s!"import closure: {m} imports {imp.module}"

/-- The constant `n` was declared in module `m`. -/
def declaredIn (env : Environment) (n m : Name) : Bool :=
  match env.getModuleIdxFor? n with
  | some i => env.header.moduleNames[i.toNat]? == some m
  | none => false

/-- Every component is a non-empty ASCII identifier string, so the printed
form names exactly this constant. `Name.toString` is not injective: it leaves
a name with an inaccessible component (`✝`) unescaped, line breaks included,
and such an axiom once passed for a prelude axiom. -/
def plain : Name → Bool
  | .str p s =>
      (p.isAnonymous || plain p) && !s.isEmpty
        && s.all fun c => c.val < 128 && (c.isAlphanum || c == '_')
  | _ => false

/-- The prelude and the artifact each list every constant once, under its own
name, and no other module declares it. The import merges a theorem with an
axiom of the same name and type, and the replay then checks only one of them,
so a duplicate would leave a proof unchecked. -/
def distinct (env : Environment) (modules : List Name) : Except String Unit := do
  let h := env.header
  let mut seen : NameSet := {}
  for i in [0:h.moduleNames.size] do
    unless modules.contains h.moduleNames[i]! do continue
    let some data := h.moduleData[i]? | throw "constants: no data"
    if data.isModule || data.constNames.size != data.constants.size then
      throw "constants: malformed module data"
    for n in data.constNames, c in data.constants do
      if n != c.name || seen.contains n || env.getModuleIdxFor? n != some i then
        throw "constants: duplicate or misnamed constant"
      seen := seen.insert n

/-- Which of the three allowed places declares `n`. -/
def origin (env : Environment) (isInit : Name → Bool) (prelude artifact n : Name) :
    Option String := do
  let m ← env.header.moduleNames[(← env.getModuleIdxFor? n).toNat]?
  if m == prelude then some "prelude"
  else if m == artifact then some "artifact"
  else if isInit m then some "init"
  else none

def kernelStatus : Kernel.Exception → String
  | .deterministicTimeout | .excessiveMemory | .deepRecursion | .interrupted => "limit"
  | _ => "error"

def main (args : List String) : IO UInt32 := do
  let fail (status msg : String) : IO UInt32 := do
    IO.println s!"STATUS {status}"
    IO.println s!"ERROR {msg.replace "\n" " "}"
    return 0
  let initFile :: beats :: prelude :: artifact :: thm :: check :: spec := args
    | fail "error" "usage"
  let inits := (← IO.FS.lines initFile).foldl
    (fun s l => if l.isEmpty then s else s.insert l.toName) ({} : NameSet)
  let isInit : Name → Bool := inits.contains
  let some beats := beats.toNat? | fail "error" "heartbeats"
  let pm := prelude.toName
  let some ty := expected pm spec | fail "error" "statement"
  initSearchPath (← findSysroot)
  let env ← importModules #[{ module := pm }, { module := artifact.toName }] {}
  if let .error e := closure env isInit pm artifact.toName then return ← fail "error" e
  if let .error e := distinct env [pm, artifact.toName] then return ← fail "error" e
  -- Provenance: the path the same module search resolves for each module
  -- that is not `Init` (the prelude and the artifact), for the caller to
  -- check against the frozen copies.
  for m in env.header.moduleNames do
    unless isInit m do
      IO.println s!"MODULE {m} {← findOLean m}"
  let thmName := thm.toName
  let some ci := env.find? thmName | fail "error" s!"unknown theorem {thm}"
  unless declaredIn env thmName artifact.toName do
    return ← fail "error" "theorem not declared in the artifact"
  unless ci matches .thmInfo _ do return ← fail "error" "not a theorem"
  unless ci.levelParams.isEmpty do return ← fail "error" "universe parameters"
  -- `Expr.eqv` is structural equality up to binder names and annotations.
  unless ci.type.eqv ty do
    return ← fail "error" "theorem type differs from the expected statement"
  let decl := Declaration.thmDecl
    { name := check.toName, levelParams := [], type := ty, value := mkConst thmName }
  match env.addDeclCore (beats * 1000).toUSize 512 decl none with
  | .error e => fail (kernelStatus e) "kernel rejected check"
  | .ok env =>
    let some (.thmInfo c) := env.find? check.toName | fail "error" "check missing"
    unless c.value.eqv (mkConst thmName) && c.type.eqv ty do
      return ← fail "error" "check differs"
    match axiomsOf env [check.toName] {} #[] with
    | .error e => fail "error" e
    | .ok axs =>
      let mut lines := #[]
      for a in axs.qsort Name.lt do
        unless plain a do return ← fail "error" "axiom name is not plain"
        let some o := origin env isInit pm artifact.toName a
          | return ← fail "error" "axiom of unknown origin"
        lines := lines.push s!"AXIOM {o} {a}"
      for l in lines do IO.println l
      IO.println "STATUS ok"
      return 0
