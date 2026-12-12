# LogiStream v0.1 — 論文・再現資料

本資料はLogiStreamの独立して読める研究提案プレプリントと、実行済み機構実験の再現パッケージです。学習済みLLMや本番システムではありません。

| ファイル | 内容 |
|---|---|
| `LogiStream_Paper_ja.md` | 日本語論文（英文要旨、数理分析、実験、限界、48文献） |
| `experiment.py`, `results.json` | 単一述語の連想記憶・役割バンク・非拡大性チェック |
| `structured_experiment.py`, `structured_results.json` | 複数因子キー、デルタ・4パス・最小二乗・RLS、GDN比較 |
| `reasoning_experiment.py`, `reasoning_results.json` | 反復読み出しと厳密な遷移検査・棄権・フォールバック |
| `compositional_experiment.py`, `compositional_results.json` | 未観測組合せ、構造特徴・ハッシュ・ゼロ/平均対照 |
| `block_experiment.py`, `block_results.json` | 相関キー・独立キーのブロック射影と比較 |
| `cpu_benchmark.py`, `cpu_benchmark_results.json` | CPU更新のみの探索的壁時計計測、非決定的なため一致照合対象外 |
| `demand_core.py`, `demand_experiment.py`, `demand_results.json` | 照会関連規則抽出・検査済み証明・計数比較 |
| `semantic_core.py`, `test_semantic_core.py`, `semantic_tests.txt` | LFフレーム限定の意味コンパイラ、基礎化Horn核、全数・負例試験 |
| `routing_experiment.py`, `routing_results.json` | 独立エピソードによる63方策の校正・経路比較・分布変化 |
| `budget_router.py`, `budget_experiment.py`, `budget_results.json` | 実際に不要な学習を省略する計上予算ルーターと独立試験 |
| `test_routing.py`, `all_tests.txt` | 二項上限、予算・照会ラベル分離、形式核とルーターのテスト |
| `evidence_experiment.py`, `evidence_results.json`, `test_evidence.py` | 観測群別校正、構成比変化、ラベル予算監査、独立テスト |
| `evidence_pilot.py`, `evidence_pilot_results.json` | 探索条件の実験記録（最終評価と校正標本を共有） |
| `hourglass_core.py`, `hourglass_experiment.py`, `hourglass_results.json`, `test_hourglass.py` | 因果的意味集約、固定容量最新値保持、独立障壁照合と回帰試験 |
| `transition_core.py`, `transition_experiment.py`, `transition_results.json`, `test_transition.py` | アフィン遷移木、共有部分空間、同基底チェックポイント、射影誤差上界木、局所編集と反例 |
| `transition_benchmark.py`, `transition_benchmark_results.json` | 5方式・900編集の探索的CPU壁時計計測（非決定的） |
| `subspace_core.py`, `subspace_experiment.py`, `subspace_results.json`, `test_subspace.py` | 異基底遷移木、局所SVD、状態依存欠損上界、ランク選択とフォールバック、数値ランク反例 |
| `subspace_benchmark.py`, `subspace_benchmark_results.json` | 基底推定・編集・上界評価を含む3,360編集と2,000ブロックの探索的CPU計測 |
| `verify_reproduction.py`, `reproduction_log.txt` | 数値照合スクリプト・再現実行ログ |
| `requirements.txt` | 実験時のNumPyバージョン |
| `SHA256SUMS` | 配布ファイルのSHA-256 |

## 再現手順

Python 3.13.5、NumPy 2.3.5、CPU、OPENBLAS_NUM_THREADS=1で数値実験を実行しました。既に依存関係がある環境ではネットワーク不要です。形式核は標準ライブラリのみを使用します。依存関係のインストールは利用者が許可した環境で行ってください。

