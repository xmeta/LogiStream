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
