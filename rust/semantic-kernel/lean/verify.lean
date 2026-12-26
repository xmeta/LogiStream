/-
Independent recheck for #73 stage 2 (docs/lean-admission-contract.md, audit
step 4). Run with `lean --run verify.lean <args>`. This file imports only
`Lean`; the prelude is imported at run time, and the artifact is only read as
data and copied, so no macro, syntax extension or initializer of the artifact
runs here, and nothing the artifact declares can change how this file is
parsed. The kernel checks every declaration of the copy again.

Arguments: <init-modules file> <maxHeartbeats> <prelude> <artifact> <theorem> <check>
           (<pred> <arg> <arg>)+   -- hypotheses in order, query last.
Output, one item per line: `MODULE <name> <olean path>` for the prelude and
the artifact, `AXIOM <prelude|artifact|init> <name>` with the module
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


/-- Audit step 4, import closure: the artifact imports only `Init` modules of
the pinned manifest (exact names, passed as a file) and the prelude; every
other loaded module is one of these, and they import only `Init`. The headers
are read as data, so a module smuggled in by the artifact's elaboration-time
code shows up here, before anything it imports is loaded. -/
def closure (base : Environment) (isInit : Name → Bool) (prelude : Name) :
    Except String Unit := do
  let h := base.header
  for i in [0:h.moduleNames.size] do
    let m := h.moduleNames[i]!
    unless isInit m || m == prelude do
      throw s!"import closure: unexpected module {m}"
    let some data := h.moduleData[i]? | throw s!"import closure: no data for {m}"
    for imp in data.imports do
      unless isInit imp.module do
        throw s!"import closure: {m} imports {imp.module}"

/-- Every component is a non-empty ASCII identifier string, so the printed
form names exactly this constant. `Name.toString` is not injective: it leaves
a name with an inaccessible component (`✝`) unescaped, line breaks included,
and such an axiom once passed for a prelude axiom. -/
def plain : Name → Bool
  | .str p s =>
      (p.isAnonymous || plain p) && !s.isEmpty
        && s.all fun c => c.val < 128 && (c.isAlphanum || c == '_')
  | _ => false

/-! The artifact's `.olean` is never imported here. An import maps the file as
it is, and the kernel then trusts what each object stores: hashes, "has level
parameters" bits, the shape of an empty list. Files that forge any of these
proved `False` without an axiom. So the module is only read: every constant is
copied into new objects, and the kernel checks the copy (`replay`). Whatever
the copy reads is what the kernel checks and what the axiom list is about.

The builders are not inlined and never receive the node they rebuild, or the
compiler could return the original node. Binder annotations, metadata and
`have` marks have no logical meaning and are dropped. -/
@[noinline] def buildAnonymous (_ : Unit) : Name := .anonymous
@[noinline] def buildStr (p : Name) (s : String) : Name := .str p s
@[noinline] def buildNum (p : Name) (i : Nat) : Name := .num p i
@[noinline] def buildZero (_ : Unit) : Level := .zero
@[noinline] def buildSucc (a : Level) : Level := .succ a
@[noinline] def buildMax (a b : Level) : Level := .max a b
@[noinline] def buildIMax (a b : Level) : Level := .imax a b
@[noinline] def buildParam (n : Name) : Level := .param n
@[noinline] def buildBVar (i : Nat) : Expr := .bvar i
@[noinline] def buildSort (l : Level) : Expr := .sort l
@[noinline] def buildConst (n : Name) (ls : List Level) : Expr := .const n ls
@[noinline] def buildApp (f a : Expr) : Expr := .app f a
@[noinline] def buildLam (n : Name) (t b : Expr) : Expr := .lam n t b .default
@[noinline] def buildForall (n : Name) (t b : Expr) : Expr := .forallE n t b .default
@[noinline] def buildLet (n : Name) (t v b : Expr) : Expr := .letE n t v b false
@[noinline] def buildLit (l : Literal) : Expr := .lit l
@[noinline] def buildProj (n : Name) (i : Nat) (b : Expr) : Expr := .proj n i b
@[noinline] def buildOpaque (_ : Unit) : ReducibilityHints := .opaque
@[noinline] def buildAbbrev (_ : Unit) : ReducibilityHints := .abbrev
@[noinline] def buildRegular (h : UInt32) : ReducibilityHints := .regular h

