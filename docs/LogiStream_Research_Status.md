# LogiStream v0.2 — 研究状況追補（改訂草稿）

> **2026-12-13 時点の履歴です。** 現行の主張は[v0.2 統合改訂草稿](LogiStream_Paper_v02_ja.md)、研究成果の全体は[能力と研究成果](research-map.md)にあります。当時は未実行だった Stage C（#56）にも、その後に結果が出ています。

2026-12-13 / 観測対象 main `03d96c035812c942ed95bb1895a62d5f20b19a09`。

本稿は[初版論文](LogiStream_Paper_ja.md)に対する現行研究の追補であり、独立した完全版論文でも正式受入判定でもない。初版の数理命題、数値実験および原記録は変更せず保存する。現時点の主要16主張を[研究管理台帳](../research/registry.json)と対応付ける。全主張の網羅的査読は未完了である。

## 1. 最上位目的と既定経路

<a id="LS-POLICY"></a>
### LS-POLICY — POLICY

所有者方針は、新規性や構成要素数の最小化ではなく、総合的に最良のAIアーキテクチャを目指すことである。

関連: [#68](https://github.com/xmeta/LogiStream/issues/68)、[#70](https://github.com/xmeta/LogiStream/issues/70)。Issueは計画・方針の参照であり実験証拠ではない。

<a id="LS-DIRECT"></a>
### LS-DIRECT — OBSERVED

Phase 5の受入済み有限範囲では、検査付き直接推論、厳密辞書、原記録からの再計算を既定として維持する。

関連: [#37](https://github.com/xmeta/LogiStream/issues/37)。資料: [E-PHASE5](../docs/phase5.md)。

<a id="LS-CENTRAL"></a>
### LS-CENTRAL — UNRESOLVED

総合的なアーキテクチャの優位性は未解決である。

関連: [#44](https://github.com/xmeta/LogiStream/issues/44)、[#68](https://github.com/xmeta/LogiStream/issues/68)、[#70](https://github.com/xmeta/LogiStream/issues/70)。資料: [E-FRONTIER](../docs/system-frontier.md)、[E-PHASE5](../docs/phase5.md)。

## 2. ニューラル機構の評価と反証

<a id="LS-FRONTIER"></a>
### LS-FRONTIER — REFUTED

6経路の限定CPU比較における全負荷での一律優位の仮説は、その実験範囲で反証された。

関連: [#44](https://github.com/xmeta/LogiStream/issues/44)。資料: [E-FRONTIER](../docs/system-frontier.md)。

<a id="LS-ROLE"></a>
### LS-ROLE — REFUTED

等容量条件での役割固有の改善は事前基準に届かなかった。初期の異容量比較では状態容量の効果と役割の効果を分離できない。

関連: [#45](https://github.com/xmeta/LogiStream/issues/45)。資料: [E-ROLE](../docs/role-controls.md)、[E-PHASE5](../docs/phase5.md)。

<a id="LS-STAGEA"></a>
### LS-STAGEA — OBSERVED

Stage Aは探索的な進行ゲートを通過したが、確証的な支持・採用判定ではない。

関連: [#55](https://github.com/xmeta/LogiStream/issues/55)。資料: [E-STAGEA](../docs/phase6-stage-a.md)。

<a id="LS-CD"></a>
### LS-CD — REFUTED

Stage Bの対照デコードによる差は+0.97ポイント、95%区間は[+0.04, +1.89]ポイントで、事前基準+3ポイントに届かなかった。

関連: [#55](https://github.com/xmeta/LogiStream/issues/55)。資料: [E-STAGEB](../docs/phase6-stage-b.md)。

<a id="LS-DEPTH"></a>
### LS-DEPTH — UNRESOLVED

観測時点でStage Cの適応深度実験のマニフェストは固定されたが、評価データは未生成である。

関連: [#56](https://github.com/xmeta/LogiStream/issues/56)。資料: [E-STAGEC](../docs/phase6-stage-c.md)。

## 3. 知識・証明・継続学習の研究提案

<a id="LS-PGEM"></a>
### LS-PGEM — PROPOSED

PGEM/ECLによる型付き認識論的信頼管理とLean証明受入は研究提案であり、確立済みの機能ではない。

関連: [#71](https://github.com/xmeta/LogiStream/issues/71)、[#72](https://github.com/xmeta/LogiStream/issues/72)、[#73](https://github.com/xmeta/LogiStream/issues/73)、[#74](https://github.com/xmeta/LogiStream/issues/74)、[#75](https://github.com/xmeta/LogiStream/issues/75)。Issueは計画・方針の参照であり実験証拠ではない。

<a id="LS-GKR"></a>
### LS-GKR — PROPOSED

GKRによる生成的知識表現と時間依存の導出は研究提案であり、確立済みの機能ではない。

関連: [#86](https://github.com/xmeta/LogiStream/issues/86)、[#92](https://github.com/xmeta/LogiStream/issues/92)。Issueは計画・方針の参照であり実験証拠ではない。

<a id="LS-AMC"></a>
### LS-AMC — PROPOSED

AMCによる周期的・イベント駆動の記憶整理と技能抽出は研究提案であり、確立済みの機能ではない。

関連: [#94](https://github.com/xmeta/LogiStream/issues/94)、[#103](https://github.com/xmeta/LogiStream/issues/103)。Issueは計画・方針の参照であり実験証拠ではない。

## 4. 外部データ・継続知識の追加実験

<a id="LS-TRANSFER"></a>
### LS-TRANSFER — OBSERVED

外部合成生成器の600件に対する検査済み回答数は32件から497件へ増加したが、一般的な自然言語理解を実証していない。

関連: [#46](https://github.com/xmeta/LogiStream/issues/46)。資料: [E-TRANSFER](../docs/external-transfer.md)。

<a id="LS-REVISION"></a>
### LS-REVISION — OBSERVED

改訂をまたぐ探索木の保持は固定始点の初回試験で有望だったが、独立再実行では事前速度基準を再現できず、速度仮説の支持は保留された。

関連: [#74](https://github.com/xmeta/LogiStream/issues/74)、[#76](https://github.com/xmeta/LogiStream/issues/76)。資料: [E-REVISION](../docs/revision-forest.md)。

<a id="LS-POINT"></a>
### LS-POINT — OBSERVED

4,096頂点の合成点対点探索で双方向探索は全域・一様条件の基準を満たしたが、領域分割条件では負例があり、成分フィルタの追試を含めて既定経路は変更されていない。

関連: [#74](https://github.com/xmeta/LogiStream/issues/74)、[#76](https://github.com/xmeta/LogiStream/issues/76)。資料: [E-POINT](../docs/point-reachability.md)。

<a id="LS-CUTS"></a>
### LS-CUTS — OBSERVED

再利用境界と一意辺による分割は2領域で有望だったが、8領域を含む主基準は未達であり、一般的な速度優位は確立していない。

関連: [#74](https://github.com/xmeta/LogiStream/issues/74)、[#76](https://github.com/xmeta/LogiStream/issues/76)。資料: [E-CUTS](../docs/reusable-cuts.md)。

<a id="LS-ENVO"></a>
### LS-ENVO — OBSERVED

ENVO公開4版の実験では一意辺による分割が発生せず、現役記録索引も時間半減の基準に届かなかった。識別子衝突によって499〜512対の余分な到達関係が生じた。

関連: [#46](https://github.com/xmeta/LogiStream/issues/46)、[#74](https://github.com/xmeta/LogiStream/issues/74)、[#76](https://github.com/xmeta/LogiStream/issues/76)。資料: [E-ENVO](../docs/envo-revisions.md)。

## 5. アーキテクチャと信頼境界（研究提案）

X/Y/Z/Pは初版の機構候補として保持する。入力・観測を型付き意味IRへ変換する際には、原文と命題の意味同一性の問題を形式証明から分離する。既定の有限推論経路とニューラル候補生成は異なる役割を持ち、候補生成の結果を未検査のまま確定知識に昇格させない。

PGEM/ECLは証明・採用公理・観測・予測・仮説・不確実性を区別する。指定理論内の形式的確実性は経験的な真理確率1.0とは別の型として表す。Lean連携には理論ID、依存公理、検証器版、命題の同一性を監査する必要がある。撤回、非導出、否定は区別する。同一出典を再掲しただけでは独立証拠を増やさない。

GKRは基礎事実B、イベントE、規則R、照会時点tから K(t)=F(B,E_{≤t},R,t) を導出する候補である。例えば満年齢は生年月日・暦・照会時点に依存する。導出が可能な場合でも、観測履歴の削除や一意な逆算は許されない。既存DBの仮想ビュー・イベントソーシング・増分推論と比較する。

AMCは原記録を保存したまま派生表現を整理し、規則・技能・索引・学習候補を生成する。厳密等価、近似要約、新規一般化を同じ処理として扱わない。公開前の版照合、検証、失効、競合、ロールバックを研究する。候補の再利用や学習は新たな観測や操作権限を生まない。

## 6. 評価設計と限界

期間Hの総費用は取得・照会・検査・検索・改訂・整理・学習・復旧に分ける。同じ品質・証拠要件で時間、メモリ、永続容量、棄権、誤受理、能力を比較し、必要な構成の複雑性と相乗効果も評価する。強い通常DB、記号推論、既存ニューラルモデルを対照とし、負の結果も保存する。評価方法は研究提案であって優位性の数学的証明ではない。

この追補の数値は保存済み実験からの報告であり、本稿の改訂作業で新たな実験は実施していない。研究台帳は報告と選択された結果ファイルを固定するが、すべての実行ログ、重み、外部データ、全論文記述を網羅しない。再現性・独立性・正式受入の範囲は各資料を参照する。未確定の実験実行版は推測で補わない。

## 7. 今後の研究

[#68](https://github.com/xmeta/LogiStream/issues/68)、[#70](https://github.com/xmeta/LogiStream/issues/70) の方針の下で、[#69](https://github.com/xmeta/LogiStream/issues/69) のニューラル方式が有効な条件の特定、[#71–75](https://github.com/xmeta/LogiStream/issues/71) の信頼管理、[#86–93](https://github.com/xmeta/LogiStream/issues/86) の生成的知識表現、[#94–103](https://github.com/xmeta/LogiStream/issues/94) の記憶整理・継続学習を進める。既定経路と受入済み証拠を維持し、完全なv0.2論文と主張の網羅的対応は[#104](https://github.com/xmeta/LogiStream/issues/104)で管理する。
