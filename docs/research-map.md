# LogiStream の能力と研究成果

<!-- 自動生成。手で編集せず、research/findings.json・research/registry.json・research/documents.json・research/promotions.json を直してから python -m reproduction.render_research_map --write を実行する。 -->

何ができ、どこまで確かめ、何が未解決かをまとめる。判定と採否の正本は[研究台帳](../research/README.md)で、このページは判定を追加しない。文書の一覧は[全文書の索引](document-index.md)にある。

「開発成果」は事前登録の無い探索的な実験で、限られた条件の観察を示す。条件・分母・単位が異なるため、数値どうしの足し算や掛け算はできない。

### 読むための用語

- **始点・終点**: 到達性の問い「A から B へ行けるか」の A と B。
- **行**: 一つの始点から到達できる終点を、証拠とともに調べた結果。残しておくと同じ始点の問いに使い回せる。
- **版差分**: 公開データの連続する二つの版の間で追加・撤回された関係。ENVO と PATO は使った公開オントロジー。
- **列**: グラフ・照会条件・容量・乱数などの組み合わせ一つ分の測定。複数の列が同じグラフを共有するので、独立したデータの数ではない。
- **時間比**: 対照を1とした所要時間。1未満なら速い。
- **FIFO・LRU**: 上限に達したとき、古く入れた順・長く使っていない順に捨てる方式。
- **台帳の判定**: OBSERVED は観察、SUPPORTED は事前基準で支持、REFUTED は反証、UNRESOLVED は未決、PROPOSED は提案、POLICY は方針。

## 能力の一覧

