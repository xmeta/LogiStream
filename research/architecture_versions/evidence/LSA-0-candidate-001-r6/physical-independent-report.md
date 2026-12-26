# 新版 early-exit selector 固定3armの独立静的再集計（2026-12-27 JST）

**NO_GO_HOLD、微小改良方向を打切り、既定 LSA-0維持。** 今回の固定3arm計測/worker/parent/analysis/plan作成には非関与。旧新selector独立機能査読と先行物理2arm再測定・先行3arm静的集計は別カード。今回は原結果を見たうえでの独立raw集計であり、物理実験の独立二回目ではない。事前計画・PM指示の通り、同じ条件の再測定は禁止、実際に実行していない。原記録不変更。

## 原本同定
初回固定prefix this evidence directory (physical artifacts) 。plan SHA4643c3a0fe140ed1aad0f2ccb6e8164bdef6e99b8778fe57ddb2fd9d5510719f、worker SHA38a5790d9ed71cb28f2e6eca7f40caf2f8a4985ce7ef272dc18e6f5131ff1f81、parent SHA3657ddb6f253f25f3ca11eef23110205d669ba2f8f9b6c74441771aa9343854d、analysis SHA9cc9ee21c6bff5106da479c6c76f174c89a4091a05044b6a93be5a0edd3e8a7c、raw-manifest SHA8663def3835fa60341496c6ea04bfb41dc1c92a85c2da8f97624a2fcd45a9ba6、raw 2parts 56,065 B SHA792304292c470abd2f74f3d369b19e518c4a7131dd4b24cf25d49a93007786c6、summary-manifest SHA5460c331bc6b761eb9235ebd4307b25eb406b2e2e46153634e659b470bdbbd1c、summary 4parts 151,118 B SHA15bf76b806689867faacd1a96ee27d30acb273f66026925adce539d84e35ec56、report SHAac3c93a59f56e009e69221de86f2d43fa0698a20bd33768e8b772ec4eb1359bb。各part/連結の全部のbyte countとSHA一致。JS SHA実装を既知abcとPython raw digestで相互照合し、151KBのsummary連結SHAも独立確認。
旧selector exact SHA963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165、新 exact SHA0dec9caeac0ad2c9339711d639934bf7a89c3465e79dc92bcaf117f0b056b6bc、6source payload SHA3e5ae8c26e6545af2ad42c55f708291cb52d69f738c633541ba2546be2199a06、r3 plan SHAea2451f9a929395e7f5b761d465f4eaa5dc10a88d8e0270c3a89a62a22e8a7e6、先行独立機能報告 SHA3070c7685c5b2949e3cd319697ba7105336fa6a47a5e276b97718bca2423497c、全部事前planと一致。6原本は先行独立機能査読でf06caa62/8b656356にbyte・blob一致確認済み。事前plan登録時刻2026-12-26 16:40:31.427 UTC、保存受理16:40:38、その後worker等を保存し原manifest launch16:41:22.863、raw-manifest16:42:22、summary-manifest16:43:20。今回の静的計算では原workerを実行しない。

## 品質・予算・分母
108triplet、各cell 12、6順序をLCG Fisher–Yates independent再生成、各2回、九cell round robin。先行r5の順序と同じで、rawにも完全に一致。A direct、B旧selector、C guarded early-exit新selector、旧無条件recheckではない。全3armを同じ隣接triplet内で新規child実測したコードで、昔の値を引き継いで比にしていない。324 benchmark child＋1 preflight child、欠損/失敗0、PID実記録はなく各launch subprocess.runからfresh childを確認。82,944 timed要求、各27,648（25,344 decided/2,304 UNKNOWN）、cold 2,592、warmup20,736、no-op消費82,944。全raw18数値の型/正値・各child20秒内・RSS monotone・期待CRC/ticks/decided一致。親全体33.869871913s（120秒以内）=各子親wall 33.714020373+前照合0.130983169+残差0.024868371。Linux6.18.64 x86_64/CPython3.12.16、perf_counter_ns実時間/process_time_ns CPU、広告分解能各1ns、Linux ru_maxrss KiB（プロセス全体過去最大）。前照合とmodule load/cold/warmup/warm/parent、no-op消費を区別。no-op差引なし、計時ブロックはinput構築・B/C selector構築/key/scope/native check/solver/fallback・CRC・cap確認・state更新、全arm同じ6原source+旧新両selectorをimport。coldはmodule 及びspec prep後でOS起動coldではない。peak RSSはpayload/両selector/harness/初期処理を含み増分メモリではない。12ブロック nearest rank p95は最大、個別要求p95ではない。

前照合workerコードは72×3の手fact/closure/positive原proof/negative完全cut、完全binding bytes、UNKNOWN理由・無証拠、actual native route/cap/mode/own prior receipt、残額、旧新Selection fields/状態同値を検査。raw preflight両selector row digest 30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930、各66 decided/6 UNKNOWN（先行独立機能実行と同じ54 ALLOW/12 DENY/6 UNKNOWN）。tick A22371/B15806/C15806、recheck A0/B24/C24、eval A72/B48/C48。今回のraw各cell期待CRC/tick/decidedは先行固定三armの対応した direct/旧selector/旧selectorと一致、route/cost/dispatchは当担当の先行独立 old/new機能実行と一致。現在の静的査読は前照合をもう一度実行していない。timed rawは代表tuple/childだけ、workerは各cold/warmup/timed/noop stream CRC/ticks/decidedと個別combined capをチェックするが、82,944要求を個別に全証拠独立採点していない。CRC32衝突や集計による相殺を排除しない。外部Cloud負荷・CPU周波数/キャッシュの未統制が残り、実製品や他データへの一般化なし。

