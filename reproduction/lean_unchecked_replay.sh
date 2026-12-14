#!/usr/bin/env bash
# #73 stage 2a, L17: an artifact that adds a theorem to the environment
# without kernel checking (elaboration-time code). Compilation succeeds and
# the run-time recheck alone (rust/semantic-kernel/lean/verify.lean) reads
# the forged declaration as given; only the kernel replay with leanchecker
# rejects it. This is why the executor treats a failed replay as Invalid.
# The Rust executor refuses `import Lean` in artifacts already, so this case
# is reproduced here with the tools directly.
# Usage: LOGISTREAM_LEAN_TOOLCHAIN=<toolchain dir> bash reproduction/lean_unchecked_replay.sh
set -euo pipefail
T="${LOGISTREAM_LEAN_TOOLCHAIN:?set LOGISTREAM_LEAN_TOOLCHAIN}"
VERIFY="$(cd "$(dirname "$0")/.." && pwd)/rust/semantic-kernel/lean/verify.lean"
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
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
out="$(run lean --run "$VERIFY" 200 $M Proofs.Forged Proofs.q Chk.check ancestor c_a c_b)"
echo "recheck alone: $(echo "$out" | tr '\n' ' ')"
grep -q '^STATUS ok$' <<<"$out" || { echo "expected the recheck alone to be fooled"; exit 1; }
if run leanchecker $M Proofs.Forged; then
  echo "FAIL: leanchecker accepted the forged declaration"; exit 1
fi
echo "replay: rejected (as required)"