/-- Copies by the address of the original. The mapped file never moves. A node
is entered only after its parts, so a cyclic one never gets a copy. -/
structure Copies where
  names : Std.HashMap USize Name := {}
  levels : Std.HashMap USize Level := {}
  exprs : Std.HashMap USize Expr := {}

abbrev Copy := StateRefT Copies (ExceptT String BaseIO)

/-- Through the digits: the runtime then builds its one form of the number. -/
def copyNat (i : Nat) : Copy Nat :=
  match i.repr.toNat? with
  | some j => pure j
  | none => throw "copy: malformed number"

def copyString (s : String) : String := String.ofList s.toList

def copyList {α : Type} (copy : α → Copy α) (xs : List α) : Copy (List α) := do
  let mut out := #[]
  for x in xs do out := out.push (← copy x)
  return out.toList

unsafe def copyName (n : Name) : Copy Name := do
  let key := ptrAddrUnsafe n
  if let some c := (← get).names[key]? then return c
  let c ← match n with
    | .anonymous => pure (buildAnonymous ())
    | .str p s => return ← keep key (buildStr (← copyName p) (copyString s))
    | .num p i => return ← keep key (buildNum (← copyName p) (← copyNat i))
  keep key c
where
  keep (key : USize) (c : Name) : Copy Name := do
    modify fun s => { s with names := s.names.insert key c }
    return c

unsafe def copyLevel (l : Level) : Copy Level := do
  let key := ptrAddrUnsafe l
  if let some c := (← get).levels[key]? then return c
  let c ← match l with
    | .zero => pure (buildZero ())
    | .succ a => do pure (buildSucc (← copyLevel a))
    | .max a b => do pure (buildMax (← copyLevel a) (← copyLevel b))
    | .imax a b => do pure (buildIMax (← copyLevel a) (← copyLevel b))
    | .param n => do pure (buildParam (← copyName n))
    | .mvar _ => throw "copy: metavariable"
  modify fun s => { s with levels := s.levels.insert key c }
  return c

unsafe def copyExpr (e : Expr) : Copy Expr := do
  let key := ptrAddrUnsafe e
  if let some c := (← get).exprs[key]? then return c
  let c ← match e with
    | .bvar i => do pure (buildBVar (← copyNat i))
    | .fvar _ | .mvar _ => throw "copy: free variable"
    | .sort l => do pure (buildSort (← copyLevel l))
    | .const n ls => do pure (buildConst (← copyName n) (← copyList copyLevel ls))
    | .app f a => do pure (buildApp (← copyExpr f) (← copyExpr a))
    | .lam n t b _ => do pure (buildLam (← copyName n) (← copyExpr t) (← copyExpr b))
    | .forallE n t b _ => do pure (buildForall (← copyName n) (← copyExpr t) (← copyExpr b))
    | .letE n t v b _ => do
      pure (buildLet (← copyName n) (← copyExpr t) (← copyExpr v) (← copyExpr b))
    | .lit (.natVal i) => do pure (buildLit (.natVal (← copyNat i)))
    | .lit (.strVal s) => pure (buildLit (.strVal (copyString s)))
    | .mdata _ b => copyExpr b
    | .proj n i b => do pure (buildProj (← copyName n) (← copyNat i) (← copyExpr b))
  modify fun s => { s with exprs := s.exprs.insert key c }
  return c

