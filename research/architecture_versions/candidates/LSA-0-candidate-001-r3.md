# LSA-0-candidate-001-r3

## 識別、範囲、採否

- ID: LSA-0-candidate-001-r3
- 親: LSA-0。先行候補: [r1](LSA-0-candidate-001-r1.md)・[r2](LSA-0-candidate-001-r2.md) は不変。
- 固定ソース: [f06caa62b418f3c6d280a46b4362709b1b485c9c](https://github.com/xmeta/LogiStream/tree/f06caa62b418f3c6d280a46b4362709b1b485c9c)。#529 の限定開発対照が統合済みの時点。
- 実装・互換版: r2 構想（版固定/版追随ハンドル、承認世代との統合）の実装版は未定（implementation_sha=null）。#529 は別の有限実行 seam のみ。
- 採否: PROPOSED。既定経路と current=LSA-0 を維持し、昇格しない。

## 構成、データフロー、r2との差分

r1/r2 は版・文脈・現在の証拠/権限を束縛し、訂正後に由来を検証する構想である。今回の追補は、その構想の製品実装やスナップショット受付との統合ではなく、
[#529](https://github.com/xmeta/LogiStream/pull/529) の限定された、版・文脈の期待入力に対する証拠再提示の実コードを用いた固定条件の機構比較である。

明示入力（固定 schema/PATO 規定の限定値プロファイル）→ 原本整数 Horn Query 2 goals → 原本規則で検証済みの正証明と完全 cut
→ 直前に得た決定票があれば新しい期待 Query/版/文脈への拘束を検査し、残りの同一 cap で必要時に全生成へ fallback。
UNKNOWN の後は旧決定票を保持しない。他の列や mode から証拠を持ち込まない。
署名や発行元の真正性、ACL/承認世代/並行受付の保証ではない。有限プロファイルの既存契約を変更しない。

## 固定比較と測定対象

[事前固定 plan](../evidence/LSA-0-candidate-001-r3/plan.json) の3列×8照会×3 mode。各照会の共通総論理capは4,096 tick。
A は同一の有効な照会反復、B は版・文脈の交替、C は同一版で同じ照会、同結論別根拠、訂正相当の異なる期待入力・観測欠落・未観測を混合する（実 ledger の訂正イベントを発行したのではない）。
対照は常時 evaluate、候補は初回/直前決定票なしの場合 evaluate、決定票ありなら recheck を実行して UNKNOWN の場合だけ残cap（4,096 − recheck.used）で evaluate。
両手法の最終結論・元版/文脈への binding・正証明と完全cut・UNKNOWNの部分証拠非公開を手ラベル及び原本規則の独立閉包/証拠検査で照合する。

論理tick は実際の固定 Python 核/原本検査の used の和。Python 3.12.16、固定公開6モジュールの Git blob と SHA-256 を照合し、隔離された read-only 実行でメモリ内 compile+exec。
物理 CPU 時間、RSS、壁時計、I/O、変換/束縛/キャッシュ運用等の前処理、全ライフサイクル費用は未測定。
公式 validator、OWL等価性、実データ、実製品利用の評価ではない。

## 実測、独立証拠、制約

| 列 | mode | 常時再生成 tick | 再検査＋必要時再生成 tick | 削減 |
|---|---|---:|---:|---:|
| A 同一 | whole | 2440 | 494 | 79.75% |
| A 同一 | cone | 3160 | 584 | 81.52% |
| A 同一 | suspended | 1576 | 386 | 75.51% |
| B 交替 | whole | 2552 | 2552 | 0% |
| B 交替 | cone | 3282 | 3282 | 0% |
| B 交替 | suspended | 1675 | 1675 | 0% |
| C 混合 | whole | 2585 | 2295 | 11.22% |
| C 混合 | cone | 3316 | 2934 | 11.52% |
| C 混合 | suspended | 1785 | 1604 | 10.14% |

固定合成72ペア＝144最終出力、各手法66決定/6 UNKNOWN。72/72で結論・証拠・期待 binding 一致、誤受理0、上限超過0。
A 各modeで初回1 eval・7再検査成功（計189tick）、B 各modeで7拒否（計0 metered tick）・7 fallback。
C 各modeで初回/直前UNKNOWN後の3 eval、再検査5（成功1=31tick、拒否4=0 metered tick）・4 fallback。
各mode/列を独立して報告し、異なる mode を合算して性能を主張しない。

- [原計測の全72行 raw 結果](../evidence/LSA-0-candidate-001-r3/result.json)（SHA-256 `0d2f87cbcdbd972147a5239fb78d96ebfd58a6782ca8f118eebbba0d60aff413`）には各照会の実際の枝、status/reason/used/binding SHA・証拠IDを含む。
- [独立再計算記録](../evidence/LSA-0-candidate-001-r3/independent.json) は測定runner・技術実装/査読非関与の別担当による独自loopを記録。両実行が canonical rows SHA-256 `d19fd467f40c4b67751977f1d4daacd1a743d65adbfe63ffe766e93ad6469218` と一致し、72/72行の全フィールド/9集計一致。版の採否とは別。
- [原計測runner](../evidence/LSA-0-candidate-001-r3/producer_runner.py)、[独立runner](../evidence/LSA-0-candidate-001-r3/independent_runner.py) は実行された原文。単独CLIでなく、以下の歴史再生入口から入力を供給する。

B の0は計測対象カウンタ上の拒否が0であって、再検査の前処理が無料という意味ではない。実時間では負担が増える可能性がある。
固定72ペアには論理tickの逆転はなかった。正のtickを消費した再検査失敗＋全生成fallbackでは費用増加、残cap不足では品質/被覆低下があり得るが、この条件は未測定。安全性の評価を費用だけで代替しない。

## 再現と将来比較

リポジトリ直下で：
- `python -m reproduction.cellxgene_recheck_cost_history`：固定記録/計数/証拠/ハッシュの構造検算。現在の核を実行しない。
- `python -m reproduction.cellxgene_recheck_cost_history --replay`：固定 Git commit の6原本が既にローカルに存在する非partial/promisor checkout でのみ、ネット取得なしの歴史再生。計測値は固定版のみに照合し、将来版をこの値に固定しない。各実行workerは `-I -S -B`。不足したローカル Git オブジェクトは失敗とする。
- `python -m unittest tests.test_cellxgene_recheck_cost_history -v`：固定plan/計数/証拠整合/索引構造のテスト。歴史 Git 再生は通常のテストに要求しない。

測定前に固定の実用負荷、品質・安全・期限、同一予算、資源上限、反復数、非劣化・実用改善幅・不確実性条件を定める。r1/r2 の入口・版/承認世代/永続化/競合等の条件も残る。
証拠誤受理、未検査の旧証拠、品質/資源条件未達・未測定なら候補のまま停止する。

## 採否と復帰

r3 は #529 seam の限定論理tick実行証拠を追加するだけであり、本体の機構統合やアーキテクチャ昇格は行わない。既定の明示現版照会/原本検査/全生成が復帰先で、以前の証拠や権限を復元しない。
