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

## 追試の結果と設計判断

45bd5a8 で条件を固定し、4938455 で[追試の件別記録](../results/transfer-v2.json)を
取得した。初回とは問題と末尾の照合条件が異なるため、以下では追試内の
同じ 600 問、同じ照合条件で文法だけを比較した。開発・初回との
question と query の組の完全一致は 0 件。各行の分母は 100 件。

|パネル|初回文法で検査済み|拡張文法で検査済み|
|---|---:|---:|
|4hop_ProofsOnly|2|100|
|2hop_ProofsOnly_4shot_5testhops|0|100|
|1hop_OrElim_4proofwidth|0|100|
|1hop_OOD_OrElim_3proofwidth|0|100|
|2hop_OOD_Composed|17|25|
|4hop_OOD_Composed|13|42|
|計|32|497|

検査済みの割合は 5.33% から 82.83% に上昇した（+77.5 ポイント）。
初回文法で成功した問題の取りこぼしは 0 件。拡張文法の棄権は 103 件
（17.17%）。うち 94 件は未対応（選言結論 63、項 30、目標 1）で、
9 件は解析できたが全分岐での証明が揃わなかった。参照末尾を照合できない
69 件はすべて棄権に含まれる。未導出は偽を意味しない。

解析できた 506 件の 2,806 分岐中 2,797 分岐で証明を検査できた。
全探索と需要駆動で結果は一致し、検査済みの分岐の証明ノード数は
それぞれ 12,994 と 6,417。全観測を撤回した後の旧証明受理は 0 件。
1db6783 で分岐ごとの判定一致を実行時に検査し直し、初回・追試とも
計時を除く全行が保存記録と一致した。

全入力の変換時間の中央値は初回文法 44.1 µs、拡張文法 388.8 µs。
解析成功時の推論時間の中央値は全探索・需要駆動の順に初回文法
184.2・174.2 µs、拡張文法 324.3・260.8 µs だった。解析成功の集合が
異なるため、文法間の推論時間の差には問題構成の変化も含まれる。

この結果から、単一人物の単項命題を扱う実験用の入力変換で全分岐検査を
採用する。符号付きの性質を既存の二項関係の引数として閉じた実験内で
表現し、共通の証明検査器は変更しない。変換コストと複合問題の棄権が
大きく、一般入力への適用は保留する。外部問題は肯定証明の要求に偏り、
一般の偽陽性率は推定できない。一部の分岐だけの成立、否定の欠落、
撤回後の証明を拒む対照試験と区別する。最長 5 段の問題や一括撤回だけでは
長期の知識更新や個別の訂正への耐性も分からない。

## 再実行

固定版の generated_ood_data.zip を展開せず reproduced/prontoqa-0a6412b.zip
に置く。クリーンなリポジトリのルートから、未使用の出力名で実行する。
実行時にファイルサイズと SHA-256 を検査する。単体試験には Zip は不要。

```sh
python -m unittest tests.test_external_transfer
python -m reproduction.external_transfer reproduced/prontoqa-0a6412b.zip reproduced/new-initial.json
python -m reproduction.branch_transfer reproduced/prontoqa-0a6412b.zip reproduced/new-followup.json
```
