# GKR：生成的知識表現と型付き時間依存関係の契約（#86）

状態：契約と参照実装のみ（IMPLEMENTED）。PR #165 の独立査読の指摘（P2×3、P3×6）を反映済み。H1〜H4 はすべて **UNRESOLVED**。本書は性能・費用・学習効率の優位を一切主張しない。

参照実装：[`logistream/core/gkr.py`](../logistream/core/gkr.py)、試験：[`tests/test_gkr.py`](../tests/test_gkr.py)。標準ライブラリのみで決定論的に動き、データはすべて合成である。

## 1. 定義

照会の答えを、保存された値ではなく、照会時に入力から導出する：

```
K(q, t_valid, t_known) = Eval(q, B_asof, E_asof, R_v, X_v, C)
```

| 記号 | 意味 | 実装 |
|---|---|---|
| B | 基礎事実（生年月日、初期在庫など） | `Fact` |
| E | イベント（入社・退社、契約・更新・解約、入出庫、婚姻・離婚） | `Event` |
| R_v | 版付き規則。コードを持たず、検査済み関数名を参照する | `Rule`（`RULES` の名前のみ） |
| X_v | 例外（ある主体・区間で規則の答えを置き換える） | `RuleException` |
| C | 明示コンテキスト（暦、時区、閏日誕生日の方針） | `Context` |
| _asof | `t_known` 時点で登録済みかつ未撤回の記録だけを見る | `Store.asof` |

**二つの時間軸。** `t_valid` は実世界で値が成り立つ時刻、`t_known` は知識が登録された時刻（トランザクション時刻）。記録はそれぞれ `known_at` を持ち、ストアへの追記は `known_at` が後戻りしない順でのみ受け付ける。観測時刻は `Event.at` と `Fact.valid_from` で表す。

**暗黙の時計を読まない。** `Query` は `t_valid` と `t_known` を `datetime.date` で必須とし、`None`・文字列・`datetime`（時刻付き・時区なしの曖昧値を含む）を拒否する。一つの照会の中で時刻は固定される。`t_valid > t_known`（将来日付の年齢など）は許すが、それは既知の入力からの射影であって、Predictive 種別の予測ではない。

## 2. 表現種別と信頼状態は直交する

表現種別（何をどう保存・生成するか）と #71 の信頼状態（どれだけ確かか）を別の欄で持つ。

* 表現種別の候補：`BaseHistorical`、`Event`、`Derived`、`DynamicObservation`、`Predictive`、`Rule`、`Exception`、`MaterializedView`。本 PR が実装するのは BaseHistorical / DynamicObservation（`Fact.kind`）、Event、Rule、Exception と、照会結果の `Derived`。Predictive と MaterializedView は名前だけ予約し、実装しない（§6）。
* 入力記録は #71 の `Status` 名（`rust/semantic-kernel/src/epistemic.rs`：Verified / Observed / Reported / Inferred / Hypothesis / Unknown / Refuted）を持つ。それ以外の名前は構築時に拒否する。
* 導出結果の `trust` は **最も弱い入力** と `Inferred` のうち弱い方。規則が `Verified` でも、導出値が `Verified` になることはない。規則の形式的正しさは現実での妥当性を意味しない。
* `Hypothesis` の入力を使った答えは `CONDITIONAL` で、仮定に入力 ID を記す。`Refuted` の記録は使わない。
* 歴史的事実は時間で変化しないが訂正はありうる。訂正は `Retraction`（対象を `t_known` 以降の見え方から外す）と新しい `Fact` の追記で表し、原記録は削除しない。反証済み（`Refuted`）の撤回記録も履歴に残すが、対象の記録を照会から除外しない。

**撤回の扱い。** `Store.asof` は有効な記録を取り出す構造上の投影であり、答えの認定には使わない。`evaluate` は照会の知識時点までに登録された撤回を対象 ID に対応付け、対象が規則・事実・例外・イベント・完全性の候補として実際に検討されるときだけ、撤回を走査費用、依存 ID、信頼度に含める。仮説の撤回に依存した値はその ID を仮定に記して CONDITIONAL とし、撤回の時区が異なると UNKNOWN とする。別主体・別種別・在庫基準日以前の入出庫など、対象外のイベントの撤回は影響しない。同じ対象の撤回が複数あれば保守的にすべての有効な撤回を考慮する。

## 3. 束縛と結果

`Result` は次を返す：`status`（VALUE / CONDITIONAL / UNKNOWN）、`value`、`reason`、`assumptions`、`deps`（答えが依存した記録 ID。規則・例外・完全性宣言を含む）、`rule`（規則 ID と版）、`trust`、`kind`。直接照会では Fact の種別（BaseHistorical / DynamicObservation）を保持し、値が一致しても種別が競合すれば UNKNOWN とする。

