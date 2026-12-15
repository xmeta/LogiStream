# AMC：適応的記憶整理の契約（#94）

状態：契約と参照実装のみ（IMPLEMENTED）。PR #145 でマージ後、独立査読（[コメント](https://github.com/xmeta/LogiStream/pull/145#issuecomment-7672384545)）の指摘 1〜12 を後続 PR で反映済み。H1〜H4 はすべて **UNRESOLVED**。本書は性能・能力・圧縮率の優位を一切主張しない。

参照実装：[`logistream/core/amc.py`](../logistream/core/amc.py)、機械可読スキーマ：[`amc-job.schema.json`](amc-job.schema.json)、試験：[`tests/test_amc.py`](../tests/test_amc.py)。標準ライブラリのみで決定論的に動く。

## 1. 決定（ADR）

**文脈。** 運用中に蓄積した経験を再利用可能な知識・規則・技能・索引へ整理する工程（AMC）を導入したい。ただし原記録の保全、PGEM（#71〜#75）の信頼境界、GKR（#86〜#93）の生成的知識表現を壊してはならない。

**決定。**

1. 整理は「ジョブ」という単位で行い、各ジョブは入力に束縛された manifest を持つ。ジョブは原記録を書かない。
2. ジョブの状態は明示的な状態機械に従い、許可された遷移以外を拒否する。検証成功（Validated）と正式公開（Committed）を区別する。
3. 操作の種類ごとに保証・前提・損失を型として記録し、出力項目は自分の操作の保証を超える主張をできない。
4. どの操作も確定知識への昇格をしない。昇格は #71〜#73 の信頼経路（現 main では `rust/semantic-kernel/src/epistemic.rs` の `admit` と証明書）だけが行う。整理の出力項目が取れる認識状態は、`epistemic.rs` の `Confidence` の変種名のうち `Probabilistic` / `Unknown` に限る（既定は `Unknown`）。`Axiomatic` / `Proven` は取れない。新しい状態名は導入しない。
5. 原子的公開・ロールバック・故障時の復旧は #99 の責務で、本書と本実装は行わない。変換の意味保存検査は #96、物理圧縮と記憶階層の詳細は #95 の責務。

**代替案と不採用理由。** (a) 全件要約で置換：原記録を失うので不採用。(b) 整理をオンライン処理と同じ書込経路で行う：候補の部分公開と信頼境界の迂回が起きるので不採用。(c) 操作ごとに別の永続化経路：#35 の履歴正本と二重化するので不採用。

**帰結。** 整理の採否は全費用を含む多目的比較でしか決められない（§7）。本 PR はその比較の前提となる契約だけを固定する。

## 2. 論理階層

| 階層 | 内容 | 書込者 | 再生成可能か |
|---|---|---|---|
| Raw | 原記録・版・証拠 | オンライン獲得のみ（#35 の追記） | 不可（正本） |
| Structured | 命題・概念・依存・確信度 | 整理ジョブ | 原記録から可 |
| Working | タスク限定の取得結果・索引・事前計算 | 整理ジョブ／照会 | 可（破棄してよい） |
| Skill/Rule | 定理・生成規則・手順・適用条件・ニューラル差分 | 整理ジョブ | 原記録と版から再現を要する |

論理階層であり物理配置は規定しない（複製や同居は性能で選ぶ）。`Tier.RAW` を出力先とする操作は構築時に拒否する。HME（#107〜#110）の演算専門化 E/R/A/W は別の軸であり、この表に混ぜない。

## 3. 既存モジュールの監査