/-- The copy of a constant; `none` for unsafe and partial ones, which the
replay skips. A safe constant that uses one is then refused as unknown. -/
unsafe def copyConstant (ci : ConstantInfo) : Copy (Option ConstantInfo) := do
  if ci.isUnsafe || ci.isPartial then return none
  let name ← copyName ci.name
  let levelParams ← copyList copyName ci.levelParams
  let type ← copyExpr ci.type
  let names := copyList copyName
  match ci with
  | .axiomInfo _ => return some <| .axiomInfo { name, levelParams, type, isUnsafe := false }
  | .defnInfo v =>
    let hints := match v.hints with
      | .opaque => buildOpaque ()
      | .abbrev => buildAbbrev ()
      | .regular h => buildRegular h
    let value ← copyExpr v.value
    return some <| .defnInfo
      { name, levelParams, type, value, hints, safety := .safe, all := ← names v.all }
  | .thmInfo v =>
    return some <| .thmInfo
      { name, levelParams, type, value := ← copyExpr v.value, all := ← names v.all }
  | .opaqueInfo v =>
    let value ← copyExpr v.value
    return some <| .opaqueInfo
      { name, levelParams, type, value, isUnsafe := false, all := ← names v.all }
  | .quotInfo _ => throw "copy: quotient constant"
  | .inductInfo v =>
    return some <| .inductInfo
      { name, levelParams, type, numParams := ← copyNat v.numParams,
        numIndices := ← copyNat v.numIndices, all := ← names v.all, ctors := ← names v.ctors,
        numNested := ← copyNat v.numNested, isRec := v.isRec, isUnsafe := false,
        isReflexive := v.isReflexive }
  | .ctorInfo v =>
    return some <| .ctorInfo
      { name, levelParams, type, induct := ← copyName v.induct, cidx := ← copyNat v.cidx,
        numParams := ← copyNat v.numParams, numFields := ← copyNat v.numFields,
        isUnsafe := false }
  | .recInfo v =>
    let rules ← copyList (xs := v.rules) fun r => do
      return { ctor := ← copyName r.ctor, nfields := ← copyNat r.nfields, rhs := ← copyExpr r.rhs }
    return some <| .recInfo
      { name, levelParams, type, all := ← names v.all, numParams := ← copyNat v.numParams,
        numIndices := ← copyNat v.numIndices, numMotives := ← copyNat v.numMotives,
        numMinors := ← copyNat v.numMinors, rules, k := v.k, isUnsafe := false }

/-- The artifact's imports and its safe constants, all new objects. A name
listed twice is refused: the import merges such constants, and leanchecker
replays only one of them. -/
unsafe def copyModule (data : ModuleData) :
    BaseIO (Except String (Array Name × Std.HashMap Name ConstantInfo)) :=
  let copy : Copy (Array Name × Std.HashMap Name ConstantInfo) := do
    if data.isModule || data.constNames.size != data.constants.size then
      throw "constants: malformed module data"
    let imports ← data.imports.mapM fun i => copyName i.module
    let mut seen : NameSet := {}
    let mut out := {}
    for n in data.constNames, ci in data.constants do
      let n ← copyName n
      if n != (← copyName ci.name) || seen.contains n then
        throw "constants: duplicate or misnamed constant"
      seen := seen.insert n
      if let some c ← copyConstant ci then out := out.insert n c
    return (imports, out)
  (copy.run' {}).run

/-- Which of the three allowed places declares `n`: `base` holds the prelude
and `Init`, `added` the copied artifact. -/
def origin (base : Environment) (isInit : Name → Bool) (prelude : Name)
    (added : Std.HashMap Name ConstantInfo) (n : Name) : Option String :=
  match base.getModuleIdxFor? n with
  | some i => do
    let m ← base.header.moduleNames[i.toNat]?
    if m == prelude then some "prelude" else if isInit m then some "init" else none
  | none => if added.contains n then some "artifact" else none

def kernelStatus : Kernel.Exception → String
  | .deterministicTimeout | .excessiveMemory | .deepRecursion | .interrupted => "limit"
  | _ => "error"

unsafe def main (args : List String) : IO UInt32 := do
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
  let artifactFile ← findOLean artifact.toName
  let (data, _) ← readModuleData artifactFile
  let (imports, added) ← match ← copyModule data with
    | .error e => return ← fail "error" e
    | .ok copied => pure copied
  for m in imports do
    unless isInit m || m == pm do
      return ← fail "error" s!"import closure: unexpected module {m}"
  let base ← importModules ((imports.push pm).map ({ module := · })) {}
  if let .error e := closure base isInit pm then return ← fail "error" e
  let env ← try
      pure (Environment.ofKernelEnv (← base.toKernelEnv.replay added))
    catch e => return ← fail "error" s!"kernel rejected the copy: {e}"
  -- Provenance: the path the same module search resolves for each module
  -- that is not `Init` (the prelude and the artifact), for the caller to
  -- check against the frozen copies.
  IO.println s!"MODULE {pm} {← findOLean pm}"
  IO.println s!"MODULE {artifact.toName} {artifactFile}"
  let thmName := thm.toName
  let some ci := env.find? thmName | fail "error" s!"unknown theorem {thm}"
  unless added.contains thmName && (base.find? thmName).isNone do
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
        let some o := origin base isInit pm added a
          | return ← fail "error" "axiom of unknown origin"
        lines := lines.push s!"AXIOM {o} {a}"
      for l in lines do IO.println l
      IO.println "STATUS ok"
      return 0
