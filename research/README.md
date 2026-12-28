# Research registry / #104

`registry.json` schema v2 is a versioned initial registry for selected
current-status claims. The six sections (architecture, hypotheses, claims,
experiments, acceptance, paper_mapping) form one JSON document to keep
cross-reference changes atomic. JSON avoids adding a YAML parser dependency.
The historical paper and results are not rewritten. The Japanese [integrated v0.2 draft](../docs/LogiStream_Paper_v02_ja.md)
is now the mapped document; the earlier [status supplement](../docs/LogiStream_Research_Status.md) is a historical bridge. Neither is a formally accepted or independently peer-reviewed paper.

Architecture version records (separate from research acceptance): [architecture versions](architecture_versions/README.md).

Run from the repository root, with Python 3.13 and no third-party dependencies:

```sh
python -m reproduction.verify_research_registry
python -m unittest tests.test_research_registry -v
```

## Evidence contract

Keep stable IDs and distinguish research-hypothesis decisions from component
implementation/adoption status. A `RESULT_REPORT` must pin at least one
result artifact under `results/`; a `PLAN` can document a prospective
protocol but cannot by itself support an experimental decision, observation
or adoption. The selected result set is not an exhaustive inventory of
all raw rows, trained weights, logs, or external inputs.

A report's `snapshot` records the repository observed at registration,
not the experiment's execution commit. Each report and selected artifact
is pinned by its exact Git blob SHA. Artifact `execution_commit` and
`version_source` distinguish:

* `RESULT_HEAD`: a full commit recorded in the artifact's top-level JSON
  `head`, verified by the gate.
* `REPORT`: a commit resolved from an execution identifier cited in the
  pinned report. The reviewed REPORT_EXECUTIONS contract in the validator
  fixes evidence ID, report path, artifact path and resolved full commit for
  each of the nine current REPORT artifacts. Registry-only swaps, omissions,
  and downgrades to UNRECORDED fail. Full citations require all 40 digits;
  only genuinely short citations permit seven-digit matching. New REPORT
  pairs require checking the original report's artifact association and
  resolving its cited commit. Offline checks do not establish live commit
  existence or ancestry.
* `UNRECORDED`: no verified execution commit recorded for this artifact;
  the field must be null. In particular, do not substitute the observed
  snapshot or a planning/selection commit for the execution commit.

While A-DIRECT is ACCEPTED, its acceptance and the OBSERVED LS-DIRECT
claim must both cite E-PHASE5 (docs/phase5.md). Keep the original and reviewed
integration runs as RESULT_HEAD records at their reviewed execution commits.
Additional citations are allowed; another result for A-DIRECT alone is not
the Phase 5 acceptance report. This checks references, not approval or adoption
of any other component.

