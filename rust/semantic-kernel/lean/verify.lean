/-
Independent recheck for #73 stage 2 (docs/lean-admission-contract.md, audit
step 4). Run with `lean --run verify.lean <args>`. This file imports only
`Lean`; the prelude and the artifact are loaded at run time as data with
`importModules`, so no macro, syntax extension or initializer of the
artifact runs here, and nothing the artifact declares can change how this
file is parsed.

Arguments: <maxHeartbeats> <prelude> <artifact> <theorem> <check>
           (<pred> <arg> <arg>)+   -- hypotheses in order, query last.
Output, one item per line: `AXIOM <name>`, then `STATUS <ok|error|limit>`
and an optional `ERROR <text>`.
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

def kernelStatus : Kernel.Exception → String
  | .deterministicTimeout | .excessiveMemory | .deepRecursion | .interrupted => "limit"
  | _ => "error"

def main (args : List String) : IO UInt32 := do
  let fail (status msg : String) : IO UInt32 := do
    IO.println s!"STATUS {status}"
    IO.println s!"ERROR {msg.replace "\n" " "}"
    return 0
  let beats :: prelude :: artifact :: thm :: check :: spec := args
    | fail "error" "usage"
  let some beats := beats.toNat? | fail "error" "heartbeats"
  let pm := prelude.toName
  let some ty := expected pm spec | fail "error" "statement"
  initSearchPath (← findSysroot)
  let env ← importModules #[{ module := pm }, { module := artifact.toName }] {}
  let thmName := thm.toName
  let some ci := env.find? thmName | fail "error" s!"unknown theorem {thm}"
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
      for a in axs.qsort Name.lt do IO.println s!"AXIOM {a}"
      IO.println "STATUS ok"
      return 0
