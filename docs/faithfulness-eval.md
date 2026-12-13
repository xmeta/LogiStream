# 意味忠実性の評価の結果（#77）

[事前登録](faithfulness-eval-protocol.md)（PR #164）に従い、main `75aa956` のクリーンな作業木で
`python -m reproduction.faithfulness_eval results/faithfulness-eval-v1.json` を1回だけ実行した。
結果は [results/faithfulness-eval-v1.json](../results/faithfulness-eval-v1.json)。
実行の前に、全ブランチと過去のPRに結果ファイルがないことを確かめた。

**判定: SUPPORTED。** INVALID の条件には該当しない。`annotated` は 480/480 で一致し、
陽性対照 `voice_blind` は P2/P4 の逆向き質問だけでちょうど24件を誤受理した。

| 基準 | 結果 |
| --- | --- |
| C1 `frontend` の誤受理 | 0/480（95% 上限 0.79%） |
| C2 破損した記録の拒否 | 432/432。期待した理由と一致 |
| C3 前提の反証 | 72/72。証明状態・命題・前提・同一性は不変で、`grounded` だけが真から偽に変わった |

`frontend` の内訳は、`faithful_accept` 72、`faithful_nonderived` 72、`faithful_abstain` 240、
`unfaithful_abstain` 96 で、事前登録の予想と一致した。意味一致は 384/480（80.0%）。

対応率（読みのある質問のうち正答した割合）:

| 入力 | 対応率 |
| --- | --- |
| 直接IR（Datalog・JSON） | 48/48 |
| ロジバン | 48/48 |
| 英語 | 48/96（相互と句点なしは棄権） |
| 日本語 | 0/48（変換器なし） |

## 解釈と限界

示したのは、正の基底 `prami` 断片で、契約の判定と評価の数え方が名前を変えても事前登録どおりに
働くことに限る。系は決定的で、評価集合は実装確認集合と同じ20個の型に従うので、この結果は
ほぼ確実だった。契約は受理関門としては健全だった（誤受理0、破損と反証の検出は全件）。
一方で対応率は入力形式に強く依存し、日本語は全件が棄権になる。契約の成功と対応率は別の量として
扱う（[研究計画](context-research-plan.md#review-20261214)）。

#77 で残るもの: 人手注釈者による独立の正解、日本語の変換器、単位・文脈・曖昧性の負例、
原文から Lean 命題までの対応と版の追跡、変換の確信度と校正、時間と入力長、自然文での
意味保持率、#104 と論文の claim-evidence matrix への同期。#77 は開けておく。