| 既存 | 場所 | AMC での扱い |
|---|---|---|
| #35 履歴ストア | `logistream/core/ledger.py`（ハッシュ連鎖・追記専用・`ADMIT/RETRACT/EXPIRE`・tip ピン留め・版指定読出し） | Raw 階層の正本として再利用。`BaseSnapshot` はここから得た tip と版番号を写す想定。新たな原記録経路は作らない |
| #31 因果的コミットと再生 | `logistream/experiments/integration.py`（`reconstruct`） | 候補の独立再生検査の雛形。再生一致は #99 で扱う |
| #33 Hourglass 圧縮 | `logistream/core/hourglass_core.py` | 近似（`APPROXIMATE`）操作として扱い、可逆とは扱わない |
| #17 限定不採用の結果 | 論文・研究台帳 | 学習による探索順改善の不採用結果を保持。`neural-replay` は既定経路に入れない |
| #71 型付き信頼状態 | `rust/semantic-kernel/src/epistemic.rs` | 唯一の昇格経路。AMC は `Confidence` の変種名をそのまま使い（`Probabilistic`・`Unknown` のみ）、状態名を再定義せず、昇格もしない。検証の結果ラベル `Verdict`（`pass`/`reject`/`unknown`）は AMC 内部の結果ラベルであり、信頼状態ではない |

## 4. ジョブ manifest

`JobManifest` は次の全フィールドを正準 JSON（キー整列、空白なし）にして SHA-256 で束縛する：`schema_version`（現行 `amc-job/2`、スキーマの `$id` は `logistream/amc-job/v2`）、`job_id`、`snapshot_id`（ベーススナップショット、64 桁 hex）、`source_watermark`（原記録の上限位置）、`policy_version`、`operator_version`、`operation`、`trigger`、`seed`、`budget`（`max_steps`・`max_bytes`・`max_items`）。どのフィールドを変えても digest が変わることを試験で確認する。候補（`Candidate`）は manifest digest を持ち、別の manifest から作られた候補は検証で拒否される。

**ベースの束縛。** `snapshot_id` は `base_commitment(raw_ids, watermark)`（ソート済み原記録 ID と watermark の正準 JSON の SHA-256）でなければならず、`BaseSnapshot` は構築時にこれを検査する。したがって manifest の `snapshot_id` はちょうど一つの原記録 ID 集合を指す。呼出側は #35 の履歴ストアの tip から `raw_ids` を得て `BaseSnapshot.of` で作る（tip ハッシュそのものとの対応付けは呼出側の責務）。`start` で受け取ったベースは `Job.base` に固定され、`validate` はベースを受け取らず固定されたベースで検査する。

**正準化する文字列。** `raw_ids` の各要素、`item_id`、`sources` の各要素、`rationale`、`retires` の各要素は、Unicode スカラー値だけからなる空でない `str` とする。Python の構築時検査は JSON Schema の長さ制約だけに依存せず、サロゲート符号位置を含む文字列を正準化前に `ValueError` で拒否する。`base_commitment` 単独でも原記録 ID に同じ検査を行う。補助平面の文字は扱える。正規化や置換はせず、有効な入力の正準バイト列とダイジェストは変わらない。

**予算。** `Job.spent` が累積使用量で、`stage(candidate, usage)` と `validate(cost)` の両方の費用をこれに加算して `Budget` と比べる。どちらかで超過したら `Blocked` にし、候補を保持しない（部分公開なし）。このとき `verdict` に明示的に `unknown` を記録する。`Usage` は呼出側の申告値であり、本モジュールは実測しない。

外側の予算（#100）でも、正確な既消費量と追加費用を別々に `budget.admits(spent, extra)` に渡す。
`Usage` の加算は結果スキーマの上限（各項目 2^63−1）で飽和するので、
`admits(spent + extra)` では超過を見落とす。超過時の `Blocked` の費用は
上限に達した項目では下限値にすぎない。再試行時も取消済みの費用を含め、
呼出側で正確な累計を保持し、不明なら再試行しない。予算内でも実行権限・検証・公開を代替しない。
これは申告費用の判定であり、再試行制御や実資源の強制ではない。

