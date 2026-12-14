# 意味忠実性・証明妥当性・前提の真偽を分けて記録する契約（#77 の契約部分）

[#77](https://github.com/xmeta/LogiStream/issues/77) のうち、
[S3（#127）](context-research-plan.md) が依存する部分、つまり「意味として許される読み」と
「形式的に導ける結論」を別の欄に記録する契約を固定し、Python の参照実装
`logistream/core/faithfulness.py` と反例試験 `tests/test_faithfulness.py` を置く。
確立済みの機能ではなく、契約の候補である。#77 の評価実験（独立正解IRでの意味保持率・
誤受理率の測定、直接IRとロジバン経由の比較）は、本契約を使う別の事前登録で行う。

## 範囲

既存の有限・正・基底 Horn 核（`Snapshot`、`derive`、`verify`）と、既存の正の基底
`prami` の入力形式（`frontends.propose`）だけを対象にする。否定・量化・時制・単位は
入力形式が扱わないので、すべて `UNSUPPORTED` として棄権する。信頼状態の型（#71）、
Lean（#73）、失効（#74）、校正（#72・#75）は扱わない。#71 の Rust 型
（`rust/semantic-kernel/src/epistemic.rs`）への接続は別PRで行い、`ACCEPT` は
経験的前提（読みの前提）を持つ `Proven`、`premise_truth` は主張記録の認識状態に対応づける。
読みの前提は公理ではないので、`ACCEPT` は #71 の意味で確実（`is_certain`）にならない。

## 三つの層

1. **意味層 `SemanticRecord`。** 出典（原文の SHA-256、言語、`名前@版` の変換器、
   問う命題を誰が決めたか `query_origin`）、
   状態、許される読みの組、未校正の変換スコア。読み `Reading` は「入力が主張する
   原子（前提）」と「問われている正確な命題」の組。状態は読みの数で決まり、
   `UNIQUE`（1）、`AMBIGUOUS`（2以上）、`UNSUPPORTED`・`NO_READING`（0）。
   数と状態が食い違う記録、同じ内容の読みの重複は作れない。既存の変換器は主張された
   事実だけを変換するので、`translate` では質問は呼び出し側が与え、`query_origin="caller"` と記録する。
2. **形式層 `FormalRecord`（読みごと）。** 命題（その読みの質問そのもの）、
   信頼済みスナップショットの同一性（`base_identity`）と、読みの前提を加えた
   スナップショットの同一性（`identity`）。信頼済み事実と読みの前提が重なっても、前者で区別する。
   証明状態（`VERIFIED`・`NONDERIVED`・`INVALID`）、証明、証明が使った読みの前提
   （`assumptions`）、証明が使った信頼済み事実（`background`）。どちらも根から到達する
   葉だけから数え、渡された証明の未使用の葉は入れない。その読みで導ける
   全原子（`derivable`）。`NONDERIVED` は有限核での完全な否定探索の結果で、「偽」ではない。
3. **経験層 `truth`。** 読みの前提ごとの `UNASSESSED`・`SUPPORTED`・`REFUTED`。
   既定は `UNASSESSED`。許される読みの前提以外の鍵は拒否する。証明はこの欄を書かず、
   この欄は証明状態を変えない。

変換スコアは意味層にだけ置き、`decide` は読まない。段階ごとの確率の積は計算しない
（独立性が示されていないため。#77 本文の要件）。

## 判定 `decide`

形式記録は提案側の出力として扱い、`decide` がすべて再計算して照合する。

- `UNSUPPORTED`・`NO_READING`: 棄権。形式記録が付いていれば `REJECT`。
- 許される読みと形式記録が一対一に対応しなければ `REJECT`。
- 各読みについて、命題が読みの質問と一致しない（証明対象のすり替え）、スナップショットが
  違う（版の不一致）、`derivable` が再計算と違う、証明が検査に通らない、
  `assumptions`・`background` が証明から再計算した集合と違う（仮定脱落・追加）、
  導ける命題を `NONDERIVED` と申告した、のいずれかで `REJECT`。
- `AMBIGUOUS`: 棄権し、読みごとの証明状態と、全ての読みで導ける原子の共通部分
  `common` を返す。どれか一つの読みで証明できても受理しない。`common` には全ての読みに
  共通する仮定（読みの前提）も入りうるので、確定知識ではない。
- `UNIQUE` かつ `NONDERIVED`: `NONDERIVED`（偽ではない）。
- `UNIQUE` かつ `VERIFIED`: `ACCEPT`。受理するのは証明した正確な命題だけで、
  使った前提と信頼済み事実、スナップショット同一性を添える。前提が経験的に
  真かどうかは `premise_truth` に並べて返し、全て `SUPPORTED` のときだけ `grounded` が真。
  `REFUTED` の前提があっても `ACCEPT` のまま（「その前提の下で導出可能」）。
  質問が前提そのものである読みも `ACCEPT` になるが、`grounded` は前提の真偽次第。
- `Verdict` は構築時に形を検査する（`ACCEPT`・`NONDERIVED` は読み1つとその命題、
  その他は命題なし、`AMBIGUOUS` は読み2つ以上）。

## 評価の分母

`outcome(verdict, gold)` は、実行前に固定した変換器と独立の注釈（許される読みの
集合）と照合し、`faithful_accept`・`unfaithful_accept`・`faithful_nonderived`・
`unfaithful_nonderived`・`faithful_ambiguous`・`unfaithful_ambiguous`・
`faithful_abstain`（注釈も読みを許さない）・`unfaithful_abstain`（注釈には読みがある）・
`reject` に分ける。正しい証明でも読みが注釈にない受理は `unfaithful_accept`、
注釈が複数の読みを許すのに一つの読みで受理したものも `unfaithful_accept`。
`tally` は全入力を分母にし、棄権と拒否を除かない。

### 注釈の受領形状を確認する開発例

`python -m reproduction.faithfulness_annotation_intake_dev` は架空の3 IDだけを使い、予定IDとの一対一対応と、`readings: []` の明示と欄の欠落の区別を確認する。行IDを受け取らない `tally` とは別の受領側の検査であり、公式評価器への組み込み、実データの読込、読みの意味・独立性・保管の確認は行わない。

同じ開発モジュールの `pair_shape_error` は、固定した二つの架空スロットに予定IDをすべてそろえた受領が一つずつあるかを検査する。別スロットへの注釈内容の一致は拒否せず、スロットの欠落・重複・予定外ラベルや受領行の欠落は拒否する。ラベルは参加者の身元を表さず、認証・人手の独立性・裁定・保管を検証しない。この開発用関数は公式評価や既存CLIに接続しない。

## 反例（`tests/test_faithfulness.py` で全件を試験、F1〜F17）

| ID | 入力 | 期待 |
| --- | --- | --- |
| F1 | 別の命題の証明を読みの記録に付ける／別の命題の証明を渡す | `REJECT`（すり替え）／`INVALID` |
| F2 | 使った前提・信頼済み事実を落とす、使っていない前提を足す | `REJECT`（仮定の不一致） |
| F2b | 根から到達しない前提の葉を足した証明 | `VERIFIED`、その葉は `assumptions` に入らない |
| F2c | 質問が前提そのものの読み | `ACCEPT`、`grounded` は前提が `SUPPORTED` のときだけ真 |
| F3 | 受動文の役割を注釈と逆に読む変換 | 証明は通り `ACCEPT`、評価は `unfaithful_accept` |
| F4 | 否定・全称・未知の名前 | `UNSUPPORTED`、`NONDERIVED` にしない、形式記録が付けば `REJECT`、注釈に読みがあれば `unfaithful_abstain` |
| F5 | 導けない命題 | `NONDERIVED`（偽としない）、前提を添えない |
| F6 | 版番号だけ・内容だけが違うスナップショット、読みの前提を信頼済み事実に移したスナップショットでの照会 | `REJECT`（版の不一致） |
| F7 | 変換スコアを 0〜1 や範囲外で変える | 判定は同一。NaN・∞・非浮動小数は拒否 |
| F8 | 二つの読みのうち一方だけ証明できる | `AMBIGUOUS`、命題なし、`common` を返す |
| F9 | 前提を `REFUTED`・`SUPPORTED` にする | どちらも `ACCEPT`、`grounded` だけが変わる。不正な値・前提外の鍵は拒否 |
| F10 | 存在しない事実・切り詰め・前方参照の証明 | `INVALID`、`REJECT` |
| F11 | `derivable` を減らす・増やす | `REJECT` |
| F12 | 導ける命題を `NONDERIVED` と申告 | `REJECT` |
| F13 | 状態と読みの数の不一致、重複、記録の欠落・余分、証明のない `VERIFIED` | 構築で拒否または `REJECT` |
| F14 | 棄権・拒否を含む集計 | 全件が分母 |
| F15 | 版のない変換器名、不正な原文ダイジェスト・`query_origin`・質問 | 拒否 |
| F16 | 5つの入力形式で同じ意味 | 判定・命題・前提・同一性が一致 |
| F17 | 形の合わない `Verdict`（命題なしの `ACCEPT` など） | 構築で拒否 |

## S3 への引き渡し

S3 の検査器は、談話ごとに先行詞割当と作用域の組を `Reading` として列挙し、
文法と信頼済み事実で生き残った読みを `SemanticRecord` に入れる。生き残りが1つなら
`UNIQUE`、複数なら `AMBIGUOUS`（読みの集合と `common` を返して棄権）、0なら
`NO_READING`。S3 が加えるのは読みの列挙と文法の検査で、本契約の欄と判定は変えない。
