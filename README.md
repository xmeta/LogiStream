# LogiStream — 研究論文・再現資料

本資料はLogiStreamの独立して読める研究提案プレプリントと、実行済み機構実験の再現パッケージです。学習済みLLMや本番システムではありません。
以下の実行例は固定された研究用の参照実験を確認するためのものであり、利用者の任意入力を処理する一般向けAI製品の利用手順ではありません。

[テーマ別の論文構成と証拠の範囲](docs/papers/README.md)から、[改訂時の検査費用に絞った短報草稿](docs/papers/revision-cost.md)を読めます。包括版と過去の研究記録は引き続き参照できます。

## 研究の現在地

[能力と研究成果](docs/research-map.md)に、できること・確かめた範囲・反例・未解決の課題をまとめています。個別の報告は[全文書の索引](docs/document-index.md)から探せます。どちらも[研究管理台帳](research/README.md)などから生成し、未採用の開発実験も含みます。

リポジトリ全体を評価するときは、[確認した範囲を記録する手順](docs/review-coverage.md)に沿って、未確認の成果を残したまま評点を付けないようにしてください。

## 研究開発を始める

[推論と記憶の改善7案](docs/reasoning-memory-proposals.md)では、各案の仕組み、具体例、実装状況、次の検証条件を説明します。[循環対応タブリングの処理例](docs/reasoning-memory-proposals.md#tabling)から試作コードと実験結果をたどれます。

[全体の段階判断案](docs/context-research-plan.md#review-20261214) · [改善7案の着手順](https://github.com/xmeta/LogiStream/issues/123) · [改善幅と測定条件（`a1169dc7` 時点）](docs/architecture-metrics.md)

リポジトリのルートで Python 3.13 と [requirements.txt](requirements.txt) の NumPy を使います。以下は PowerShell と Bash の両方で実行できます。

```sh
python -m reproduction.run --list
python -m unittest tests.test_routing -v
python -m reproduction.run routing budget --run-id trial-01
```

最後のコマンドはルーティング関連の2件だけを実行し、`reproduced/trial-01/` の出力を `results/` と照合します。差異があれば終了コードは非ゼロになり、調査用に出力が残ります。別の試行には新しい ID を使ってください。ID を省略すると従来どおり `reproduced/` 直下の対象ファイルを更新します。

明示したジョブを参照実験一覧の登録順（引数順ではない）で実行し、比較に失敗した時点で後続ジョブを起動しない場合は、上の例に `--fail-fast` を加えます。すでに生成した出力は残り、失敗時の終了コードは非ゼロです。`all` と `--list` には使えません。

| 作業 | 参照先 |
|---|---|
| 共通のアルゴリズムを変更する | [core](logistream/core/) と [単体テスト](tests/)。例として[特徴量と費用](logistream/core/routing_features.py)を[予算ルーター](logistream/core/budget_router.py)と[校正実験](logistream/experiments/routing_experiment.py)で共有しています。 |
| 新しい仮説を試す | [experiments](logistream/experiments/) に条件・乱数種・対照を置き、時間計測は [benchmarks](logistream/benchmarks/) に分けます。共通実装から実験モジュールへの依存は避けます。 |
| 再現対象を追加する | JSON を標準出力に書くモジュールを用意し、[参照実験一覧](reproduction/reference.py) に名前、モジュール、出力ファイル、照合先を1行追加します。壁時計計測だけ照合先を省略します。 |
| 個別の追試や論文の裏付けを調べる | [Phase 5](docs/phase5.md)、[Phase 6](docs/phase6-recurrent-research.md)、[研究管理台帳](research/README.md) を参照してください。外部入力や個別の評価手順を伴う追試は一括実行の対象外です。 |

## 研究管理と論文の同期（#104）

[Issue管理契約](docs/issue-management.md) と [管理関係の版付き記録](research/issue_relationships.json) は研究課題の命名・分類・親子・依存関係を整理する。研究台帳とは責務を分離し、オフライン検査は live GitHub 状態や研究の採否を保証しない。

[研究管理台帳](research/README.md) と [v0.2統合改訂草稿](docs/LogiStream_Paper_v02_ja.md) は現行の主要主張・証拠・採否を対応付ける。[研究状況追補](docs/LogiStream_Research_Status.md) は先行する履歴資料であり、現行の台帳対応先ではない。初版論文は歴史的記録として保持する。`python -m reproduction.verify_research_registry` でオフラインの構造整合性を検査する。`python -m reproduction.render_paper_tables` で選択10組の表と初版の継承部分を照合できる。全主張の網羅性・科学的妥当性・正式受入を保証するものではない。

[制御日本語の役割選択](docs/binding.md)では、文内位置で選ぶモデルが既知構文で全問正解し、未見の逆順受動では全問棄権した。語順の正規化で同じ問題は回復したが、規則だけの方が速かった。
この補正は別の分割・除外構文でも[事前登録どおり再現](docs/binding-replication.md)した（補正後の文は既知構文と一致するため、ほぼ構成から従う）。[研究ロードマップ](docs/context-research-plan.md)では形式的信頼基盤を先に固め、規則だけでは一意に読めない省略・照応・多義はその後の第3段階で扱う。

[検査用索引の差分更新](docs/versioned-rows.md)の軽量版は、ENVO・PATO の版差分を1件ずつ適用して毎回32問を照会すると、全再構築比で総時間が約8〜18%になった。全変更後の一括照会では約1.7〜2倍に増えたため、既定採用は見送る。

[到達性の短絡判定](docs/reachability-shortcuts-dev.md)では、終点に入る肯定記録がない場合と直接辺がある場合に始点別の探索を省いた。ENVO・PATO の開発比較では延べ236,544問のうち168,926問で適用できた。同一始点で間接経路だけを問う対照では約11%遅く、既定採用は保留している。

[検査済み行を優先する追試](docs/row-first-dev.md)では、同一始点の間接経路照会で、軽量差分方式に対する時間比が同時比較で1.171から0.893になった。原記録からの再検査費用も別に測定した。

[追記だけを再生する検査器](docs/incremental-audit-dev.md)を試作した。16版連続の検査では毎回全再生より短縮した。行の保持は固定始点に有効で、変動時には遅くなる場合があった。

[照会の再登場に応じた行保持](docs/adaptive-audit-dev.md)では、固定始点と4版ごとの切替で直前世代の利用が有効だった。始点が交互に現れる反例と、合計256行以内でもう一世代保持する対策も記録した。

[保持期間を自動選択する実験](docs/retention-control-dev.md)では、初回後の検査が行破棄より40列中33列で速く、常時3世代保持より速いのは9列だった。速度と保持した証拠の量を別々に記録した。

[証拠の保持バイト数を揃えた比較](docs/proof-budget-dev.md)では、各到達点の最後の辺だけを保存する方式が全経路の保存より48列中43列で速かった。長い経路を繰り返し復元する場合の退行と、必要な経路だけを展開する追試も記録した。

[異なる始点から合流する経路の検査共有](docs/shared-suffix-dev.md)は、出口が一つのとき、その先の検査済み行を共有する。公開版差分の48列中33列で始点別方式より短縮し、合流のない合成対照では退行した。

[二分岐と代替経路の検査](docs/branch-suffix-dev.md)では、短い証明の撤回時に別の証明へ切り替えた。分岐先の共有は合成条件で有効だったが、公開版差分では既定採用を保留した。

[複数前提の Horn 証明を再検査する比較](docs/horn-alternatives-dev.md)では、交替する根拠を二つ保存すると再探索が減った一方、低予算では非導出の判定が保留になった。
[Horn の索引と参照履歴の比較](docs/horn-reserve-dev.md)では、索引の保持だけで撤回時の保留32問を回復し、履歴の記録費を含めると判定数が減る条件を確認した。

[事実更新と Horn の証拠の再利用](docs/horn-delta-dev.md)では、追加時に肯定証明を、撤回時に非導出の根拠を保持すると、12条件で索引のみの判定をすべて維持できた。

[更新後も共有できる到達性の要約](docs/reachability-masks-dev.md)では、公開版の一括更新後に行構築を約96%削減した。旧版で到達できた組を中心に照会すると、行を多く保持する方式が速かった。

[同じ容量での要約と経路の配分](docs/folding-masks-dev.md)では、最後の辺の候補を数える約8 KiBの表で行構築が減る条件と、旧版で到達できた組が多いと増える条件を確認した。

[照会が集中する終点の逆向き探索](docs/target-cuts-dev.md)では、終点を4個に絞った列で行構築が減った一方、照会が分散した列で計数の負担が残った。

[終点別の観測を休止・再開する比較](docs/target-sleep-dev.md)では、空振りした終点を一つ覚えると固定休止より72区間中56区間で早く探索を省けた。

[逆辺表の保持と出典の入れ替え](docs/packed-reverse-dev.md)では、終点への集中を含む列で逆辺表の全走査を243回から24回に減らした一方、始点別の行構築が増えた。

[証明検査・保持方式の単独効果と統合効果](docs/unified-audit-protocol.md)は、上の到達性の各方式を同じ入力と保持上限で比べる事前登録である。測定は未実行。

[始点別の検査共有](docs/checked-rows.md)では、PATO の肯定回答から経路を取り除いた19,794件を全て拒否した。全件照会で総時間は短縮したが半減基準に届かず、短い照会では負担が増えた。既定採用は見送る。

[異種記憶の提案と計画](docs/hme.md)には #107–110、#56、#57 の仮説・反例・対照と、出典監査の状況を記録した。型・版・権限による経路選択の参照コードは単体試験用であり、学習済み機構の評価は未実施。

## Phase 2–5 の追試

[4 形式の意味変換](docs/input-equivalence.md)では、制御ロジバン・制御英語・JSON・Datalog を同じ候補に変換し、登録の承認と分離している。
[外部推論試験](docs/external-transfer.md)では、明示的な否定と選言の全分岐を扱う入力変換を検証した。
[真偽問題の外部負例](docs/external-truth.md)では、検査済みの証明による解答に誤答がなく（事前固定した G4 の追試は 2,400/2,400 正答）、変換できない入力は棄権になった。
[異種環境での再実行](docs/platform-replay.md)には、集計が一致しても経路表のバイト列が異なる例を記録した。外部の方による追試は[手引き](docs/external-replication.md)に従って報告できる。

その後の[状態圧縮と最短証明の比較](docs/compact-study.md)では、固定モデルの記憶量削減、規則の再利用、祖先照会に特化した検査付き探索を評価した。
[同容量での役割比較](docs/role-controls.md)と[証明を再利用する場合の総費用](docs/system-frontier.md)には、採用を見送った方式と再試験結果も記載している。

[受入範囲・再現手順・証拠一覧](docs/phase5.md)に、Rust の逐次入力、CPU 学習、撤回と検査付き推論、独立再実行をまとめた。初版実験は下記のまま保持している。追加実験は小規模な研究用で、学習済み重みを配布しない。

## Phase 6 の研究提案と部分実験（未受入）

[継続更新と探索木の保持](docs/revision-forest.md)では、改訂後に現役の出典を取り直す方式を評価した。固定始点では短縮し、始点が一様で更新ごとに1問だけの場合は遅くなった。既定の台帳は変更していない。

[4,096頂点の点対点探索](docs/point-reachability.md)では、全域から始点を一様に選ぶ合成条件で双方向探索が最速対照の半分以下の総時間を達成した。2領域に分けた条件での悪化と、連結成分を使った追試も記録した。

[領域間の橋を撤回・復活する試験](docs/reusable-cuts.md)では、探索で見つけた境界を使い、到達不能の判定と必ず通る辺での経路分割を試した。分割の速度基準は2領域で満たし、8領域では満たさなかった。

[ENVO の公開4版を使った再照会](docs/envo-revisions.md)では、一意辺による分割は発生しなかった。出典索引は時間を短縮したが半減には届かなかった。識別子の先頭ゼロを失うと各版で499〜512対を誤導出する反例も確認した。

[反復思考・対照推論・記憶の改良仕様](docs/phase6-recurrent-research.md) に #55–#60 の数式、信頼境界、比較実験、判定規則の既定値を整理した（実験前に固定するマニフェストで確定する）。Phase 5 の受入済み範囲と既定経路を維持し、中心仮説は引き続き UNRESOLVED とする。記載された改良は採用済み機能や性能実績ではない。

[Stage A の固定マニフェスト](docs/phase6-stage-a.md)では、#55 の前提となる反復参照モデルの課題生成器・独立オラクル・予算付き探索・非学習の順序基準を実装し、学習前に条件と判定規則を固定した。この課題群では厳密な直接推論が最も安価であり、Stage A は学習可能性の確認であって採用判断ではない。
学習した共有重みの反復モデル（17,057 パラメータ、5 シード）は sealed test の 6 セルすべてで乱択・単純ヒューリスティックを上回り、探索的ゲートは PASS した（差 +0.247、95% 区間 [0.232, 0.262]）。ただし精度は厳密な後方スライス順やオラクルラベル順とほぼ同じ（各セル 500 課題中 2 課題以内）で、保存済みのどの経路と比べても改善の余地は最大 1.12 ポイントしかなく、しかも直接推論より遅い。#55 の確証実験には、モデルが上限から十分離れる別の課題群が必要である。

[Stage B の固定マニフェスト](docs/phase6-stage-b.md)では、Stage A と同じモデルと学習を 20 シードで使い、より深い証明（学習時より長い依存）で #55 の対照デコードを w=0 と比較する手順・選定順序・判定規則を、データ生成前に固定した。
実行の結果、対照デコードの上乗せは +0.97 ポイント（95% 区間 [+0.04, +1.89]）で、事前に定めた +3 ポイントに届かず、#55 の仮説はこの範囲で REFUTED とした。

[Stage C の固定マニフェスト](docs/phase6-stage-c.md)では、#56 の適応深度（状態変化と順位分布の変化による校正付き停止）を、同じ 20 シードのモデルを全深度で動かした場合と比べる。総論理コスト比の上限が 0.90 未満で、精度低下が 1 ポイント以内なら採用候補とする判定規則を、データ生成前に固定した。結果は UNRESOLVED だった。論理コスト比は 0.808（95% 区間 [0.771, 0.843]）で、目標の 0.90 未満を満たした。一方、精度差は -0.31 ポイント（95% 区間 [-1.09, +0.54]）で、下限が -1 ポイントにわずかに届かなかった。副次結果として、証明が見つかるまで深さを段階的に増やす方式（iterative deepening）は、3セルすべてで固定深度・適応深度より精度が高く、論理コストもセルG・Iでは両者より低かった（セルHでは固定深度より低いが適応深度より高い）。ただしこの方式は各段階で予算を使い直すため、同じ予算での比較ではない。別途、事前登録して検証する候補とする。

[Stage D の固定マニフェスト](docs/phase6-stage-d.md)では、この反復深化を固定深度と同じ総予算で比べた（段ごとに探索を再開する DR と、1回の探索を続けたまま順位付けだけを深い層に切り替える DC、各26スケジュール）。結果は事前に定めた dev 段階の基準で REFUTED (dev only) となり、test は生成していない。同じ予算では DC の最良スケジュールでも固定深度より 0.64 ポイント低く、DR はどれも 28 ポイント以上低かった。予算を 5 倍にそろえると、固定深度のほうが反復深化より正解率が高かった（セル G/H/I で 14.5/45.4/2.9 ポイント）。dev の結果は、Stage C で見えた反復深化の優位が予算の差によるものだったことと整合する（早期停止と順位付けの寄与は分離していない）。

## ディレクトリ構成

```
docs/            論文・テーマ別の実験計画と報告
research/        主張・実験・証拠・論文の対応を記録する台帳
rust/semantic-kernel/  Rust 版の意味処理核と評価手順
logistream/
  core/          再利用される中核実装・共有する特徴量と費用の定義
  experiments/   決定的な数値実験（*_experiment.py, evidence_pilot.py）
  benchmarks/    非決定的なCPU壁時計計測（*_benchmark.py）
tests/           単体テスト（test_*.py）
results/         保存済み結果JSON（*_results.json, results.json）
reproduction/    参照実験一覧・実行・照合、個別の追試と監査、過去のログ
reproduced/      再実行の出力先（git管理外）
```

初版論文中のファイル名は旧フラット構成のままです。以下の表では `core/`、`experiments/`、`benchmarks/` の先頭の `logistream/` を省略しています。

| ファイル | 内容 |
|---|---|
| `docs/LogiStream_Paper_ja.md` | 日本語論文（英文要旨、数理分析、実験、限界、48文献） |
| `experiments/experiment.py` → `results/results.json` | 単一述語の連想記憶・役割バンク・非拡大性チェック |
| `experiments/structured_experiment.py` | 複数因子キー、デルタ・4パス・最小二乗・RLS、GDN比較 |
| `experiments/reasoning_experiment.py` | 反復読み出しと厳密な遷移検査・棄権・フォールバック |
| `experiments/compositional_experiment.py` | 未観測組合せ、構造特徴・ハッシュ・ゼロ/平均対照 |
| `experiments/block_experiment.py` | 相関キー・独立キーのブロック射影と比較 |
| `benchmarks/cpu_benchmark.py` | CPU更新のみの探索的壁時計計測、非決定的なため一致照合対象外 |
| `core/demand_core.py`, `experiments/demand_experiment.py` | 照会関連規則抽出・検査済み証明・計数比較 |
| `core/semantic_core.py`, `tests/test_semantic_core.py`, `reproduction/semantic_tests.txt` | LFフレーム限定の意味コンパイラ、基礎化Horn核、全数・負例試験 |
| `experiments/routing_experiment.py` | 独立エピソードによる63方策の校正・経路比較・分布変化 |
| `core/budget_router.py`, `experiments/budget_experiment.py` | 実際に不要な学習を省略する計上予算ルーターと独立試験 |
| `tests/test_routing.py`, `reproduction/all_tests.txt` | 二項上限、予算・照会ラベル分離、形式核とルーターのテスト |
| `experiments/evidence_experiment.py`, `tests/test_evidence.py` | 観測群別校正、構成比変化、ラベル予算監査、独立テスト |
| `experiments/evidence_pilot.py` | 探索条件の実験記録（最終評価と校正標本を共有） |
| `core/hourglass_core.py`, `experiments/hourglass_experiment.py`, `tests/test_hourglass.py` | 因果的意味集約、固定容量最新値保持、独立障壁照合と回帰試験 |
| `core/transition_core.py`, `experiments/transition_experiment.py`, `tests/test_transition.py` | アフィン遷移木、共有部分空間、同基底チェックポイント、射影誤差上界木、局所編集と反例 |
| `benchmarks/transition_benchmark.py` | 5方式・900編集の探索的CPU壁時計計測（非決定的） |
| `core/subspace_core.py`, `experiments/subspace_experiment.py`, `tests/test_subspace.py` | 異基底遷移木、局所SVD、状態依存欠損上界、ランク選択とフォールバック、数値ランク反例 |
| `benchmarks/subspace_benchmark.py` | 基底推定・編集・上界評価を含む3,360編集と2,000ブロックの探索的CPU計測 |
| `reproduction/verify_reproduction.py`, `reproduction/run_all.sh`, `reproduction/reproduction_log.txt` | 数値照合スクリプト・一括再実行・再現実行ログ |
| `requirements.txt` | 実験時のNumPyバージョン |

上表のスクリプトは `logistream/` 配下、`*_results.json` は `results/` 配下にあります。

## 再現手順

Python 3.13.5、NumPy 2.3.5、CPU、OPENBLAS_NUM_THREADS=1で数値実験を実行しました。既に依存関係がある環境ではネットワーク不要です。形式核は標準ライブラリのみを使用します。依存関係のインストールは利用者が許可した環境で行ってください。

```bash
python -m reproduction.run all --skip-timing  # 参照実験15件、単体テスト、保存結果との照合
python -m reproduction.run all                # CPU時間計測3件も含める
bash reproduction/run_all.sh                  # 上の all と同じ。従来の Bash 用入口
```

Rust 形式核のベンチマーク（`reproduction.rust_kernel_benchmark`、`reproduction.rust_revision_benchmark`）は Linux の GNU time（`/usr/bin/time`）と Rust 1.85.1 を使います。GNU time が無い場合や、`--version` が GNU 版を示さない場合は、ビルド前に停止します（`-f`・`-o` の対応までは確かめません）。

リポジトリのルートで実行してください。個別実行例（`reproduced/` は先に `mkdir reproduced` で作成）: `OPENBLAS_NUM_THREADS=1 python -m logistream.experiments.experiment > reproduced/reproduced.json`。テストのみ: `python -m unittest discover -s tests -t .`（件数は実行結果を参照。Phase 0回帰テストを追加）。`reproduction/*.txt` と `reproduction_log.txt` は初版時点のログで、テスト件数は44件です（`test_subspace.py` に1件追加）。

**環境依存の修正履歴:** 初版の `subspace_results.json` は、`rank_change` 条件の `frozen8` と `lagged8`（計240行）の値が実行環境に依存していました。最初のブロックの実効ランクは4で、5番目以降の特異値は約1e-16の丸め誤差であるにもかかわらず、SVDの上位8方向を基底に使っていたため、丸め誤差由来の4方向の向きがBLAS/LAPACKのビルドやCPUごとに変わっていました（Windows、WSL Ubuntu、初版の生成環境で3通りの値）。

現在は `logistream/core/subspace_core.py` の `top_basis` が、有意な特異値の方向だけをSVDから取り、残りは標準軸からのグラム・シュミット法で決定的に補完します。`subspace_results.json` はこの実装で再生成し、WindowsとWSLで全5,600行が一致することを確認しました。変更されたのは上記240行のみで、ゲート付き方式（`fixed_safe` 等）の受理件数、論文中の表、他の結果ファイルは変わりません。初版の値はどの環境でも再現できなくなっています。

浮動小数点比較の許容差は相対1e-9、絶対1e-10、整数・文字列は完全一致です。環境メタデータとCPU壁時計計測は一致照合対象外です。スクリプトは保存済み結果を上書きしません。実験は全て合成データで、GPUや学習済みモデルの性能、汎用ロジバン解析、システムのパレート優位性を示すものではありません。DeltaStream参照資料のPDFは収録していません。著者・所属・投稿先は未確定です。独自成果物は所有者 xmeta の権利留保方針に従います（`LICENSE`）。

ルーターの費用は密行列演算の概算会計量であり、実時間・メモリのハード上限ではありません。校正保証は独立同分布のエピソードの母集団選択的誤り率に限り、分布変化や各意味群には保証を拡張しません。ルーターの実験は支持・検証ラベルが利用できる構造予測のみを対象とします。

群別保証は群条件付き分布の不変性を必要とする。監査ラベルは合成生成器由来であり、価格・遅延・欠測・誤ラベルは未検証。全トレースで読み出し費用を計上する。探索条件を調整した後、独立の監査・テスト用シード範囲を用いたが、事前登録は行っていない。

因果的意味集約の費用は例示的な会計量、固定保持の容量は符号化ペイロードのバイト数のみである。実ピークメモリ・壁時計・一般の非線形ニューラル状態の等価性は未測定。照会障壁内の件数・合計・最新値のみを厳密比較し、原文や過去の任意時点を保存しない。

共有部分空間遷移木は入力決定型アフィン更新の独立イベント置換と終端状態のみを対象とする。文脈化キーの無効化・自動切替・版トランザクション・有限精度保証は未実装。数値キャッシュ量は実メモリではなく、上界木の係数数は複製入力を含まない。CPU計測はPython/NumPy単一BLASスレッドで、上界評価・基底学習・入力生成・全再生による検証を含まない。

局所基底経路は観測済みブロック単位のSVDであり、トークン単位のオンラインPCAではない。ランク上限は全メモリ上限ではなく、数値ランク判定は実数上の完全一致の証明ではない。状態依存誤差上界経路は局所遷移木とは別実装で、近似状態からの厳密更新は既存誤差を消去しない。比較には低費用の葉キャッシュ・固定ランク・直接再生を含む。適応ランクは全条件で直接再生より遅い観測結果となった。

## Phase 0 検証契約

入力形状・有限値・予算を明示検証し、不正編集は証明キャッシュを変更しない。基底補完は要求ランクを検査する。実数演算の誤差上界は有限精度の証明ではなく、現実装は丸め誤差を認証しない。保存済み実験結果は変更しない。CI用の決定的再現のみを実行するには `LOGISTREAM_SKIP_TIMING=1 bash reproduction/run_all.sh`。壁時計計測はこの場合省略される。著者・所属は別途確定する。権利方針は `LICENSE` を参照する。

ルーターの `accept=+inf` は有限スコアに対する明示的な無閾値対照である。NaN/Inf の演算結果は閾値にかかわらず棄権する。CIは固定Python版の対応バイナリがある Ubuntu 24.04 を使用する。

## 権利・利用条件

Copyright (c) 2026 xmeta. All rights reserved.

独自コード・論文・独自実験データその他の独自成果物について、所有者は xmeta に権利を帰属させる方針を採用する。本リポジトリはオープンソースライセンスを付与しない。外部利用・公開・再配布等には権利者の別途許諾が必要（適用法・既存の契約上の権利を除く）。第三者のソフトウェア（NumPy等）、引用資料、既存プロジェクトの権利はそれぞれの条件に従う。権利表示だけで第三者の権利を移転するものではない。詳細は `LICENSE` を参照。

数値入力契約：参照実装は有限実数のfloat64入力へ正規化し、形状不整合・複素数・安全な整数変換範囲外を拒否する。誤差上界を返す経路では、単位ノルム近傍の許容差だけでなく `beta * ||k||^2 <= 2 * alpha`（射影側も同様）を確認する。直交基底・ノルムのチェックは数値的であり、丸め誤差の区間保証ではない。ルーターの分子・分母を個別に検査し、非有限値は棄権する。オフライン証拠収集では異常なスコアを拒否する。

公開数値APIでは全イベント配列を分割・射影する前に形状・長さを検査する。ブロックサイズは正整数（NumPy整数も可）、スカラー閾値は実数のrank-0値に限り、bool・複素数・非スカラーを拒否する。`accept=+inf` のみ明示的な例外である。Pythonのlist/tupleは型推論の前に要素を検査する。既に型変換済みのndarrayに対しては元の値を復元できない。LocalTreeは空イベント列を拒否する既存契約を維持する。

編集位置はPython/NumPyの整数に限定し、bool・配列・スライス等の高度な索引を拒否する。範囲外の整数はIndexError。縮約チェックポイントは射影・累積減衰・最終状態が有限の場合に限りキャッシュを確定し、失敗した編集は旧状態を保持する。合成アフィン要約の有限性も構築・更新の双方で検査する。一般のアフィン遷移は非収縮ゲートを許すが、表現不能な中間値を持つキャッシュ経路では明示的に失敗する。