|能力|台帳の主張|開発成果|未解決の問い|
|---|---|---|---|
|[検査付きの直接推論](#cap-direct)|1|0|開発主体から独立した第三者による再現 [#47](https://github.com/xmeta/LogiStream/issues/47)|
|[改訂をまたぐ到達性の回答と再検査](#cap-revision)|8|8|回答の生成から検査までを通した構成の効果と、各方式の寄与（未測定） [#505](https://github.com/xmeta/LogiStream/issues/505)<br>未知のグラフと実際の利用ログでの性能 [#74](https://github.com/xmeta/LogiStream/issues/74) [#76](https://github.com/xmeta/LogiStream/issues/76)<br>永続化・並行更新・障害復旧を含む費用 [#74](https://github.com/xmeta/LogiStream/issues/74) [#358](https://github.com/xmeta/LogiStream/issues/358)|
|[証明の探索と誘導](#cap-proof-search)|4|1|学習器が強い記号推論を上回る条件 [#69](https://github.com/xmeta/LogiStream/issues/69)<br>循環と検査費用を考慮した探索 [#204](https://github.com/xmeta/LogiStream/issues/204) [#205](https://github.com/xmeta/LogiStream/issues/205)|
|[言語入力から型付き意味への変換](#cap-language)|7|0|省略・照応・多義の扱い [#127](https://github.com/xmeta/LogiStream/issues/127)<br>一般の入力に対する意味忠実性 [#77](https://github.com/xmeta/LogiStream/issues/77) [#115](https://github.com/xmeta/LogiStream/issues/115)|
|[証拠と証明の型付き信頼管理](#cap-trust)|1|0|Lean 証明の受入 [#73](https://github.com/xmeta/LogiStream/issues/73)<br>証拠の改訂と確信度の校正 [#74](https://github.com/xmeta/LogiStream/issues/74) [#75](https://github.com/xmeta/LogiStream/issues/75)|
|[規則と時刻から導く知識](#cap-gkr)|1|0|訂正と欠測回復を含む総費用 [#92](https://github.com/xmeta/LogiStream/issues/92) [#208](https://github.com/xmeta/LogiStream/issues/208)|
|[記憶の定期整理と技能抽出](#cap-amc)|1|0|複数周期での能力と費用 [#103](https://github.com/xmeta/LogiStream/issues/103)|
|[役割と種類の異なる記憶](#cap-hme)|7|0|同じ混合系列での品質と総費用 [#107](https://github.com/xmeta/LogiStream/issues/107)|
|[総合的な優位性](#cap-overall)|3|0|同じ資源での全体比較 [#44](https://github.com/xmeta/LogiStream/issues/44) [#70](https://github.com/xmeta/LogiStream/issues/70)|

<a id="cap-direct"></a>
## 検査付きの直接推論

受入済みの有限範囲で、検査付き直接推論・厳密辞書・原記録からの再計算を既定経路として使う。

|主張|判定|内容|
|---|---|---|
|[LS-DIRECT](LogiStream_Paper_v02_ja.md#LS-DIRECT)|OBSERVED|Phase 5の受入済み有限範囲では、検査付き直接推論、厳密辞書、原記録からの再計算を既定として維持する。|

<a id="cap-revision"></a>
## 改訂をまたぐ到達性の回答と再検査

版差分ごとの索引更新は、毎変更後に照会する条件で支持された。検査の共有、改訂をまたぐ行の保持、選択的な保持は、それぞれ事前に決めた基準に届かず反証された。開発実験では、行の優先、追記分だけの再検査、行と証明の保持・共有を試作し、それぞれ有効な条件と退行する条件を記録した。いずれも既定経路ではない。

|主張|判定|内容|
|---|---|---|
|[LS-ENVO](LogiStream_Paper_v02_ja.md#LS-ENVO)|OBSERVED|ENVO公開4版の実験では一意辺による分割が発生せず、現役記録索引も時間半減の基準に届かなかった。識別子衝突によって499〜512対の余分な到達関係が生じた。|
|[LS-REVISION](LogiStream_Paper_v02_ja.md#LS-REVISION)|OBSERVED|改訂をまたぐ探索木の保持は固定始点の初回試験で有望だったが、独立再実行では事前速度基準を再現できず、速度仮説の支持は保留された。|
|[LS-POINT](LogiStream_Paper_v02_ja.md#LS-POINT)|OBSERVED|4,096頂点の合成点対点探索で双方向探索は全域・一様条件の基準を満たしたが、領域分割条件では負例があり、成分フィルタの追試を含めて既定経路は変更されていない。|
|[LS-CUTS](LogiStream_Paper_v02_ja.md#LS-CUTS)|OBSERVED|再利用境界と一意辺による分割は2領域で有望だったが、8領域を含む主基準は未達であり、一般的な速度優位は確立していない。|
|[LS-ROWS](LogiStream_Paper_v02_ja.md#LS-ROWS)|REFUTED|PATO全問で検査共有が最速対照の総時間を6回中5回以上半減し、ヒープを索引方式の2倍以内に収めるという仮説は、時間基準を満たさなかった。|
|[LS-VROWS](LogiStream_Paper_v02_ja.md#LS-VROWS)|REFUTED|固定32始点で FIFO が毎改訂破棄に比べ総時間を半減し、ヒープを2倍以内に保つという基準は両体系で未達だった。|
|[LS-ADMIT](LogiStream_Paper_v02_ja.md#LS-ADMIT)|REFUTED|交替条件で選択保持が FIFO より総時間を短縮し、ヒープも増やさないという基準は未達だった。|
|[LS-DELTA](LogiStream_Paper_v02_ja.md#LS-DELTA)|SUPPORTED|既知の2体系の版差分を1辺ずつ適用して毎回32問を照会すると、軽量版が全再構築の総時間の3分の1以下、ヒープの1.25倍以内という追試基準を満たした。|

開発成果: [到達性の短絡判定](#f-reach-gate)、[検査済み行の優先](#f-row-first)、[追記分だけの再検査](#f-incr-audit)、[再登場した始点だけの行保持](#f-adaptive-rows)、[保持期間の自動選択](#f-retention-control)、[末尾辺だけの証明保持](#f-proof-budget)、[合流後の検査の共有](#f-shared-suffix)、[二分岐の共有と撤回後の切替](#f-branch-suffix)

<a id="cap-proof-search"></a>
## 証明の探索と誘導

学習した順位付けは探索的な比較で単純な基準を上回ったが、対照デコードと反復深化は事前基準で反証され、適応深度は未決。代替証明の再検査は合成例の論理作業量だけを測った。

|主張|判定|内容|
|---|---|---|
|[LS-STAGEA](LogiStream_Paper_v02_ja.md#LS-STAGEA)|OBSERVED|Stage Aは探索的な進行ゲートを通過したが、確証的な支持・採用判定ではない。|
|[LS-CD](LogiStream_Paper_v02_ja.md#LS-CD)|REFUTED|Stage Bの対照デコードによる差は+0.97ポイント、95%区間は[+0.04, +1.89]ポイントで、事前基準+3ポイントに届かなかった。|
|[LS-DEPTH](LogiStream_Paper_v02_ja.md#LS-DEPTH)|UNRESOLVED|Stage Cの校正済み停止は論理費用比0.808（95%区間[0.771, 0.843]）で費用目標を満たしたが、正解率差-0.31ポイント（95%区間[-1.09, +0.54]）の下限が事前基準-1ポイントに届かず、判定は保留である。|
|[LS-DEEPEN](LogiStream_Paper_v02_ja.md#LS-DEEPEN)|REFUTED|Stage Dで反復深化を固定深度と同じ総予算で比べると、事前登録したdev段階で両経路とも基準を満たさず（最良でも-0.64ポイント）、判定はREFUTED (dev only)である。dev の結果は、Stage Cでの反復深化の優位が予算の差によることと整合する。|

開発成果: [複数前提の代替証明の再検査](#f-horn-alternatives)

関連する文書: [#69 循環対応・継続型タブリングと証明検査費用を考慮した探索計画の開発比較](horn-suspension-dev.md)、[Phase 6: #56 transactional reasoning workspace](phase6-transaction.md)

<a id="cap-language"></a>
## 言語入力から型付き意味への変換

制御した入力形式と限られた構文で変換を確認した。意味忠実性の受理条件は、限定した断片の事前登録評価で支持された（台帳の主張には未登録）。一般の自然言語理解は示していない。

|主張|判定|内容|
|---|---|---|
|[LS-TRANSFER](LogiStream_Paper_v02_ja.md#LS-TRANSFER)|OBSERVED|外部合成生成器の600件に対する検査済み回答数は32件から497件へ増加したが、一般的な自然言語理解を実証していない。|
|[LS-LOJBAN-SELECTION](LogiStream_Paper_v02_ja.md#LS-LOJBAN-SELECTION)|POLICY|ロジバンを人間と機械の共通言語を研究するための第一候補とするが、必須の内部表現とはせず、形式保証を共通の型付き意味IRと検査器に限定する。|
|[LS-INPUT-EQUIVALENCE](LogiStream_Paper_v02_ja.md#LS-INPUT-EQUIVALENCE)|OBSERVED|限定された一つの二項関係の4形式比較では各76/76入力の判定と各192/192下流照会が一致し、ロジバン固有の精度上の利益は認められなかった。|
|[LS-LOJBAN-EFFECT](LogiStream_Paper_v02_ja.md#LS-LOJBAN-EFFECT)|UNRESOLVED|ロジバンを経由することによる一般的な意味保持、対話性能、学習・推論効率および継続知識管理の改善は未解決である。|
|[LS-BINDING](LogiStream_Paper_v02_ja.md#LS-BINDING)|REFUTED|既知構文の未見人物対で、位置方式の人物ID方式に対する検査後正答率差は+0.983ポイントで、区間下限が+5ポイントを超える基準は未達だった。|
|[LS-ORDER](LogiStream_Paper_v02_ja.md#LS-ORDER)|OBSERVED|逆順受動で全件棄権した位置方式は、助詞ごと項を並べ直す事後診断で同じ問題に全件正答した。|
|[LS-ORDER-REP](LogiStream_Paper_v02_ja.md#LS-ORDER-REP)|OBSERVED|別の対分割と別の除外構文（項順反転の能動、受動の正順）でも、語順補正後の位置方式は除外構文で全件正答し、事前登録した区間下限0.95の再現基準を満たした。|

関連する文書: [意味忠実性の評価の結果（#77）](faithfulness-eval.md)、[意味忠実性・証明妥当性・前提の真偽を分けて記録する契約（#77 の契約部分）](semantic-faithfulness-contract.md)

<a id="cap-trust"></a>
## 証拠と証明の型付き信頼管理

統合した仕組みは研究提案の段階。部分的な検査経路の実装は、統合機能の成立を意味しない。

|主張|判定|内容|
|---|---|---|
|[LS-PGEM](LogiStream_Paper_v02_ja.md#LS-PGEM)|PROPOSED|PGEM/ECLによる型付き認識論的信頼管理とLean証明受入は研究提案であり、確立済みの機能ではない。|

関連する文書: [型付き信頼状態の契約（#71、仕様と反例の事前固定）](epistemic-contract.md)、[Lean 証明受理の契約（#73、仕様と反例の事前固定）](lean-admission-contract.md)

<a id="cap-gkr"></a>
## 規則と時刻から導く知識

研究提案の段階。有限範囲の参照実装はあるが、費用の優位は未確認。

|主張|判定|内容|
|---|---|---|
|[LS-GKR](LogiStream_Paper_v02_ja.md#LS-GKR)|PROPOSED|GKRによる生成的知識表現と時間依存の導出は研究提案であり、確立済みの機能ではない。|

関連する文書: [GKR：生成的知識表現と型付き時間依存関係の契約（#86）](gkr.md)、[#92 固定年齢ビューの費用内訳（合成 dev、実行前の条件）](gkr-cost-dev.md)

<a id="cap-amc"></a>
## 記憶の定期整理と技能抽出

研究提案の段階。有限の合成例で意味保存を試験しているが、長期の能力改善は未確認。

|主張|判定|内容|
|---|---|---|
|[LS-AMC](LogiStream_Paper_v02_ja.md#LS-AMC)|PROPOSED|AMCによる周期的・イベント駆動の記憶整理と技能抽出は研究提案であり、確立済みの機能ではない。|

関連する文書: [AMC：適応的記憶整理の契約（#94）](amc-consolidation.md)、[AMC：トランザクション型スナップショットと安全なロールバック（#99）](amc-transactions.md)、[#103 整理時期と復元の有無で変わる台帳の読取行数（合成 dev）](amc-schedule-dev.md)

<a id="cap-hme"></a>
## 役割と種類の異なる記憶

役割別記憶の等容量での改善は事前基準に届かなかった。異種記憶は、経路判定と固定ルーター切替の実験用コードがあるが、品質と費用の効果は未検証。

|主張|判定|内容|
|---|---|---|
|[LS-ROLE](LogiStream_Paper_v02_ja.md#LS-ROLE)|REFUTED|等容量条件での役割固有の改善は事前基準に届かなかった。初期の異容量比較では状態容量の効果と役割の効果を分離できない。|
|[LS-HME](LogiStream_Paper_v02_ja.md#LS-HME)|PROPOSED|同じ混合系列で異種経路が品質と総費用を改善するかを検証する。|
|[LS-HME-E](LogiStream_Paper_v02_ja.md#LS-HME-E)|PROPOSED|NoPE 候補の共有容量が偏りに強いかを検証する。|
|[LS-HME-ROUTER](LogiStream_Paper_v02_ja.md#LS-HME-ROUTER)|PROPOSED|版付き型判定と整合した読書きで探索費用を削減できるかを検証する。|
|[LS-HME-R](LogiStream_Paper_v02_ja.md#LS-HME-R)|PROPOSED|因果的な意味束縛とテンソル積で未知組合せに転移できるかを検証する。|
|[LS-HME-A](LogiStream_Paper_v02_ja.md#LS-HME-A)|PROPOSED|直交・アフィン更新が操作順を追跡できるかを検証する。|
|[LS-HME-W](LogiStream_Paper_v02_ja.md#LS-HME-W)|PROPOSED|不変の共有記憶を読む反復作業領域で探索を節約できるかを検証する。|

関連する文書: [二つの候補ストアと固定役割の切替（開発診断）](hme-two-store-dev.md)

<a id="cap-overall"></a>
## 総合的な優位性

全負荷での一律優位は限定範囲で反証済み。総合的な優位性は未解決。

|主張|判定|内容|
|---|---|---|
|[LS-POLICY](LogiStream_Paper_v02_ja.md#LS-POLICY)|POLICY|所有者方針は、新規性や構成要素数の最小化ではなく、総合的に最良のAIアーキテクチャを目指すことである。|
|[LS-CENTRAL](LogiStream_Paper_v02_ja.md#LS-CENTRAL)|UNRESOLVED|総合的なアーキテクチャの優位性は未解決である。|
|[LS-FRONTIER](LogiStream_Paper_v02_ja.md#LS-FRONTIER)|REFUTED|6経路の限定CPU比較における全負荷での一律優位の仮説は、その実験範囲で反証された。|

関連する文書: [アーキテクチャ改善の比較結果（後継あり）](architecture-metrics.md)

## 開発成果の状態

採用されていないことは、未実装や未計測を意味しない。軸ごとに読む。「統合後の変更」は、成果を統合した版と現在の実装ファイルの内容を比べる。変更があれば数値を確認し直す必要があるが、それだけで結論が誤りになるわけではない。呼び出し先の変更は検出しない。

|成果|事前登録|実装|正しさ|性能|一般化|独立再現|採用|統合|統合後の変更|
|---|---|---|---|---|---|---|---|---|---|
|[到達性の短絡判定](#f-reach-gate)|なし|実験用モジュール|限定範囲で照合済み|短縮と退行の両方を計測|未検証|記録なし|未採用|既定経路の外|なし|
|[検査済み行の優先](#f-row-first)|なし|実験用モジュール|限定範囲で照合済み|短縮と退行の両方を計測|未検証|記録なし|未採用|既定経路の外|なし|
|[追記分だけの再検査](#f-incr-audit)|なし|実験用モジュール|限定範囲で照合済み|短縮と退行の両方を計測|未検証|記録なし|未採用|既定経路の外|なし|
|[再登場した始点だけの行保持](#f-adaptive-rows)|なし|実験用モジュール|限定範囲で照合済み|短縮と退行の両方を計測|未検証|記録なし|未採用|既定経路の外|なし|
|[保持期間の自動選択](#f-retention-control)|なし|実験用モジュール|限定範囲で照合済み|短縮と退行の両方を計測|未検証|記録なし|未採用|既定経路の外|なし|
|[末尾辺だけの証明保持](#f-proof-budget)|なし|実験用モジュール|限定範囲で照合済み|短縮と退行の両方を計測|未検証|記録なし|未採用|既定経路の外|なし|
|[合流後の検査の共有](#f-shared-suffix)|なし|実験用モジュール|限定範囲で照合済み|短縮と退行の両方を計測|未検証|記録なし|未採用|既定経路の外|なし|
|[二分岐の共有と撤回後の切替](#f-branch-suffix)|なし|実験用モジュール|限定範囲で照合済み|短縮と退行の両方を計測|未検証|記録なし|未採用|既定経路の外|なし|
|[複数前提の代替証明の再検査](#f-horn-alternatives)|なし|再現スクリプト内の試作|限定範囲で照合済み|論理作業量だけ計測|未検証|記録なし|未採用|既定経路の外|なし|

## 限定成果への昇格の審査

開発成果 9 件のうち 1 件を[昇格の手順](promotion.md)で審査した。昇格しても採用や仮説の判定にはならない。

|成果|結論|満たさない条件|理由|再審査の条件|
|---|---|---|---|---|
|[複数前提の代替証明の再検査](#f-horn-alternatives)|見送り|反例の併記、範囲を限った主張文、論文の対応箇所|数値は再現したが、76.6%減は証明の種類が保持数に収まる例での値で、必要な証明が三種類の循環では作業量が3936から4503へ増える。この退行と、上限64が境界の値であることが報告に無く、論文に置く場所も決まっていない。|三種類の循環での増加と、上限64が境界の値であることを報告に加える。証明の種類数と保持数の関係を含む主張文に直し、論文の節と構成要素を決めてから、5条件を審査し直す。|

## 成果どうしの関係

矢印は土台から発展先へ向かう。点線は考え方だけの拡張を示す。隣り合う方式の組み合わせは一部を測定した。短絡判定と行の優先による回答の生成から、差分検査・保持・共有による検査までを通した構成と、同じ条件での単独・組み合わせ・除去の比較は未測定で、[#505](https://github.com/xmeta/LogiStream/issues/505) で扱う。

```mermaid
flowchart LR
  n0["改訂をまたぐ検査済み経路の選択保持（#74、#90、#91、#96）"]
  n1["到達性の短絡判定"]
  n0 --> n1
  n2["検査済み行の優先"]
  n1 --> n2
  n3["始点別に検査した経路と未導出の共有（#74、#76）"]
  n3 --> n2
  n4["追記分だけの再検査"]
  n0 --> n4
  n5["再登場した始点だけの行保持"]
  n4 --> n5
  n6["保持期間の自動選択"]
  n4 --> n6
  n7["末尾辺だけの証明保持"]
  n4 --> n7
  n8["合流後の検査の共有"]
  n7 --> n8
  n9["二分岐の共有と撤回後の切替"]
  n8 --> n9
  n10["複数前提の代替証明の再検査"]
  n9 -.-> n10
  n11["#69 循環対応・継続型タブリングと証明検査費用を考慮した探索計画の開発比較"]
  n11 --> n10
```

## 反例と対処

|成果|反例・退行|その後の対処|
|---|---|---|
|[到達性の短絡判定](#f-reach-gate)|同じ始点の間接経路だけを問うと時間比1.111に悪化|[検査済み行の優先](#f-row-first): 範囲内で解消|
|[到達性の短絡判定](#f-reach-gate)|終点の件数表だけが壊れると、試作自身の検査は空経路を受理する|[検査済み行の優先](#f-row-first): 一部だけ対処|
|[検査済み行の優先](#f-row-first)|短絡判定に対しては36列中20列でしか短縮しない|記録なし|
|[検査済み行の優先](#f-row-first)|受理側が履歴全体を再生する検査だけで約20〜24 ms かかる|[追記分だけの再検査](#f-incr-audit): 一部だけ対処|
|[追記分だけの再検査](#f-incr-audit)|先頭の版だけなら4条件中3条件で遅い|記録なし|
|[追記分だけの再検査](#f-incr-audit)|変動始点で行を保持すると PATO で約12%遅い|[再登場した始点だけの行保持](#f-adaptive-rows): 一部だけ対処|
|[再登場した始点だけの行保持](#f-adaptive-rows)|始点が変動する PATO では直前世代でも比1.053で遅い|記録なし|
|[再登場した始点だけの行保持](#f-adaptive-rows)|3群が順に現れると追加の一世代でも再利用に失敗する|[保持期間の自動選択](#f-retention-control): 範囲内で解消|
|[保持期間の自動選択](#f-retention-control)|常時3世代より速いのは9列だけで、混合の8列はすべて負けた|記録なし|
|[保持期間の自動選択](#f-retention-control)|4群の循環は予測範囲を超え、鎖の行を48回とも作り直す|記録なし|
|[保持期間の自動選択](#f-retention-control)|始点が変動すると、行破棄に対する時間比が ENVO 1.058、PATO 1.082 に悪化|記録なし|
|[末尾辺だけの証明保持](#f-proof-budget)|両方式が収まる128 KiB で長い経路を繰り返し復元すると時間比2.302|同じ報告の追試: 一部だけ対処。部分展開を追加し、経路外の更新・128 KiB では末尾辺比0.447、0.386、0.366に短縮。遠い順で毎回失効すると1.106|
|[末尾辺だけの証明保持](#f-proof-budget)|部分展開も、遠い順の照会で毎回失効すると1.204に悪化|記録なし|
|[合流後の検査の共有](#f-shared-suffix)|合流しない鎖では構築数が減らず、128 KiB で時間比1.613|記録なし|
|[合流後の検査の共有](#f-shared-suffix)|出口が複数ある始点は共有できず、始点別の検査に戻る|[二分岐の共有と撤回後の切替](#f-branch-suffix): 一部だけ対処|
|[二分岐の共有と撤回後の切替](#f-branch-suffix)|予算が1 KiB だと合成例の構築数が1536から3072に倍増し、時間比は1.254、1.139、1.358に悪化|同じ報告の追試: 一部だけ対処。再登場した組だけを分ける追試で構築数は1537に減ったが、短い側を撤回する条件の時間比は1.215|
|[二分岐の共有と撤回後の切替](#f-branch-suffix)|ENVO 固定・8 KiB で行構築が118回から1,539回に増えた|同じ報告の追試: 一部だけ対処。再登場した組だけを分ける追試で構築数は118回に戻ったが、単一出口方式に対する時間比は1.125|
|[複数前提の代替証明の再検査](#f-horn-alternatives)|証明を一つだけ保持すると同じ問題列の作業量が4416から4701に増える|同じ報告の追試: 範囲内で解消。二つ保持すると同じ問題列で1035に減る|
|[複数前提の代替証明の再検査](#f-horn-alternatives)|上限64で撤回を含む問題列では、判定できていた非導出32問がすべて保留になる|記録なし|

## 開発成果の詳細

<a id="f-reach-gate"></a>
### 到達性の短絡判定

一問のために始点別の全行検査を作らずに済む条件は何か。

`F-REACH-GATE` · [報告](reachability-shortcuts-dev.md) · [reachability_shortcuts.py](../logistream/experiments/reachability_shortcuts.py)、[test_reachability_shortcuts.py](../tests/test_reachability_shortcuts.py) · [PR #499](https://github.com/xmeta/LogiStream/pull/499) · [#74](https://github.com/xmeta/LogiStream/issues/74) [#76](https://github.com/xmeta/LogiStream/issues/76) · [能力](#cap-revision)

|指標|条件と対照|報告された結果|
|---|---|---|
|壁時計時間|ENVO・PATO の末尾2版差分、逐次と一括、対照は軽量差分|全24列で対照より短い|
|照合件数|独立な現役表からの探索と照合|延べ236,544問で判定一致|

確かめていないこと・前提: 信頼できる単一書込器が前提。一括時に全再構築より速いとは確定していない。独立検査の費用は計時外。

測定記録: [runs.jsonl](../results/reachability-shortcuts-dev/runs.jsonl)、[control.json](../results/reachability-shortcuts-dev/control.json)

<a id="f-row-first"></a>
### 検査済み行の優先

検査済みの行があるときに短絡判定の手間を省けるか。

`F-ROW-FIRST` · [報告](row-first-dev.md) · [reachability_shortcuts.py](../logistream/experiments/reachability_shortcuts.py)、[reachability_audit.py](../logistream/experiments/reachability_audit.py)、[test_row_first.py](../tests/test_row_first.py) · [PR #499](https://github.com/xmeta/LogiStream/pull/499) · [#74](https://github.com/xmeta/LogiStream/issues/74) [#76](https://github.com/xmeta/LogiStream/issues/76) · [能力](#cap-revision)

|指標|条件と対照|報告された結果|
|---|---|---|
|照合件数|ENVO・PATO、照会間隔3種、6 seed|延べ354,816問で判定不一致ゼロ|
|壁時計時間|同上、対照は軽量差分（SparseSupports）|36列中36列で短縮|
|壁時計時間|64辺の鎖、同じ始点の間接経路32,768問|対照比0.893（短絡判定は1.171）|
|壁時計時間|8層の合成グラフ、4,096問。始点候補1個と64個で、初期登録と回答生成から全履歴の再生検査まで。対照の通しの値は報告に無い|32.97 ms と 39.67 ms|

確かめていないこと・前提: 行の優先だけの効果は分離していない。受理側と生成側は探索実装の一部を共有する。未知の実グラフでの事前登録試験は未実施。

測定記録: [row-first-dev.jsonl](../results/row-first-dev.jsonl)、[row-first-audit-dev.jsonl](../results/row-first-audit-dev.jsonl)

<a id="f-incr-audit"></a>
### 追記分だけの再検査

受理側が版ごとに履歴全体を再生せずに検査できるか。

`F-INCR-AUDIT` · [報告](incremental-audit-dev.md) · [incremental_audit.py](../logistream/experiments/incremental_audit.py)、[test_incremental_audit.py](../tests/test_incremental_audit.py) · [PR #499](https://github.com/xmeta/LogiStream/pull/499) · [#74](https://github.com/xmeta/LogiStream/issues/74) [#76](https://github.com/xmeta/LogiStream/issues/76) · [能力](#cap-revision)

|指標|条件と対照|報告された結果|
|---|---|---|
|壁時計時間|ENVO・変動始点・連続16版・seed 811、対照は毎回全再生|644.32 → 44.85 ms|
|壁時計時間|ENVO・PATO の変動と固定、行破棄方式|全再生比で約92〜93%短縮|
|照合件数|改変した版・経路・異議・質問|改変800件を拒否|

確かめていないこと・前提: 単一書込・信頼できる検査側メモリが前提。並行アクセスと永続化は対象外。履歴全体の容量は制限していない。全再生と追記では索引の構築方式と保持上限も異なり、追記だけの効果には分離できない。

測定記録: [incremental-audit-dev.jsonl](../results/incremental-audit-dev.jsonl)、[audit-warm-dev.jsonl](../results/audit-warm-dev.jsonl)

<a id="f-adaptive-rows"></a>
### 再登場した始点だけの行保持

検査済みの行をいつまで残すか。

`F-ADAPTIVE-ROWS` · [報告](adaptive-audit-dev.md) · [adaptive_audit.py](../logistream/experiments/adaptive_audit.py)、[test_adaptive_audit.py](../tests/test_adaptive_audit.py) · [PR #499](https://github.com/xmeta/LogiStream/pull/499) · [#74](https://github.com/xmeta/LogiStream/issues/74) [#76](https://github.com/xmeta/LogiStream/issues/76) · [能力](#cap-revision)

|指標|条件と対照|報告された結果|
|---|---|---|
|壁時計時間|固定始点・直前世代・初回後15版、対照は行破棄|ENVO 0.491、PATO 0.421|
|行構築数|2群が交互に現れる合成例、もう一世代保持、対照は行破棄|512 → 64回（FIFO 保持も64回）|
|照合件数|乱数の更新列、直前世代方式。報告に件数は無く、試験コードで確認|250群で全履歴の再生検査と同じ回答を受理し、経路の改変と版違いを拒否|

確かめていないこと・前提: 方式間の自動選択はない。改良は反例を見た後の設計。長期の履歴増加とピークメモリは未評価。

測定記録: [adaptive-audit-dev.jsonl](../results/adaptive-audit-dev.jsonl)、[adaptive-counterexample-dev.json](../results/adaptive-counterexample-dev.json)、[grace-audit-dev.jsonl](../results/grace-audit-dev.jsonl)、[grace-counterexample-dev.json](../results/grace-counterexample-dev.json)

<a id="f-retention-control"></a>
### 保持期間の自動選択

照会の履歴から残す世代数を選べるか。

`F-RETENTION-CONTROL` · [報告](retention-control-dev.md) · [retention_control.py](../logistream/experiments/retention_control.py)、[test_retention_control.py](../tests/test_retention_control.py) · [PR #499](https://github.com/xmeta/LogiStream/pull/499) · [#74](https://github.com/xmeta/LogiStream/issues/74) [#76](https://github.com/xmeta/LogiStream/issues/76) · [能力](#cap-revision)

|指標|条件と対照|報告された結果|
|---|---|---|
|壁時計時間|末尾48変更・初回後、対照は行破棄|40列中33列で速い|
|保持した出典番号数|seed 841・変動始点、対照は常時3世代|延べ保持数の比は約0.263|
|行構築数|3群の循環（合成）、長さ64の鎖をたどる1行だけの再構築。毎版ほかに31行の構築があり、数に含まない。対照は始点数だけで選ぶ方式|48 → 6回|
|照合件数|末尾の出典だけを毎回置き換える合成例|新しい証拠を返すことを全件確認|

確かめていないこと・前提: 閾値と最大3世代は開発用の仮定。出典番号の個数はプロセスのメモリ量ではない。

測定記録: [retention-control-dev.jsonl](../results/retention-control-dev.jsonl)、[retention-footprint-dev.jsonl](../results/retention-footprint-dev.jsonl)、[retention-probe-dev.jsonl](../results/retention-probe-dev.jsonl)

<a id="f-proof-budget"></a>
### 末尾辺だけの証明保持

同じバイト上限で何を保存すべきか。

`F-PROOF-BUDGET` · [報告](proof-budget-dev.md) · [proof_budget.py](../logistream/experiments/proof_budget.py)、[test_proof_budget.py](../tests/test_proof_budget.py) · [PR #499](https://github.com/xmeta/LogiStream/pull/499) · [#74](https://github.com/xmeta/LogiStream/issues/74) [#76](https://github.com/xmeta/LogiStream/issues/76) [#206](https://github.com/xmeta/LogiStream/issues/206) · [能力](#cap-revision)

|指標|条件と対照|報告された結果|
|---|---|---|
|証拠容器のバイト数|長さ128の合成鎖、1行の証拠容器、対照は全経路の保存|75,856 → 4,688 B|
|壁時計時間|公開版差分、8・32 KiB、対照は全経路の LRU|48列中43列で速い|
|照合件数|乱数の更新列、保存形式と入替方式の全組み合わせ。報告に件数は無く、試験コードで確認|150群で既存の索引方式と同じ証拠を返す|

確かめていないこと・前提: 容器のバイト数は台帳・管理情報・一時領域を含まない。管理情報を含む Python の割当ピークは全経路の約0.87〜1.27倍で、増える条件もある。プロセス全体のメモリは未測定。

測定記録: [proof-budget-dev.jsonl](../results/proof-budget-dev.jsonl)、[prefix-budget-dev.jsonl](../results/prefix-budget-dev.jsonl)、[prefix-order-dev.jsonl](../results/prefix-order-dev.jsonl)

<a id="f-shared-suffix"></a>
### 合流後の検査の共有

異なる始点が合流した先の検査を一度で済ませられるか。

`F-SHARED-SUFFIX` · [報告](shared-suffix-dev.md) · [shared_suffix.py](../logistream/experiments/shared_suffix.py)、[test_shared_suffix.py](../tests/test_shared_suffix.py) · [PR #499](https://github.com/xmeta/LogiStream/pull/499) · [#74](https://github.com/xmeta/LogiStream/issues/74) [#76](https://github.com/xmeta/LogiStream/issues/76) [#206](https://github.com/xmeta/LogiStream/issues/206) · [能力](#cap-revision)

|指標|条件と対照|報告された結果|
|---|---|---|
|行構築数|32始点が64辺の経路へ合流する合成例、8 KiB、経路外の更新、対照は始点別の末尾辺方式|1536 → 1回|
|壁時計時間|公開版差分、対照は始点別の末尾辺方式|48列中33列で速い|
|照合件数|自己辺を含む3頂点の有向グラフすべて|512通り × 9問で全証拠が一致|

確かめていないこと・前提: 共有は1段に限る。検査側が出口数と出典索引を正しく保つことが前提。

測定記録: [shared-suffix-dev.jsonl](../results/shared-suffix-dev.jsonl)、[shared-suffix-fused-dev.jsonl](../results/shared-suffix-fused-dev.jsonl)

<a id="f-branch-suffix"></a>
### 二分岐の共有と撤回後の切替

出口が二つある場合も共有し、撤回後に別の経路を選べるか。

`F-BRANCH-SUFFIX` · [報告](branch-suffix-dev.md) · [branch_suffix.py](../logistream/experiments/branch_suffix.py)、[test_branch_suffix.py](../tests/test_branch_suffix.py) · [PR #499](https://github.com/xmeta/LogiStream/pull/499) · [#74](https://github.com/xmeta/LogiStream/issues/74) [#76](https://github.com/xmeta/LogiStream/issues/76) [#206](https://github.com/xmeta/LogiStream/issues/206) · [能力](#cap-revision)

|指標|条件と対照|報告された結果|
|---|---|---|
|照合件数|自己辺あり3頂点の512グラフと、自己辺なし4頂点の4,096グラフ|全70,144問の証拠が既存方式と一致|
|壁時計時間|公開版差分、対照は単一出口の共有|32列中10列でだけ速い|
|行構築数|合成の二分岐、8 KiB、短い側を撤回、対照は単一出口の共有|1536 → 84回|

確かめていないこと・前提: 出口が三つ以上なら始点別の検査に戻る。再登場時だけ分割する追試でも公開版差分の優位は得られていない。

測定記録: [branch-suffix-dev.jsonl](../results/branch-suffix-dev.jsonl)、[repeated-fork-dev.jsonl](../results/repeated-fork-dev.jsonl)

<a id="f-horn-alternatives"></a>
### 複数前提の代替証明の再検査

撤回後に、保存した別の Horn 証明を再検査して再探索を省けるか。

`F-HORN-ALTERNATIVES` · [報告](horn-alternatives-dev.md) · [horn_alternatives.py](../reproduction/horn_alternatives.py)、[test_horn_alternatives.py](../tests/test_horn_alternatives.py) · [PR #499](https://github.com/xmeta/LogiStream/pull/499) · [#204](https://github.com/xmeta/LogiStream/issues/204) [#205](https://github.com/xmeta/LogiStream/issues/205) · [能力](#cap-proof-search)

|指標|条件と対照|報告された結果|
|---|---|---|
|論理作業量|根拠が交替する合成96問、作業上限256、2証明を保持、対照は保存なし|4416 → 1035（約76.6%減）|
|照合件数|作業上限256、表の全条件|独立の不動点計算と全条件で一致|

確かめていないこと・前提: 合成した一つの規則集合だけ。実時間とバイト数は未測定。規則の改訂は対象外。

測定記録: [horn-alternatives-dev.jsonl](../results/horn-alternatives-dev.jsonl)
