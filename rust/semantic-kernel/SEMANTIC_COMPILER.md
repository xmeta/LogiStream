# Phase 2a: semantic-atom-v1 candidate

Scope: one explicit finite ground binary atom, compiled against a caller-selected
admitted typed-ground-v1 context. This is a research vertical slice, not a
general Lojban parser, meaning recognizer, or world-fact validator.

## Input contract

The caller explicitly chooses Format::Structured or Format::ControlledLojban.
Input is a complete UTF-8 string; input byte count is checked before parsing.
No trimming, normalization, automatic detection, partial input or recovery.

- Structured: `predicate(x,y)`, predicate exactly ancestor, likes, parent,
  or prami. Tokens follow existing ASCII `[a-z][a-z0-9_]*` contract.
- ControlledLojban: exactly `la .x. prami la .y.` or
  `la .x. se prami la .y.`, with single ASCII spaces as shown.
  The second swaps the two canonical arguments. These are synthetic identifier
  aliases matching the existing Python semantic_core.py canonical reference.
  Identifiers are not a claim of well-formed real Lojban cmene.
  No additional predicates, morphology, scope, negation, quantification,
  tense, multiple clauses or general argument tags are supported.

Lexical source: existing original repository Python alias and Phase 1
predicate enumeration; no external dictionary or natural-language inference.
Exact schema signature and constant sorts must be admitted in the selected
context; no implicit constants, subtyping, lexical invention or coercion.
Invalid/unhandled input returns an explicit CompileError; never a partial atom
or NONDERIVED. Input cap measures bytes of the supplied string, not its backing
allocation, total memory, or wall time.

## Trust boundary

compile produces a CompiledAtom with exact source string, format, canonical
Atom and immutable typed context binding. It does not assert a proposition.
commit requires an explicit caller Add/Delete decision and the same structural
context, then uses existing atomic typed revision; rejected edits leave
knowledge unchanged. This is an API distinction, not user authentication or
evidence of real-world truth. evaluate checks context, invokes the producer and
independent Phase 1 verifier with separate budgets; Verified is relative to
the admitted knowledge, Nonderived means absent from the finite least model,
Unknown is stale context, exhaustion or rejected candidate. Negative answers
are not certificates of explicit negation.

### Caller-supplied atoms

`Atom::new` checks token syntax, not the typed context's signatures, constants
or sorts. `derive(k.snapshot(), &atom, limits)` is the ground entry point: it
can return `Nonderived` even for an atom that is not valid in the typed
context. `TypedKnowledge::verify` checks one proof against the exact caller
atom and context. Its `false` means the proof was not accepted, not that the
atom was shown to be nonderivable.

For a typed answer to a caller-selected atom, use
`compile(k, Format::Structured, &atom.as_text(), cap)` before `evaluate`.
Keep compile errors separate from `Nonderived` and `Unknown`. This checks the
supplied atom; it does not tie it to any original utterance.

For example, fix `Prami: [Person, Person]`, `a,b: Person`, `o: Object`, no
constant `z`, the single Prami fact `prami(a,b)`, and no rules deriving Prami:

| Complete source | Caller atom (Structured) | Typed result |
|---|---|---|
| `la .b. prami la .a.` | `prami(b,a)` | `Nonderived` with sufficient budget |
| `la .b. prami la .z.` | `prami(b,z)` | `CompileError::UnknownConstant` |
| `la .b. prami la .o.` | `prami(b,o)` | `CompileError::TypeMismatch` |

Direct ground search returns `Nonderived` for all three callers. Prefixing
the first source with `xu ` returns `CompileError::Syntax`; separately supplying
`prami(b,a)` does not make that source parse.

## External interface inventory (not adoption)

Fixed main README/manifests inspected 2026-12-12:
- lojban_peg_rs 8fcaae28478b608e4e8eca8e7c792a6a45c35545: AST event/rule-name
  API and byte spans; Cargo declares MIT, tracked license text not found at
  inspected tree. Full rights, grammar provenance and API compatibility not
  established. Require full consumption, no resource error or truncated AST.
- lojban-lexigen 4953d50c0076aca2d27a4e4484378c3864e0b2b5: root MIT for original
  code; separate dictionary/model rights and admitted lexical signatures
  still matter. No unapproved vocabulary accepted.
- lojban-proof e9b6c912d9b079fb1134e4648cad09e42579c70d: M0 typed closed
  implicational checker, not general Lojban or native Horn verifier;
  tracked license text not found at inspected tree. Separate rights and
  checked calculus translation required.

No external source/data/dependency copied, linked or imported in this slice.
Owner policy and Phase 1 accepted semantics unchanged.

## Evaluation protocol (proposal before independent held-out evaluation)

Development regression tests are visible to implementer and not held-out.
They cover all ordered pairs of three synthetic people in three forms,
strict malformed/unsupported/type rejection, byte limits, explicit revision,
same-version changed context, stale proof, downstream rule and exhaustion.

For independent evaluation, freeze annotation, in-scope grammar/signature,
input corpus, expected canonical atoms, accepted/rejected cases, expected
query results and thresholds before evaluation. Use disjoint independently
authored held-out cases, managed by reviewer; no private corpus committed
to public repo without authorization. Proposed first-slice acceptance:
100% exact canonical IR among in-scope cases, zero incorrect accepted
interpretations, zero accepted out-of-scope/ill-typed cases, and 100% correct
downstream status under declared sufficient budgets, including abstention
on unsupported cases. These strict finite-contract criteria are not general
natural-language accuracy thresholds. Count all submitted inputs, not only
accepted ones; report coverage, incorrect acceptance (all-input and accepted
denominators), abstention and whole-denominator correct outcome, with raw
counts and 95% Wilson intervals for nonempty denominators. State corpus
selection and dependence limitations; no generalization claim from synthetic
fixtures. If categories are empty, report not measured rather than success.
Phase 2 #13 remains open until independent evaluation and broader integration
scope are adjudicated. No self-approval.