記録の共通ヘッダは ID、主体、`known_at`、時区、証拠（空を拒否）、#71 状態。規則は属性・関数名・版・適用開始日、例外は属性・値・有効区間を持つ。計算予算は走査した記録数で数え、超過は UNKNOWN。

**UNKNOWN になる条件（閉世界仮定を暗黙に採らない）。**

| 状況 | 結果 |
|---|---|
| 必要な事実がない、まだ登録されていない（`t_known` 以前に無い） | UNKNOWN |
| 同じ時点で値の違う事実が複数ある | UNKNOWN（矛盾する ID を reason に記す） |
| 記録の時区がコンテキストと違う（換算は未定義） | UNKNOWN |
| 規則はあるが `t_valid` に有効な版がない、同じ版が二つある | UNKNOWN |
| 例外が重なる | UNKNOWN |
| イベント列が矛盾（在職中の入社、無契約の解約、在庫が負、配偶者でない相手との離婚） | UNKNOWN |
| 予算切れ | UNKNOWN |
| 該当イベント種別の **完全性宣言** が `t_valid` を覆っていない | 値は返すが **CONDITIONAL**（「未記録のイベントがない」という仮定付き） |

イベントの不在は、それが起きなかった証明ではない。閉世界の読みを許すのは `Completeness`（主体・イベント種別・その日までの全件が記録済みという宣言、証拠付き）だけである。宣言の `through` は自分の `known_at` より後にできない（未来分の完全性は宣言できない）。`Refuted` の宣言は使わず、照会と関係しないイベント種別の宣言は依存にも信頼の計算にも入れない。後から宣言と矛盾するイベントが登録された場合、その `t_known` 以降の答えはそのイベントを含む（宣言は登録時点の主張にすぎない）。

**イベント入力の境界。** payload は文字列キーの昇順で、一つのキーにつき値は一つに限る。同じキーの別の値を暗黙に上書きせず、重複は構築時に拒否する。契約の新規・更新で終了日が暦の上限（9999-12-31）を超える場合は UNKNOWN とする。

**同日のイベント。** 同じ日付のイベントは登録順（ストアへの追記順）で処理する。在庫の初期値 Fact と同じ日のイベントは、初期値に含まれているとみなして加算しない（初期値の日より後のイベントだけを加算する）。解約後の更新は拒否し（UNKNOWN）、再開には新しい sign が要る。

**規則も時区を持つ。** 規則・例外・完全性宣言を含むすべての記録で、時区がコンテキストと違えば UNKNOWN。規則・例外・完全性宣言の走査も計算予算に数える。

## 4. 例題での表現能力

| 例 | 入力 | 規則 | 注意 |
|---|---|---|---|
| 年齢（満年齢） | 生年月日の Fact | `completed_years` | 2/29 生まれの非閏年は `Context.leap_birthday`（`feb28` / `mar1`）で明示。日ごとの独立参照と 400 件の乱択・閏日 3000 日で一致を確認 |
| 勤続日数 | hire / leave イベント | `tenure_days` | 中断を含む。入社日は含み退社日は含まない。完全性宣言がなければ CONDITIONAL。日ごとの独立参照と 60 件の乱択で一致 |
| 契約状態 | sign / renew / cancel（期間日数） | `contract_status` | 後から登録された解約で、過去の `t_known` の答えと新しい答えが分かれる（二時間軸） |
| 在庫 | 初期在庫 Fact と receive / ship | `stock_level` | 初期値がなければ UNKNOWN。負になれば UNKNOWN |
| 家族関係（配偶者） | marry / divorce（相手） | `spouse` | 時点と関係定義に依存。完全性宣言がなければ「none」も仮定付き |
| 物理予測 | — | — | 外乱・観測誤差を伴う Predictive 種別は本 PR の範囲外（§6） |

## 5. 既存実装の監査

| Issue | 既存実装 | GKR での扱い |
|---|---|---|
| #3 / #13 型付き IR と独立証明核 | `rust/semantic-kernel` | 規則による導出を証明書に束縛する部分は #88。本 PR は Python の参照評価器のみで、Rust 核は変更しない |
| #31 因果的コミットと再生 | `logistream/experiments/integration.py` | 「原記録から再生して同じ答え」という考え方を、`evaluate` での二時点ごとの毎回の再評価として使う |
| #35 永続的な認識論的記憶 | `logistream/core/ledger.py` | ハッシュ連鎖・追記のみ・撤回記録という方針を踏襲。GKR の記録型を台帳に載せる永続化はまだ行わず、`Store` はメモリ上の参照実装 |
| #71 型付き信頼状態 | `rust/semantic-kernel/src/epistemic.rs` | 状態名をそのまま使い、再定義も昇格もしない |
| #94 / #99 AMC | `logistream/core/amc.py`、`snapshot_txn.py` | 規則発見による整理（`gkr-rule-discovery`）は APPROXIMATE 操作として #94 の契約に従う |