**出力。** `Job.result()` は #94 が求める出力をまとめた記録を返し、スキーマの `$defs/result` に従う：`candidate_digest`（候補スナップショット）、`mapping`（項目ごとの出典＝変換写像、保証、階層、`rationale`＝根拠／証明の参照、認識状態）、`diff`（`added`＝追加項目、`retired`＝`Candidate.retires` で置き換える派生項目。原記録 ID は退役できない）、`cost`（`spent`）、`verdict`（検証結果）、`failure_log`（理由付き遷移の記録）。

構造検査を通過した後、別候補の受領 digest で `commit` に失敗すると、`state=Failed` でも構造検査を示す `verdict=pass` は残る。この場合、候補がなくなるため `candidate_digest=null`、`mapping` は空になる。一方、`Validated` と `Committed` は同じ候補の `candidate_digest` と `mapping` を返し得るが、`visible_items()` が項目を返すのはこのジョブが `Committed` のときだけである。
同じ技能本体でも、演算子版や方針版が変わって新しい manifest に束縛し直せば候補 digest は異なるため、以前の受領は使えない。新たな受領が合っても `Unknown` の技能候補を独立に検査したことにはならず、`result()` やジョブ内の可視性は技能の採用・実行許可を表さない。

## 5. 状態機械

```
Proposed ──start──▶ Running ──stage──▶ Staged ──validate──▶ Validated ──commit──▶ Committed
   │                 │  │                │  │                  │  │
   ├─▶ Cancelled     │  ├─▶ Blocked      │  ├─▶ Rejected       │  ├─▶ Blocked（ベース移動）
   └─▶ Blocked       │  └─▶ Failed       │  ├─▶ Failed         │  ├─▶ Cancelled
   （ベース不一致）  └─▶ Cancelled      │  ├─▶ Blocked（検証費用超過）└─▶ Failed（受領不一致・再検査失敗）
                                        └─▶ Cancelled
```

* 終端：Committed / Rejected / Cancelled / Blocked / Failed。終端からの遷移はすべて拒否。
* 各メソッドは所定の起点状態でしか呼べない（例：Proposed から `commit` は、結果が Blocked になる場合でも拒否）。
* Validated の時点では項目は不可視。`visible_items()` は Committed のときだけ項目を返す。
* `commit` は #99 の公開器が観測した現在スナップショットと公開受領 digest を受け取る。受領は候補の内容ダイジェスト `Candidate.digest()`（items・retires・manifest digest を束縛）でなければならない。ベースが動いていれば Blocked（再基準化には新しい manifest と再検証が必要）。受領が候補と違えば **Failed**（終端なので再 commit できない）。commit 時にも `check_candidate` を再実行し、通らなければ Failed。
* ベース不一致は `start` でしか比較せず、結果は常に Blocked（`verdict=unknown`）。`validate` は固定ベースを使うので不一致は起きない。
* `Job` を直接構築する場合も、履歴が Proposed から始まる合法な経路であること、候補とベースの有無が状態と整合すること、固定ベースが manifest と一致すること、Validated/Committed なら `verdict=pass`・`spent` が予算内・`check_candidate` を通ることを検査する。これは整合性検査であって権限ではない（Python では偽造を防げない）。信頼の判断は #71 の核に置く。
* Blocked は「整理を進めない」状態で、現行版はそのまま使われる。Blocked からの再試行は新しいジョブとして起こす。

## 6. 操作種別

