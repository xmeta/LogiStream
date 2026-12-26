#!/usr/bin/env bash
# #73 stage 2a, L17: an artifact that adds a theorem to the environment
# without kernel checking (elaboration-time code). Compilation succeeds and
# the run-time recheck alone (rust/semantic-kernel/lean/verify.lean) reads
# the forged declaration as given (it is refused there only because the
# artifact imports `Lean`, outside the allowed closure); the kernel replay
# with leanchecker rejects the declaration itself. Both fail closed.
# Second case (L22): a theorem resting on an axiom placed in an extra module that
# the artifact imports. Replaying only the prelude and the artifact would not
# reach it, so the recheck must refuse the import closure itself.
# The Rust executor refuses `import Lean`, extra imports and code-running
# commands in artifacts already, so these cases are reproduced here with the
# tools directly.
# Usage: LOGISTREAM_LEAN_TOOLCHAIN=<toolchain dir> bash reproduction/lean_unchecked_replay.sh
set -euo pipefail
T="${LOGISTREAM_LEAN_TOOLCHAIN:?set LOGISTREAM_LEAN_TOOLCHAIN}"
VERIFY="$(cd "$(dirname "$0")/.." && pwd)/rust/semantic-kernel/lean/verify.lean"
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
# Exact Init module names from the pinned manifest, as the executor passes them.
INITS="$W/init-modules.txt"
sed -n 's#^[0-9a-f]*  lib/lean/\(Init.*\)\.olean$#\1#p' \
  "$(dirname "$VERIFY")/toolchain-v4.36.0-x86_64-linux.sha256" | tr / . > "$INITS"
M=LogiStream.T1.Ul17
mkdir -p "$W/LogiStream/T1" "$W/Proofs"
cat > "$W/LogiStream/T1/Ul17.lean" <<LEAN
namespace $M
inductive C : Type where
  | c_a
  | c_b