## 6. この PR で行わないこと

* 暦演算の一般化・時刻（時分秒）と時区換算：#87。本 PR は日単位、単一時区で、違う時区は UNKNOWN。
* 規則の形式検証と PGEM 証明書への束縛：#88。
* 規則の自動発見・残差と例外のモデル化：#89。
* 依存変化による失効と増分マテリアライズドビュー：#90（#74 と責務を分ける）。
* 遅延評価・実体化・再計算の適応的選択：#91。費用とパレート評価：#92。ニューラル学習：#93。
* Predictive 種別、確信度の数値伝播、単位系。

## 7. 定期更新の削減について（主張の範囲）

「年齢を毎年書き換える」ような、**時間の経過だけで変わる派生値** の永続書込みは、照会時の導出で不要になる。本実装でも照会は記録を書かない（試験で確認）。ただし次は依然として必要である：原記録の登録、入力の訂正（`Retraction` と再登録）、新しい観測やイベント、規則の版の追加、完全性宣言の更新。導出の計算費用、キャッシュとの比較、書込み削減の量は測っておらず、H1〜H4 の判定は #91・#92 の事前登録実験で行う。

## 8. 受入基準との対応

| #86 の受入基準 | 状態 |
|---|---|
| 型・時間・依存・確信度の仕様が一意で、境界と反例が明示されている | 本書 §1〜§3。境界と反例は `tests/test_gkr.py` |
| 既存の決定論的結果の回帰 | 既存モジュールは変更していない。全試験の結果は PR 本文に記す |
| 暗黙の時計・誤った昇格・不正な規則・曖昧な時点を拒否する試験 | `RejectionTests`、`AgeTests.test_age_without_periodic_writes`（trust は Inferred 止まり）、`test_hypothesis_input_is_conditional` |
| 定期更新の削減を派生データに限って説明し、原記録・入力訂正・新観測は必要と明記 | §7 |
| 未検証の性能を主張しない | 冒頭と §7 |
| 形式仕様・ADR・機械可読スキーマ・API 例・移行方針 | §9 の Python 構造契約と非移行方針、API 例は本書と試験。永続化形式・実移行・増分更新は未実装 |

## 9. ADR #86：現行の Python 契約を固定し、暗黙移行しない

[機械可読の構造契約](gkr-contract-v1.json) は合成データ用の **Python API の照合表** である。
`gkr-python/1` はこの表の版であり、規則版や snapshot ID ではない。
`records` の各型は `header` にその型のフィールドを順に足す。`名前:型` は dataclass の
宣言上の型であり、任意入力を許可する JSON Schema ではない。例えば Fact の `valid_to` は
注釈が date でも終了日未定なら None を取る。object と tuple は転送可能性を意味しない。
検査・意味論は既存のコンストラクタ、`Store.append`、`evaluate` に一本化し、JSON から
レコードを動的に生成しない。未知の版や追加入力形式の読み込み経路は提供しない。

| 既存の境界 | 再利用するもの・自動変換しない理由 |
|---|---|
| [#3/#13 型付き IR](../rust/semantic-kernel/src/typed.rs)・[証明形式](../rust/semantic-kernel/src/wire.rs) | typed-ground-v1 は有限領域の二項述語。二時間軸・暦・撤回・仮定を保存する対応付けは未定義。VALUE は証明書ではなく、それだけで Verified を保証しない。 |
| [#31 再生](../logistream/experiments/integration.py)・[#35 台帳](../logistream/core/ledger.py) | reconstruct は parent 記録を transition に通し tip を再計算する。対象は a〜h の有限領域。整数 acquired を二つの日付に複製せず、REPORTED を Reported に読み替えず、ref を GKR の文字列 ID とみなさない。旧版は元の手順で再生し、tip も履歴も書き換えない。 |
| [#94 amc-job/2](amc-job.schema.json) | 整理ジョブの管理情報であり、照会や知識の型ではない。双方の版番号は独立。 |

将来の移行には別の版と明示的な選択が必要。#87 の暦・時点・順序、#90 の失効・版管理、
ID・証拠・信頼ラベルと元の tip の対応を定義し、過去照会と訂正後の再生が一致するまで
変換を有効化しない。元データは保持する。未対応形式に既定の時刻・時区や信頼度を補わない。

`python -B -m unittest tests.test_gkr_contract -v` は構造の差分、二時点と閏日、
仮定付き結果、時区不一致、予算切れ、台帳との双方向の型拒否を確認する。
合成 Python 試験であり、Rust との同値性・永続化・性能を検証するものではない。