A non-null decision binds a pinned JSON artifact's top-level status to a
specific hypothesis referencing that report. Stage B (#55) has a mandatory
contract: E-STAGEB must bind results/stage-b/decision.json to H-CD, and LS-CD
must retain that hypothesis and evidence reference. Stage C (#56) likewise binds
E-STAGEC / results/stage-c/decision.json / H-DEPTH / LS-DEPTH, and the binding
experiment binds E-BINDING / results/binding-v1.json / H-BINDING / LS-BINDING.
These three claim IDs must retain their respective hypothesis and evidence
even if another hypothesis has the same status. Additional citations are
allowed. This does not promote a decision to component adoption. Other experiments
may add explicit contracts. This is a status consistency check, not a fresh
statistical analysis.

CI checks current bytes against pinned Git blob SHA, not the existence or
ancestry of the referenced snapshot. Use a clean LF checkout for byte-exact
comparison. If a report changes, review the change, retain its previous
committed version and update the pin and affected claims explicitly. Do not
silently overwrite prior experimental results. Keep separately recorded source
hashes, environments and commands in their reports; this initial registry
does not yet normalize all such metadata or recompute their claims.

### Optional local snapshot audit

```sh
python -m reproduction.audit_research_snapshots
```

Run this separately from the default registry check, from the existing trusted
checkout. Without options it checks registered reports only, as before.

To check the registered result artifacts as well, opt in:

```sh
python -m reproduction.audit_research_snapshots --check-results
```

Both modes compare paths, regular-file modes and exact Git blob IDs in the
registered snapshot using local object metadata only. They do not check the
artifact's execution commit, fetch objects or read blob contents, change Git
settings or establish authenticity.
Partial/promisor checkouts are refused, even if the particular objects happen
to be present. A shallow checkout can only pass if it has every needed object.

- **PASS (0):** every selected registration matches its snapshot tree and local
  blob type. By default only reports are selected; `--check-results` also checks
  result artifact paths and IDs.
- **FAIL (1):** invalid registration, an absent or mismatching path
  in a resolved tree, a non-regular file, or a confirmed wrong object type.
- **INCOMPLETE (2):** local Git or a required commit, tree or blob object is
  unavailable, or a command timed out. This does not count as a successful
  audit or fall back to comparing only the working-tree file. Default shallow
  CI is unchanged.

## Paper and acceptance contract

Issue numbers are positive unique identifiers within each record; the offline
gate does not check live GitHub status. Policy and unexecuted proposals may
reference Issues rather than result evidence. Update the mapped Markdown
marker, status and exact claim sentence alongside each registry change.
A green gate is not proof of scientific truth, complete paper coverage,
genuine independent approval or formal acceptance. Unmapped prose remains
subject to semantic review. Do not adopt untested mechanisms based on this
registry.

Retain the exact-head CI / independent reviewer / main regression / Issue
synchronization contract. The full revised paper and comprehensive claim
mapping remain follow-up work under #104.

## Generated paper tables and historical inventory

`python -m reproduction.render_paper_tables` verifies ten selected table groups against registry-pinned results. `--write` updates only the delimited table blocks of the integrated draft; no raw result is changed. Run the same checks in CI. The source units and denominators are stated in the paper. The TABLE_PLACEMENT contract binds every table to its numbered section and claim heading/anchor range; both check and write reject complete block swaps or relocation to another claim or section. Non-generated prose and old tables still require semantic/numeric review.

`historical_inventory.json` pins v0.1 and inventories its 19 numbered propositions and 17 initial experiment subsections. All are `NOT_REASSESSED`: inventory coverage and verbatim preservation of inherited §4–8.4 and §10.1–10.17 are checked, but this is not a new proof or exhaustive claim-by-claim scientific audit. Changes to those inherited spans require an explicit migration of the preservation contract, not silent rewriting.

## Read-only numerical audit of inherited tables

`python -m reproduction.audit_historical_tables` checks selected numerical
tables from v0.1 §§10.2, 10.4–10.5, 10.7–10.15 against 11 separately pinned
archived result files (`historical_results.json`). It checks explicit row
identity, units/formatting, column order, counts and reported precision; for
gate and recurrence experiments it aggregates the saved seed rows. It also
checks the inherited sections in the current draft against the historical
paper. It never rewrites the historical paper, current paper or results.
The CPU timing table is checked against the archived timing, not remeasured.
These are additional checks of 16 selected tables, distinct from the ten
generated current-result tables. Untested prose values, the separate
evidence-audit table (§10.14), theoretical cost table (§10.4), and §10.16–10.17
transition/subspace tables are not covered. This is an audit of archived
numerical correspondence, not an independent rerun or proof of the claims.
The archive snapshot pins do not assert that it was the experiment's
execution commit. No historic evidence is silently revised to pass the gate.

## Shared rows and HME

The checked-rows table group recomputes the PATO half-time and heap criteria
from the ordered trials and checks the decision against H-ROWS. Its two tables
separate normal timings from deliberate evidence omissions. No external
ontology files are fetched by the offline checks.

E-HME pins the [proposal](../docs/hme.md). Its JSON block binds six hypotheses
to #107–110, #57 and #56. Source metadata is transcribed from #107 and does
not certify possession or verification of the PDF. Update the plan, its blob
pin and the gate together when a study is registered. Keep the null manifest
and result fields until then. The pure eligibility checks in hme_gate.py do
not establish an experimental decision or an adoption.

## Roadmap aliases (#104, #123)

[roadmap.json](roadmap.json) indexes the twelve existing [#123](https://github.com/xmeta/LogiStream/issues/123)
questions by their original aliases and Issue numbers. They are not twelve
new hypotheses or twelve children of #123. Join on Issue number to
[issue_relationships.json](issue_relationships.json): seven mandatory edges,
nine restricted to the named research scope and three integration-only edges.
Use both offline gates: the registry checks these required links and exact
conditions; the relationship gate checks graph structure and cycles.

For every alias, `context` lists only the architecture, hypothesis and claim
IDs whose own `issues` array explicitly includes its Issue. No inherited or
inferred links. Empty means no direct match, not absence of work. Follow
claim IDs into `paper_mapping` for the actual claims. For example, R02
references LS-BINDING, whose limited refutation does not decide R02.

The common PROPOSED / UNRESOLVED / PENDING fields refer only to the full
questions. They assert neither implementation nor non-implementation,
experiment execution, independent evaluation, or adoption. A synthetic dev
result is not a roadmap decision. Review alias or graph changes alongside
this gate. Before recording a decision, separately review the frozen protocol,
independent evidence, costs, negative results and mapped paper claim, then
version the status contract. CI does not check live Issues or scientific truth.

R01 (#77): [the pinned #203 report](https://github.com/xmeta/LogiStream/blob/eada1f060cea53d81fd3bef06dc9bef313a21866/docs/faithfulness-eval.md#L9-L48)
(`e4e3bf68d3379ff91db731963d03ae91aa01b844`) and
[its saved result](https://github.com/xmeta/LogiStream/blob/eada1f060cea53d81fd3bef06dc9bef313a21866/results/faithfulness-eval-v1.json)
(`4ff9159552437cc3581c61159b97849b82bf48ba`) support only the acceptance-gate
contract for positive ground `prami`. The report records 0/480 unfaithful
accepts among frontend rows, 432/432 rejected corrupted records, and
72/72 premise-refutation checks that preserved the proof state while
changing `grounded` to false. These are separate denominators. The report
cites `75aa956` as the execution version (resolved to
`75aa95693c04c05ed5e9e0559dfdcd17036ea4eb`); the archive commit is not the
execution commit. The version citation and the archive pin do not prove
independent execution or exactly one run. General natural-language fidelity
and independent human annotations remain unverified. R01 and #77 remain
unresolved; there is no new adoption or paper decision.

## Offline fixed-paper trace lookup

The lookup reads the published v0.2 paper and registry only at baseline
`1add21377c49443eccadb522a0708960841cb2b1`. Run it from the repository root:

```sh
python -m reproduction.paper_trace.audit_paper --line 1411
python -m reproduction.paper_trace.audit_paper --line 1411 --atom L1411-C58-120
python -m reproduction.paper_trace.audit_paper --line 1558 --column 8
python -m reproduction.paper_trace.audit_paper --claim LS-VROWS
python -m unittest discover -s reproduction/paper_trace -t . -v
```

Use only a trusted local checkout that is not being modified while the tool runs.
The file checks do not provide a sandbox against concurrent changes by an
untrusted process or an adversarial filesystem.

The CLI defaults to this checkout. To inspect another local copy, supply
the checkout path as its positional argument. The two inputs must be regular
files at their prescribed relative paths with the exact Git blobs. Missing,
different, or unsafe inputs are errors; the tool never fetches or rewrites them.
The dedicated test suite requires the fixed inputs. Normal Reference discovery
also runs that suite when its two inputs match; on another revision, the entry
tests verify refusal instead of treating newer material as the historical input.

Locations point to the original; the output does not reprint source or raw table
values. Reasons are short notes about the selected span. Tests check coordinates,
pinned revisions and known contrasts, not the meaning of every sentence. Check
the cited passage and evidence before relying on a reason. Exit 0 means the
query completed, including `UNMAPPED_ATOM`. Invalid
locations or different inputs are errors. `--require-accepted` exits 3 for this
not-yet-accepted audit. A static reference is not proof of a new run or scientific
acceptance. The existing registry, generated-table and historical checks still
apply. The [existing rights notice](../LICENSE) is unchanged.


## Limited development evidence (#104, #355, #358)

`development_evidence.json` indexes integrated synthetic controls by existing
PR number, not new research identifiers. Each entry separates the reviewed
HEAD from the squash snapshot and pins the corresponding source Git blobs,
normal test entry, and PR workflow locators. For a historical source, use
`https://github.com/xmeta/LogiStream/blob/<integrated_commit>/<file>`.
A PR workflow locator is not a claim about a main push or a fresh rerun.

The six `aud10` fields distinguish stated assumptions, lack of performance
recalculation, execution and evidence locators, no external reproduction claim,
parent acceptance not established, and the declared unresolved scope. Examples
are finite developer controls. Neither scientific correctness, official
acceptance of #355/#358, product readiness, novel resource measurements, nor
external replication follows from these records. Do not create results for
pending work, change existing evidence or decisions, or use this as a
substitute for the full-paper independent review.

The existing offline registry entry calls the structural tracker check; the
normal `tests/` discovery also covers it. It checks a reviewed index, not a
live GitHub state or scientific proof. A historic blob pin remains owned by its
integrated commit, even if a later working copy has a newer file. The normal
check verifies the reviewed JSON digest and structure, not the checked-out
historical files; the optional `validate(data, root=...)` compares file bytes
against their blob pins at the supplied root, not their GitHub provenance.

Before changing the digest, a reviewer must cross-check each changed locator
against GitHub: the merged PR, exact reviewed HEAD and independent approval,
actual squash commit, evidence blob at the stated revision, and the workflow
ID, name, event, tested HEAD and outcome. Check that the cited test and the
free-text descriptions support only the stated scope. Once the digest is
updated, the offline check cannot detect a plausible but incorrect workflow
ID or 40-digit pin, or a misleading claim in free text. Unintegrated changes
are not entries.

For the historical registry's separate selection of 33 claims, use the
[opt-in AUD-10 claim query](../docs/registry-claim-audit.md). The 33 registered
claims and the thirteen development-evidence entries above have different
denominators and entry points; neither measures all claims in the paper.

## 開発成果・能力マップ・全文書の索引 (#500, #501, #502, #504)

`findings.json` は、事前登録の無い開発実験の成果と、能力ごとの整理を持つ。仮説の判定・受入・採用は
引き続き `registry.json` だけで決める。`documents.json` は `docs/` の全 Markdown の領域と種別を持つ。
これらと `registry.json`・`development_evidence.json` から [能力と研究成果](../docs/research-map.md) と [全文書の索引](../docs/document-index.md) を生成する。

```sh
python -m reproduction.render_research_map --write   # 生成
python -m reproduction.render_research_map           # CI と同じ検査
python -m unittest tests.test_research_map -v
```

**文書を追加するとき**　`documents.json` の `documents` に `"docs/名前.md": ["領域", "種別"]` を1行加え、`--write` を実行する。

**文書や成果に後継ができたとき**　`documents.json` の `superseded` に、いつまでの内容か（`until`）と現行の文書（`by`）を書き、
古い文書の冒頭に後継へのリンクを加える。本文と数値は書き換えない。成果はその報告を登録すると、能力マップでも「後継あり」になる。

**開発実験の成果を追加するとき**　`findings.json` に1件加え、いずれかの能力の `findings` に ID を入れる。

- `result` と反例の数値は、`quote` に写した報告の原文に現れるものだけを使う。条件は `condition` に書く。
- 退行・反例（`counterexamples`）と、確かめていないこと（`limits`）は必須。
- 同じ報告の追試が反例に対処した場合は、その反例に `followup` を加える。後の報告が対処した場合は、後の成果の
  `relations` に `ADDRESSES` を加える。どちらも元の反例は消さない。
- 正しさを「限定範囲で照合済み」とするには、種類が `AGREEMENT` の記録が要る。報告に無ければ試験コードを `source` に指定する。
- 報告がリンクする保存結果はすべて `results` に入れる。
- 報告を直すと `blob_sha` が合わなくなる。成果の記述を見直してから固定値を更新する。
- `implementation` には、統合した版の実装の Git blob を書く。その後に実装を変えると能力マップに「統合後の変更」が現れる。
  この値は、測定し直さない限り更新しない。
- 採用・一般化・独立再現・事前登録の状態は、ここでは変更できない。台帳の限定成果へ進めるときは[昇格の手順](../docs/promotion.md)に従い、
  審査を `promotions.json` に残す。

検査が確かめるのは、参照、固定した内容、引用した数字の有無、一覧の漏れである。`condition` や `now` の文章、
数値の解釈、報告の科学的な正しさは確かめないため、査読で原文と照合する。
