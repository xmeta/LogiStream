# Selector 3-arm物理結果の独立静的再検証（2026-12-27 JST）
**判定 NO_GO_HOLD。** 初回実測の第三者静的再集計を完了、再実測なし。この担当は3armの測定・plan/worker/parent/analysis・selector設計実装に非関与。前の2arm物理独立再実測とselector独立機能検証の担当であり、今回の固定結果・事前gateを知っている。今回の結論は3arm実験1回＋独立raw再集計であり、独立した3arm物理測定が2回実施されたことを意味しない。gate未達後の有利な試行選択を防ぐため、3arm再実測を行わない指示を厳守。先行2armの再測定は別である。

## 固定原本・scope
元の計画・worker・parent・analysis・selector・raw part2個とsummary part4個、manifest/報告を取得した（公開版では [raw.json](raw.json) に2partをそのまま連結）。事前plan SHA-256 1678436a0f08fbd3010709b1e21391d658dd033753970eabd97ed2c47a272052、raw連結55,593 bytes 3b8710c0a14b6d4b7537d3e9965500c3f0ef632a9aeac44bb63c68bf759815f4、summary連結149,368 bytes 86fd39fd2eb29202ab77e9d1d69d215c1973c9182e00bd003a40c8d58a317dbe。全6 partの個別hashと連結hash、原worker/parent/analysis/selectorおよび6原source/r3計画/selector testの固定hash一致。純粋JS SHA-256をabc既知値で検算し、Python hashとrawを相互照合。過去独立機能検証の原6 source bytes/blob固定、r3公開計画、生selectorのbyteを照合。今回source実行はしない。初回plan共有日時と raw/summaryの更新日時は計画が先行していることを確認した。

## 分母・品質・計測契約
- 計画のLCG Fisher–Yatesと各cell12順を原始seedから独立再生成。9 cell×12=108 triplet、6順序各2、324 fresh子（コード上各arm subprocess.run）＋前照合1子、全完走・欠損/失敗0。原rawにはPIDログなし。計画の計時要求82,944（各arm 27,648、うち25,344 decided/2,304 UNKNOWN）、cold 2,592、warmup 20,736、no-op出力消費82,944。親全体32.435629873 s（120秒上限内）= 子親wall合計32.242738928 + 前照合親wall 0.166209754 + 残差0.026681191。全子の親wall20秒内、phaseの一部のsum以下になっていない。Linux6.18.64 x86_64、CPython3.12.16、wall/CPU広告分解能1ns（実際の精度の保証でない）、ru_maxrss units KiB。
- raw preflight worker報告72行×3、各66決定（54 ALLOW / 12 DENY）・6 UNKNOWN。行digestは先行2armの正本および当担当の先行selector独立72×3機能検証値と一致（2arm d19fd467f40c4b67751977f1d4daacd1a743d65adbfe63ffe766e93ad6469218、selector 30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930）。3arm workerコードを査読、手label独立fact/closure・原proof/cut・binding bytes完全比較・UNKNOWN理由/無証拠・各cap4096と残額合算・全dispatch検査あり。各セルの期待CRC/ticks/decidedと前独立72×3の論理結果一致。logical ticks22,371/15,806/15,806、recheck dispatch0/57/24、native evaluate72/48/48。Selectorのdispatch回避33は0logical tickの先行拒否回避であって追加logical tick向上0。
- 324計測子の raw tuples全て事前CRC/tick/decided一致、各workerがcold1、warmup8、timed32、noop32の同一8要求streamのtuple照合と各要求合算capをチェック。rawには代表tupleのみ保存。CRC32衝突や集約tick/coverage相殺不能とは言えず、82,944要求を個別に全証拠再採点したわけではない。今回の静的査読はworkerを再実行していない。先行独立機能検証では同じ固定source72×3の各証拠を独立採点済み。
- 各armは同じ固定6 source+selector読み込み、timed側はFieldInput・Cのselector構築/比較/step・native binding/solver/recheck/fallback・CRC・cap確認を含む。静的module/payload/spec prep、cold、warmup、warm、no-op、parent wallを分離。no-opはfrozen outputs再消費、solver/selector操作なし、差引なし。RSSはプロセス全体過去最大（初期source/harness含む）で増分メモリではない。広告分解能、子のCPUと親wall、cold/warmを混同しない。12block nearest-rank p95は最大であり個別応答p95でない。外部Cloud負荷やCPU周波数/キャッシュ未統制。実製品/他データに一般化しない。