| 操作 | 保証 | 出力階層 | 前提 | 損失 |
|---|---|---|---|---|
| lossless-compression | LOSSLESS | Structured | 復号器版の固定、往復ハッシュ検査 | なし |
| dedup | LOSSLESS | Structured | 内容ハッシュ一致、全 source ID 保持 | なし（重複も参照可能） |
| equivalence-transform | EQUIVALENCE | Structured | 理論 ID の固定、#96 の等価性検査 | 表層形のみ |
| gkr-rule-discovery | APPROXIMATE | Skill | 規則の版付け（#86）、例外の保持 | 一般化しない可能性 |
| approximate-summary | APPROXIMATE | Structured | 出典保持 | 詳細が落ちうる |
| pgem-reevaluation | APPROXIMATE | Structured | #71 の信頼契約 | 再評価結果は提案のみ |
| index | REGENERABLE | Working | 出典から再構築可能 | 主張なし（派生・破棄可、項目から記録は再構成できない） |
| skill-extraction | APPROXIMATE | Skill | 適用条件の記録 | 手順が転移しない可能性 |
| neural-replay | APPROXIMATE | Skill | モデル版固定、replay 集合 ID の記録 | 重み変化、忘却の可能性 |
| precompute | APPROXIMATE | Working | 照会スナップショットの固定 | ベース移動で陳腐化 |

保証は強い順に LOSSLESS（項目から記録を厳密に再構成できる）> EQUIVALENCE > REGENERABLE（派生キャッシュ。再構成の主張はせず、出典から作り直せる）> APPROXIMATE。前提（preconditions）は演算子と #96/#99 の検査器に向けた**宣言的なラベルにすぎず、本モジュールは検査しない**。

検証（`check_candidate`）は構造検査のみを行う：manifest への束縛、ベースのスナップショットと watermark の一致、全項目の出典がベースの原記録 ID に含まれること（追跡可能性）、項目の保証が操作の保証以下であること、出力階層が操作の規定どおりであること、`retires` が原記録 ID を含まないこと。意味保存の検査は #96 で行い、ここでは行わない。`may_promote=True` の操作は構築時に拒否する。

## 7. トリガーと資源

トリガー：`periodic-light` / `periodic-short` / `periodic-long`（軽量・短周期・長周期）、`volume`（記憶量）、`contradiction`、`repeated-query`、`failure`、`idle-resources`。具体的な周期・閾値は負荷と事前登録した実験で決め、本書では固定しない。無制限のバックグラウンド処理を前提にしない（全ジョブに予算が必須）。

**安全上の失効は整理のトリガーではない。** 撤回・期限切れ・ACL 変更は #74/#90 の経路で即時に反映し、定期整理を待たない。`revocation` 等をトリガーに指定した manifest は拒否する。

## 8. 依存と本 PR で行わないこと

* 確定知識への昇格：#71〜#73 の経路のみ（#71 は main に入った。#73 の Lean 受入は未了）。
* 意味・証明に関わる契約の分離：#77 に依存（未了）。
* 原子的公開・ロールバック・故障注入：#99。
* 物理圧縮・記憶階層の管理：#95。変換の意味保存：#96。
* 改訂と証明失効：#74、時間依存の失効と増分ビュー：#90。
* 実際の圧縮・要約・規則発見・replay の演算子は未実装。本実装は契約の検査器である。

## 9. 実験の前に固定すべき事項（事前登録の要件）

H1（原記録を保全したままホット記憶・検索費用を削減）、H2（規則化・概念形成・技能抽出による長期能力の改善）、H3（PGEM 依存検査による誤確信の防止）、H4（適応スケジューリングが固定周期より総費用で優る負荷の存在）を検証する前に、別 PR で次を固定する：

1. 合成負荷の生成器と seed、学習・開発・試験の分割、試験の封印。
2. 比較対象：整理なし、固定周期、全件要約、各単一操作、適応スケジューリング。
3. 主要指標と副次指標：応答 p50/p99、整理費用（CPU・I/O・一時領域・検証）、ホット記憶量、正答率、誤確信率、追跡可能性、回復時間。単一の圧縮率や速度だけで成功としない。
4. 効果量・非劣性の閾値、統計手法と信頼区間、多重比較の扱い。
5. 資源予算と打ち切り条件、失敗時の判定（UNRESOLVED）。
6. 結果を #104 の研究台帳と論文の claim-evidence matrix に同期する手順。負の結果も保存する。