## 独立統計
初回analysis.pyを実行せず、独立コードで9cell×15metric×3arm/3 ratio、全合計/median/min/max/p95-block、count、paired bootstrap (Random(20261227+cell index), 10000 resamples、各12 triplet、inclusive線形分位点) を別計算し、全5,670数値が相対/絶対誤差1e-13以内で一致。95%区間は小標本で記述的、厳密非劣性証明ではない。比は新C/直接A、新C/旧B。低いほど速い。全対最大RSS比はwarm/final。
| cell | wall C/A [CI] | wall C/B [CI] | CPU C/A [CI] | CPU C/B [CI] | max RSS C/A warm/final | max RSS C/B warm/final | gate C/A ・ C/B |
|---|---|---|---|---|---|---|---|
| A_same_valid/whole | 0.401 [0.356, 0.458] | 1.066 [0.988, 1.140] | 0.401 [0.356, 0.458] | 1.066 [0.988, 1.140] | 1.000265 / 1.000265 | 1.000265 / 1.000265 | HOLD / HOLD |
| A_same_valid/cone | 0.453 [0.389, 0.582] | 1.041 [0.954, 1.197] | 0.453 [0.389, 0.582] | 1.041 [0.954, 1.197] | 1.000265 / 1.000265 | 1.000265 / 1.000265 | HOLD / HOLD |
| A_same_valid/suspended | 0.563 [0.525, 0.609] | 0.986 [0.904, 1.100] | 0.563 [0.525, 0.609] | 0.986 [0.903, 1.101] | 1.000000 / 1.000000 | 1.000795 / 1.000795 | PASS / HOLD |
| B_version_context_alternation/whole | 1.074 [0.875, 1.172] | 0.966 [0.878, 1.090] | 1.074 [0.875, 1.172] | 0.966 [0.878, 1.090] | 1.008287 / 1.008287 | 1.000265 / 1.000265 | HOLD / HOLD |
| B_version_context_alternation/cone | 1.054 [0.959, 1.100] | 0.991 [0.859, 1.128] | 1.054 [0.959, 1.099] | 1.006 [0.859, 1.128] | 1.000265 / 1.000265 | 1.016986 / 1.016986 | HOLD / HOLD |
| B_version_context_alternation/suspended | 0.976 [0.914, 1.115] | 0.956 [0.919, 1.172] | 0.967 [0.919, 1.115] | 0.956 [0.920, 1.173] | 1.008481 / 1.008481 | 1.008481 / 1.008481 | HOLD / HOLD |
| C_same_version_mixed/whole | 0.944 [0.827, 1.352] | 1.010 [0.897, 1.266] | 0.944 [0.827, 1.332] | 1.010 [0.897, 1.254] | 1.000795 / 1.000795 | 1.001060 / 1.001060 | HOLD / HOLD |
| C_same_version_mixed/cone | 0.944 [0.824, 1.062] | 0.952 [0.886, 1.013] | 0.944 [0.824, 1.062] | 0.952 [0.886, 1.014] | 1.000000 / 1.000000 | 1.000265 / 1.000265 | HOLD / HOLD |
| C_same_version_mixed/suspended | 0.842 [0.741, 0.998] | 0.965 [0.857, 1.100] | 0.843 [0.741, 0.998] | 0.965 [0.857, 1.100] | 1.000265 / 1.000265 | 1.016433 / 1.016433 | HOLD / HOLD |

- 事前A whole anchor C/A upper0.457798 <0.95は達成。一方 C/A warm wall・CPU CI上限≤1はA系列3＋C suspendedだけ4/9。C/A RSS CI上限≤1は5/9、全対RSS非増加2/9（A suspended/C cone）、全gate1/9はA suspendedだけ。
- C/B warm wall・CPU区間は全9cellとも1を跨ぐため0/9、RSS CI上限≤1は6/9、RSS全対非増加0/9、全gate0/9。
- 事前B交替suspendedのincremental anchor C/B median 0.956354、区間[0.919477,1.172391]なのでupper<1.00不成立。旧selectorより優れることは確認できない。実行完了の品質合格を性能合格に置き換えない。全cell条件を要求した事前gate結果 **NO_GO_HOLD**。選択的再試行、閾値緩和、物理追加実験は禁止。微小改良方向打切り、既定 LSA-0 維持。sandbox/SQLite/製品実データ/外部認可/LSA-1は対象外。

## 証跡
Static reaggregation evidence: independent-audit.json, independent-recalculate-cell.py, independent-cell-1.json through independent-cell-9.json に全集計・入力/分母/判定。共有の原本を読み取り、専用read-only Cloudで純粋数値計算のみ実行。物理計時worker/再測定・SQLite・ファイル書込み・依存追加・外部ネット/PC/Work/Codex/CI/GitHub書込みなし、版昇格なし。
