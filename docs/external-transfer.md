# 外部生成器への転移試験（#46）

## 資料と利用範囲

Saparov and He (2023), [Language Models Are Greedy Reasoners](https://openreview.net/forum?id=qFVVBzXxR2V)
および Saparov et al. (2023), [Testing the General Deductive Reasoning Capacity
of Large Language Models Using OOD Examples](https://arxiv.org/abs/2305.15269)。
[著者リポジトリの固定版](https://github.com/asaparov/prontoqa/tree/0a6412b6fddf46324a1cb96e066dd7b3d89b87d6)
の generated_ood_data.zip（Git blob 85a69f5077d006a9263a82c1766568c7da58867d、
SHA-256 0becba04e1e1eb80593709c6a3db2a46badd5587a29587ffaeb68ed5068c9de9）。
同梱の [Apache-2.0](https://github.com/asaparov/prontoqa/blob/0a6412b6fddf46324a1cb96e066dd7b3d89b87d6/LICENSE)
を確認し、委任された研究範囲でのローカル評価に限定。外部コードは実行しない。
原文、Zip、提供された証明、外部重みはコミットしない。公表は自作コードと
件別の数値・状態に限る。自作部分の権利方針を維持する。
[ProofWriter](https://aclanthology.org/2021.findings-acl.317/) は候補だが、
元データの適用条件を確定できず使用しない。否定・仮説補完もこの核の対象外。

## 実行前の固定条件

開発には 1hop_AndElim、2hop_AndElim、2hop_AndIntro の各
_random_noadj.json の一部だけを参照した。評価は以下のファイルの全
test_example。ファイル名だけで選定し、実行まで中身を見ない。

- 3hop_AndElim_random_noadj.json
- 3hop_AndIntro_random_noadj.json
- 2hop_AndIntro_4shot_5testhops_random_noadj.json
- 1hop_ProofsOnly_5testhops_random_noadj.json
- 3hop_Composed_random_noadj.json
- 1hop_OrElim_3proofwidth_random_noadj.json

独立した外部生成器による合成データであり、自然文全般の実証ではない。
正の単項関係、連言、単一人物の基礎化だけを対象にする。各セルの入力は
question と query のみ。例示・正解・提供証明を除外する。Prove 形式の
肯定問題で、証明列末尾と要求命題が一致したときのみ正解照合に使える。
不一致・未対応は UNKNOWN、正解に含めない。全入力正答率、誤受理、
棄権、肯定証明検査率、規則数、費用を報告。肯定のみのため無根拠な肯定の
検出力は限定的。支持入力で全観測を撤回して再計算し、旧証明の拒否と
非導出を確認する。これは追加対照であり元データの負例ではない。

同じ候補 IR で既存の全探索 derive + verify と Index の demand + verify を比較。
同一判定、検査を通らない肯定 0、撤回後の誤受理 0 が必要条件。
基礎化後に両方式とも検査済み肯定の場合に、需要駆動で証明ノード数が
総計 20% 以上減るかを判定する。速度は記述的に報告する。事前に未対応と
わかる構文も除外しない。再調整したら別試験とする。
CPU 1 プロセス、全体 5 分を目安に、各入力 UTF-8 8,192 バイト、
64 文、連言幅 8、128 規則、64 事実、192 証明ノードを上限とする。

## 初回と次の検証条件

dee5c62 で計画固定、8109d5d で実行。[初回](../results/transfer-v1.json) は
600 件中 315 件で両方式の肯定証明を検査した。285 件は棄権。内訳は
構文外 152 件、末尾照合もできなかった構文外 133 件。全探索 4,763 ノード、
需要駆動 1,184 ノード。内訳は AndElim 100/100、AndIntro 100/100、
5 段 AndIntro 100/100、5 段 ProofsOnly 3/100、Composed 12/100、
OrElim 0/100。否定・選言の制約に加え、最終行に理由を含む証明を
単純な完全一致で扱えなかった。

次は以下の未使用ファイル（各 _random_noadj.json）の全 test_example で
初回文法と拡張文法を比較する。再び入力・教師の経路は分離する。

- 4hop_ProofsOnly
- 2hop_ProofsOnly_4shot_5testhops
- 1hop_OrElim_4proofwidth
- 1hop_OOD_OrElim_3proofwidth
- 2hop_OOD_Composed
- 4hop_OOD_Composed

初回を含む開発・評価の 9 ファイルと同じ question/query は別に計数し、
重複があっても分母から除外しない。末尾の一致に加え両方式で同じく
「Since …, 要求命題.」の厳密な終端を照合対象とする。参照不明は棄権。
明示された否定は符号付きの別記号にし、欠如からの否定や対偶を許さない。
観測事実の選言は分岐し全場合の証明が必要。規則の選言前件は別規則に展開。
選言結論、複数人物、混合接続、仮定からの背理法は未対応とする。
組合せ上限は最大 16 分岐、各分岐に初回と同じ上限。撤回は全観測と
分岐仮定を除去。全探索と需要駆動が一致し、旧証明の誤受理 0、
初回文法の検査済み例を失わず全入力の検査済み率が 10 ポイント以上改善し、
対照に作る一部の枝のみ成立する負例・否定欠落の負例も通れば、
この限定実験での選択肢とする。入力解釈の妥当性は別途監査する。