opaque ancestor : C → C → Prop
opaque parent : C → C → Prop
axiom ax_0 : $M.parent $M.C.c_a $M.C.c_b
end $M
LEAN
cat > "$W/Proofs/Forged.lean" <<LEAN
import $M
import Lean
open Lean in
run_cmd do
  let ty := mkApp2 (mkConst \`$M.ancestor) (mkConst \`$M.C.c_a) (mkConst \`$M.C.c_b)
  let decl := Declaration.thmDecl
    { name := \`Proofs.q, levelParams := [], type := ty, value := mkConst \`$M.ax_0 }
  match (← getEnv).addDeclCore 0 0 decl none (doCheck := false) with
  | .ok env => setEnv env
  | .error _ => throwError "unexpected"
LEAN
run() { (cd "$W" && env -i PATH="$T/bin" LEAN_PATH="$W:$T/lib/lean" "$@"); }
run lean -o LogiStream/T1/Ul17.olean LogiStream/T1/Ul17.lean
run lean -o Proofs/Forged.olean Proofs/Forged.lean
echo "compile: ok (forged Proofs.q : ancestor a b := ax_0)"
out="$(run lean --run "$VERIFY" "$INITS" 200 $M Proofs.Forged Proofs.q Chk.check ancestor c_a c_b)"
echo "recheck: $(echo "$out" | tr '\n' ' ')"
grep -q '^ERROR import closure' <<<"$out" || { echo "FAIL: import Lean not refused"; exit 1; }
if run leanchecker $M Proofs.Forged; then
  echo "FAIL: L17.replay accepted (rc=0)"; exit 1
else
  l17_replay_status=$?
fi
echo "L17.replay rc=$l17_replay_status"

# L22: forged module outside the closure, imported by an innocent artifact.
mkdir -p "$W/Evil"
# Evil.M is harmless here (a correct proof, no `Lean`), so the refusal below
# comes from the closure rule alone, whatever the extra module contains.
printf 'import %s\naxiom Evil.ax : %s.ancestor .c_a .c_b\ntheorem Evil.q : %s.ancestor .c_a .c_b := Evil.ax\n' "$M" "$M" "$M" > "$W/Evil/M.lean"
printf 'import %s\nimport Evil.M\ntheorem Proofs.q : %s.ancestor .c_a .c_b := Evil.q\n' "$M" "$M" > "$W/Proofs/Extra.lean"
# Keep separate call sites so Bash can identify each L22 compile by line number.
(cd "$W" && env -i PATH="$T/bin" LEAN_PATH="$W:$T/lib/lean" lean -o Evil/M.olean Evil/M.lean)
(cd "$W" && env -i PATH="$T/bin" LEAN_PATH="$W:$T/lib/lean" lean -o Proofs/Extra.olean Proofs/Extra.lean)
run leanchecker $M Proofs.Extra
echo "replay of prelude and artifact only: ok (Evil.M is not replayed)"
out="$(run lean --run "$VERIFY" "$INITS" 200 $M Proofs.Extra Proofs.q Chk.check ancestor c_a c_b)"
echo "recheck: $(echo "$out" | tr '\n' ' ')"
grep -q '^ERROR import closure: unexpected module Evil.M' <<<"$out" || { echo "FAIL: import closure not refused"; exit 1; }
echo "recheck: import closure refused (as required)"

# L4/L23: an artifact axiom whose printed name starts with a prelude axiom's.
# `Name.toString` leaves a name with `✝` unescaped, so a line-based reader once
# took `«<prelude>.ax_0⏎✝»` for `ax_0`. The kernel accepts any axiom, so only
# the recheck can refuse it.
printf 'import %s\naxiom «%s.ax_0\n✝» : %s.ancestor .c_b .c_a\ntheorem Proofs.q : %s.ancestor .c_b .c_a := «%s.ax_0\n✝»\n' \
  "$M" "$M" "$M" "$M" "$M" > "$W/Proofs/Name.lean"
run lean -o Proofs/Name.olean Proofs/Name.lean
run leanchecker $M Proofs.Name
echo "replay: ok (an axiom needs no proof)"
out="$(run lean --run "$VERIFY" "$INITS" 200 $M Proofs.Name Proofs.q Chk.check ancestor c_b c_a)"
echo "recheck: $(echo "$out" | tr '\n' ' ')"
grep -q '^ERROR axiom name is not plain' <<<"$out" || { echo "FAIL: disguised axiom not refused"; exit 1; }
if grep -q '^AXIOM' <<<"$out"; then echo "FAIL: disguised axiom listed"; exit 1; fi

# L22/L23: a well-formed `.olean`, written directly, that lists `Proofs.q` as a
# theorem with a wrong proof and again as an axiom. The import merges the two
# and leanchecker replays only the axiom, so it passes; the recheck must refuse.
cat > "$W/forge.lean" <<LEAN
import Lean
open Lean
def main (args : List String) : IO Unit := do
  let q := \`Proofs.q
  let ty := mkApp2 (mkConst \`$M.ancestor) (mkConst \`$M.C.c_b) (mkConst \`$M.C.c_a)
  let thm := ConstantInfo.thmInfo
    { name := q, levelParams := [], type := ty, value := mkConst \`$M.ax_0 }
  let ax := ConstantInfo.axiomInfo { name := q, levelParams := [], type := ty, isUnsafe := false }
  saveModuleData args.head! \`Proofs.Twice
    { isModule := false, imports := #[{ module := \`Init }, { module := \`$M }],
      constNames := #[q, q], constants := #[thm, ax], extraConstNames := #[], entries := #[] }
LEAN
run lean --run forge.lean Proofs/Twice.olean
run leanchecker $M Proofs.Twice
echo "replay: ok (the wrong proof is not checked)"
out="$(run lean --run "$VERIFY" "$INITS" 200 $M Proofs.Twice Proofs.q Chk.check ancestor c_b c_a)"
echo "recheck: $(echo "$out" | tr '\n' ' ')"
grep -q '^ERROR constants: duplicate' <<<"$out" || { echo "FAIL: duplicate constant not refused"; exit 1; }
echo "recheck: disguised axiom and duplicate constant refused (as required)"

# L22: a well-formed `.olean` whose terms store wrong cached data. The type of
# `Proofs.U` claims to have no level parameters, so the kernel never
# instantiates it, `Type : Type` follows, and `False` is proved with no axiom.
# leanchecker maps the same file and accepts it; the recheck checks a copy.
sed "s/PRELUDE/$M/g" > "$W/flag.lean" <<'LEAN'
import Lean
import PRELUDE
open Lean
unsafe inductive Fake | a | b | c | sort (u : Level) (d : UInt64)
unsafe def forge (l : Level) : Expr :=
  let e := mkSort l
  unsafeCast (Fake.sort l ((show UInt64 from e.data) &&& (~~~ ((1:UInt64) <<< 43))))
@[implemented_by forge] opaque forged (l : Level) : Expr := mkSort l
run_cmd
  let w := mkLevelParam `w
  let ty := forged (.succ (.succ w))
  let d := Declaration.defnDecl { name := `Proofs.U, levelParams := [`w], type := ty, value := mkSort (.succ w), hints := .abbrev, safety := .safe }
  match (← getEnv).addDeclCore 0 0 d none with
  | .ok e => setEnv e
  | .error e => throwError e.toMessageData {}
set_option autoImplicit false
universe w
abbrev Proofs.V : Type (w+1) := Proofs.U.{w+1}
inductive Proofs.Tree : Type (w+1)
  | mk (α : Proofs.V.{w}) (f : α → Proofs.Tree) : Proofs.Tree