```bash
sha256sum -c SHA256SUMS
OPENBLAS_NUM_THREADS=1 python experiment.py > reproduced.json
OPENBLAS_NUM_THREADS=1 python structured_experiment.py > structured_reproduced.json
OPENBLAS_NUM_THREADS=1 python reasoning_experiment.py > reasoning_reproduced.json
OPENBLAS_NUM_THREADS=1 python compositional_experiment.py > compositional_reproduced.json
OPENBLAS_NUM_THREADS=1 python block_experiment.py > block_reproduced.json
python demand_experiment.py > demand_reproduced.json
OPENBLAS_NUM_THREADS=1 python cpu_benchmark.py > cpu_benchmark_reproduced.json
OPENBLAS_NUM_THREADS=1 python routing_experiment.py > routing_reproduced.json
OPENBLAS_NUM_THREADS=1 python budget_experiment.py > budget_reproduced.json
OPENBLAS_NUM_THREADS=1 python evidence_experiment.py > evidence_reproduced.json
OPENBLAS_NUM_THREADS=1 python evidence_pilot.py > evidence_pilot_reproduced.json
python hourglass_experiment.py > hourglass_reproduced.json
OPENBLAS_NUM_THREADS=1 python transition_experiment.py > transition_reproduced.json
OPENBLAS_NUM_THREADS=1 python transition_benchmark.py > transition_benchmark_reproduced.json
OPENBLAS_NUM_THREADS=1 python subspace_experiment.py > subspace_reproduced.json
OPENBLAS_NUM_THREADS=1 python subspace_benchmark.py > subspace_benchmark_reproduced.json
OPENBLAS_NUM_THREADS=1 python -m unittest -v test_semantic_core test_routing test_evidence test_hourglass test_transition test_subspace
python verify_reproduction.py
```

浮動小数点比較の許容差は相対1e-9、絶対1e-10、整数・文字列は完全一致です。環境メタデータとCPU壁時計計測は一致照合対象外です。スクリプトは保存済み結果を上書きしません。実験は全て合成データで、GPUや学習済みモデルの性能、汎用ロジバン解析、システムのパレート優位性を示すものではありません。DeltaStream参照資料のPDFは収録していません。著者、ライセンス、投稿先は未確定です。

ルーターの費用は密行列演算の概算会計量であり、実時間・メモリのハード上限ではありません。校正保証は独立同分布のエピソードの母集団選択的誤り率に限り、分布変化や各意味群には保証を拡張しません。ルーターの実験は支持・検証ラベルが利用できる構造予測のみを対象とします。

群別保証は群条件付き分布の不変性を必要とする。監査ラベルは合成生成器由来であり、価格・遅延・欠測・誤ラベルは未検証。全トレースで読み出し費用を計上する。探索条件を調整した後、独立の監査・テスト用シード範囲を用いたが、事前登録は行っていない。

因果的意味集約の費用は例示的な会計量、固定保持の容量は符号化ペイロードのバイト数のみである。実ピークメモリ・壁時計・一般の非線形ニューラル状態の等価性は未測定。照会障壁内の件数・合計・最新値のみを厳密比較し、原文や過去の任意時点を保存しない。

共有部分空間遷移木は入力決定型アフィン更新の独立イベント置換と終端状態のみを対象とする。文脈化キーの無効化・自動切替・版トランザクション・有限精度保証は未実装。数値キャッシュ量は実メモリではなく、上界木の係数数は複製入力を含まない。CPU計測はPython/NumPy単一BLASスレッドで、上界評価・基底学習・入力生成・全再生による検証を含まない。

局所基底経路は観測済みブロック単位のSVDであり、トークン単位のオンラインPCAではない。ランク上限は全メモリ上限ではなく、数値ランク判定は実数上の完全一致の証明ではない。状態依存誤差上界経路は局所遷移木とは別実装で、近似状態からの厳密更新は既存誤差を消去しない。比較には低費用の葉キャッシュ・固定ランク・直接再生を含む。適応ランクは全条件で直接再生より遅い観測結果となった。
