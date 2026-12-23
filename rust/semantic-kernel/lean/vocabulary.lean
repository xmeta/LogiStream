/-
Vocabulary of the pinned toolchain for the artifact source check of #73
stage 2b-2 (docs/lean-admission-contract.md). Prints, for an environment that
imports only `Init` (all a prelude or an artifact can import), every reserved
token that contains an ASCII letter and every word that can start a tactic.
Scoped syntax is activated for all namespaces, because `open` can activate it.
Other parser categories are covered only through their reserved tokens; their
non-reserved words (`&"..."`) are not listed.
The output is kept in `vocabulary-v4.36.0.txt`; a test compares the two, so a
toolchain change cannot add a keyword or tactic unnoticed.
Usage: lean --run vocabulary.lean
-/
import Lean
open Lean Parser

unsafe def load : IO Environment := do
  enableInitializersExecution
  importModules #[{ module := `Init }] {} (loadExts := true)

unsafe def main : IO Unit := do
  initSearchPath (← findSysroot)
  let mut env ← load
  for ns in env.getNamespaces.toList do
    for ext in ← scopedEnvExtensionsRef.get do
      env := ext.activateScoped env ns
  let mut out : Array String := #[]
  for t in (getTokenTable env).values do
    if t.any Char.isAlpha then out := out.push s!"token {t.trimAscii}"
  let some cat := (parserExtension.getState env).categories.find? `tactic
    | throw (IO.userError "no tactic category")
  -- A tactic parser that is not indexed by its first word would be missing here.
  unless cat.tables.leadingParsers.isEmpty do
    throw (IO.userError "unindexed tactic parser")
  for (n, _) in cat.tables.leadingTable.toList do
    let w := n.toString (escape := false)
    -- `ident` indexes tactics that start with any identifier; it is not a word.
    if w != "ident" && w.any Char.isAlpha then out := out.push s!"tactic {w}"
  for l in out.qsort (· < ·) do IO.println l