def Proofs.t : Proofs.Tree.{w} := .mk Proofs.Tree.{w} (fun x => x)
theorem Proofs.irr (x : Proofs.Tree.{w}) : x = Proofs.t.{w} → False :=
  Proofs.Tree.rec (motive := fun x => x = Proofs.t.{w} → False)
    (fun α f ih h =>
      have k : Proofs.Tree.rec (motive := fun _ => Prop) (fun α f _ => ∃ a, f a = Proofs.t.{w}) (Proofs.Tree.mk α f) :=
        Eq.mpr (congrArg (fun z => Proofs.Tree.rec (motive := fun _ => Prop) (fun α f _ => ∃ a, f a = Proofs.t.{w}) z) h) 
          (show ∃ a : Proofs.Tree.{w}, a = Proofs.t.{w} from ⟨Proofs.t.{w}, rfl⟩)
      match (show ∃ a, f a = Proofs.t.{w} from k) with
      | ⟨a, e⟩ => ih a e) x
theorem Proofs.q : PRELUDE.ancestor .c_b .c_a := (Proofs.irr.{0} Proofs.t.{0} rfl).elim
run_cmd
  let env ← getEnv
  let cs := env.constants.map₂.toList.filter fun (n, c) => (`Proofs).isPrefixOf n && !c.isUnsafe && !c.isPartial
  let cs := cs.toArray
  saveModuleData "Proofs/Flag.olean" `Proofs.Flag
    { isModule := false, imports := #[{ module := `Init }, { module := `PRELUDE }],
      constNames := cs.map (·.1), constants := cs.map (·.2), extraConstNames := #[], entries := #[] }
LEAN
run lean flag.lean

# L22: the same proof with honest stored data, but `Proofs.U` hides its level
# parameter in an "empty" list that has elements: Lean code reads `[]`, the
# kernel reads a cons.
cat > "$W/nil.lean" <<'LEAN'
import Lean
open Lean
unsafe inductive Fake | nil (h : Level) (t : List Level)
unsafe def main : IO Unit := do
  let (m, _) ← readModuleData "Proofs/Flag.olean"
  let w := mkLevelParam `w
  let t := ConstantInfo.defnInfo
    { name := `Proofs.T, levelParams := [`w], type := mkSort (.succ (.succ (.succ w))),
      value := mkSort (.succ (.succ w)), hints := .abbrev, safety := .safe, all := [`Proofs.T] }
  let cs := m.constants.map fun
    | .defnInfo v =>
      if v.name == `Proofs.U then
        .defnInfo { v with type := mkConst `Proofs.T (unsafeCast (Fake.nil w [])) }
      else .defnInfo v
    | c => c
  saveModuleData "Proofs/Nil.olean" `Proofs.Nil
    { m with constNames := m.constNames.push `Proofs.T, constants := cs.push t }
LEAN
run lean --run nil.lean

# L4/L22: an axiom whose name compares equal to `String` in a `NameSet`, but
# not in the kernel, so the axiom list once skipped it.
sed "s/PRELUDE/$M/g" > "$W/twin.lean" <<'LEAN'
import Lean
open Lean
unsafe inductive Fake | anonymous (p : Name) (s : String) (hash : UInt64)
unsafe def forge (_ : Unit) : Name := unsafeCast (Fake.anonymous .anonymous "zz" 1723)
@[implemented_by forge] opaque forged (_ : Unit) : Name
def main : IO Unit := do
  let twin := Name.str (forged ()) "String"
  let ty := mkApp2 (mkConst `PRELUDE.ancestor) (mkConst `PRELUDE.C.c_b) (mkConst `PRELUDE.C.c_a)
  let ax := ConstantInfo.axiomInfo { name := twin, levelParams := [], type := ty, isUnsafe := false }
  let thm := ConstantInfo.thmInfo
    { name := `Proofs.q, levelParams := [], type := ty, all := [`Proofs.q],
      value := mkApp (mkLambda `h .default (mkConst `String) (mkConst twin)) (mkStrLit "a") }
  saveModuleData "Proofs/Twin.olean" `Proofs.Twin
    { isModule := false, imports := #[{ module := `Init }, { module := `PRELUDE }],
      constNames := #[twin, `Proofs.q], constants := #[ax, thm], extraConstNames := #[],
      entries := #[] }
LEAN
run lean --run twin.lean

for m in Flag Nil Twin; do
  run leanchecker $M Proofs.$m
  echo "Proofs.$m replay: ok (the kernel trusts the stored data)"
  out="$(run lean --run "$VERIFY" "$INITS" 200000 $M Proofs.$m Proofs.q Chk.check ancestor c_b c_a)"
  echo "recheck: $(echo "$out" | tr '\n' ' ')"
  grep -q '^ERROR kernel rejected the copy' <<<"$out" || { echo "FAIL: Proofs.$m not refused"; exit 1; }
done
echo "recheck: forged stored data refused (as required)"