## 独立集計
初回analysis.pyを実行せず、新規Pythonコードで 9×15 metric・3 arm原値記述・3比率・paired bootstrap (10000、Random(20261227+cell index)、各12同一triplet、線形分位点) を独立再計算し公開された摘要全5,670 numeric scalarが相対/絶対誤差1e-13以内で一致。以下は比率medianと95%記述区間、低いほど速い。RSSは全対の最大C/A（warm/final）。
| cell | warm wall C/A | warm CPU C/A | warm wall C/B | warm CPU C/B | 最大RSS比 | 個別gate |
|---|---|---|---|---|---|---|
| A_same_valid/whole | 0.477 [0.444,0.537] | 0.483 [0.444,0.538] | 0.995 [0.948,1.121] | 0.995 [0.948,1.121] | 1.00862/1.00862 | HOLD |
| A_same_valid/cone | 0.391 [0.351,0.417] | 0.391 [0.354,0.417] | 1.172 [0.913,1.284] | 1.172 [0.914,1.285] | 1.00000/1.00000 | PASS |
| A_same_valid/suspended | 0.548 [0.460,0.681] | 0.548 [0.458,0.681] | 1.116 [0.965,1.219] | 1.116 [0.965,1.217] | 1.00862/1.00862 | HOLD |
| B_version_context_alternation/whole | 1.018 [0.929,1.211] | 1.018 [0.936,1.210] | 0.873 [0.727,0.973] | 0.873 [0.727,0.973] | 1.00862/1.00862 | HOLD |
| B_version_context_alternation/cone | 1.101 [0.920,1.279] | 1.101 [0.920,1.280] | 0.896 [0.684,1.064] | 0.896 [0.683,1.066] | 1.00862/1.00862 | HOLD |
| B_version_context_alternation/suspended | 1.156 [0.967,1.256] | 1.156 [0.967,1.252] | 0.915 [0.834,0.963] | 0.915 [0.834,0.965] | 1.00862/1.00862 | HOLD |
| C_same_version_mixed/whole | 0.980 [0.883,1.124] | 0.979 [0.883,1.124] | 0.910 [0.721,0.978] | 0.910 [0.722,0.978] | 1.00000/1.00000 | HOLD |
| C_same_version_mixed/cone | 0.994 [0.905,1.191] | 0.994 [0.905,1.184] | 0.852 [0.781,1.145] | 0.852 [0.781,1.150] | 1.00000/1.00000 | HOLD |
| C_same_version_mixed/suspended | 1.040 [0.838,1.179] | 1.040 [0.851,1.179] | 0.860 [0.791,1.014] | 0.860 [0.791,1.014] | 1.00862/1.00862 | HOLD |

Awholeの事前anchor上限0.537470 < .95で達成。C/Aのwarm wall/CPU CI上限≤1は全A 3cell pass、交替B/混合C 6cell不成立（すべて区間1跨ぎ）。C/AのRSS CI上限≤1はB wholeの上限1.004310で未達、他8 cell成立。ただしRSS全対非増加条件はA whole/suspended、B whole/cone/suspended、C suspendedの6cell不成立（最大1.00862）、よって全個別gateが成立したのはA coneのみ。C/BではB whole/suspended、C wholeでwallとCPUの記述区間が1未満。B coneやCその他、A繰返し条件でC/Bの一様な改善は示されない。全cell gate不成立で **NO_GO_HOLD**。閾値緩和、分母除外、再測定による結果選択は行わない。次版・LSA-1昇格なし。

## 保存原本（公開追補注記）
[独立audit](physical-independent-audit.json) にhash/分母/LCG/指標判断、[独立集計コード](independent-recalculate-cell.py)、[再集計1](independent-summary-cells-1.json)・[2](independent-summary-cells-2.json)・[3](independent-summary-cells-3.json) に各3cellの全指標再集計を保持。原plan/raw/summaryは変更していない。今回の作業は専用read-only Cloudでの純粋な計算のみ、追加物理測定/計時worker/SQLite/PC/ファイル書込/ネット外部/依存追加/GitHub/CI変更はなし。結果を選び直さない。

元報告 SHA-256 `7f8536d21608f6bbff934f1d793d6237f3d64a44c482fa7a5c3aa1e8ecba3af8`。本公開派生は共有パスを公開相対リンクに置換したもので、観測・数値・判定は変更していない。
