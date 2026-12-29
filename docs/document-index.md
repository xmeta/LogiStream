# 全文書の索引

<!-- 自動生成。手で編集せず、research/documents.json・research/findings.json・research/registry.json・research/development_evidence.json を直してから python -m reproduction.render_research_map --write を実行する。 -->

`docs/` の 213 文書を領域ごとに並べる。まず[能力と研究成果](research-map.md)を読むと、全体の中での位置が分かる。

「成果の記録」は、構造化した記録の有無だけを示す。「未登録」の 128 件は本文を読む必要があり、実験が未実施・不成功という意味ではない。索引への掲載は査読や採用を意味しない。

このうち開発記録は 121 件ある。次の順に内容を確かめて[開発成果](research-map.md)へ登録する。登録した成果を台帳へ進めるときは、下の一覧にある昇格の手順に従う。

|順|未登録の開発記録|残り|
|---|---|---|
|1|能力マップか既存の成果から参照されている|4件|
|2|保存結果へのリンクがある|28件|
|3|それ以外|89件|

## 全体の方針と論文（9件）

|文書|種別|成果の記録|
|---|---|---|
|[LogiStream 論文 初版（履歴として保存）](LogiStream_Paper_ja.md)|論文|—|
|[LogiStream 論文 v0.2 統合改訂草稿](LogiStream_Paper_v02_ja.md)|論文|—|
|[LogiStream v0.2 — 研究状況追補（改訂草稿）（後継あり）](LogiStream_Research_Status.md)|案内・管理|2026-12-13 時点の履歴。後継: 「LogiStream 論文 v0.2 統合改訂草稿」、「LogiStream の能力と研究成果」|
|[アーキテクチャ改善の比較結果（後継あり）](architecture-metrics.md)|案内・管理|main a1169dc7 時点の比較。後継: 「LogiStream の能力と研究成果」|
|[研究ロードマップと文脈依存理解の計画（2026-12-13）](context-research-plan.md)|計画・事前登録|—|
|[LogiStream の論文構成](papers/README.md)|案内・管理|—|
|[改訂ごとの照会と一括照会で検査用索引の費用はどう変わるか](papers/revision-cost.md)|論文|—|
|[推論と記憶の改善7案：接続図と比較条件](reasoning-memory-evaluation-guide.md)|案内・管理|—|
|[推論と記憶の改善7案](reasoning-memory-proposals.md)|計画・事前登録|—|

## 研究管理と監査（10件）

|文書|種別|成果の記録|
|---|---|---|
|[Check registered claim sections (v0.2)](claim-section-check.md)|案内・管理|—|
|[Issue 管理契約](issue-management.md)|案内・管理|—|
|[main のマージゲート（#79）](main-gate.md)|案内・管理|—|
|[Fixed v0.2 residual trace](paper-residual-trace.md)|案内・管理|—|
|[開発成果を限定成果へ昇格させる手順（#504）](promotion.md)|案内・管理|—|
|[AUD-10 diagnostics for registered claims (#104)](registry-claim-audit.md)|案内・管理|—|
|[査読で確認した範囲を記録する手順（#503）](review-coverage.md)|案内・管理|—|
|[v0.2 §10.16–17 archived-value audit](sections-1016-1017-audit.md)|監査・注記|—|
|[受理を条件付けたときの全変動上界](selection-risk-tv-annex-dev.md)|監査・注記|—|
|[Finite domains and units in the v0.2 resource formulas](v02-resource-scope-dev.md)|監査・注記|—|

## 統合評価と再現（10件）

|文書|種別|成果の記録|
|---|---|---|
|[Fixed-model recall and checked reachability study](compact-study.md)|結果報告|未登録|
|[External replication guide / 外部追試の手引き（#47）](external-replication.md)|案内・管理|—|
|[Bounded integration study](integration.md)|結果報告|未登録|
|[LogiStream の研究受入記録（2026年12月13日）](phase5.md)|結果報告|台帳 E-PHASE5|
|[Local finite evaluation plan v1](pilot-v1.md)|計画・事前登録|—|
|[役割実験の環境差検証（#47）](platform-replay.md)|結果報告|未登録|
|[自分の研究記録から成果を探せるか（#507、事前登録）](self-retrieval-protocol.md)|計画・事前登録|—|
|[自分の研究記録から成果を探せるか：結果（#507）](self-retrieval.md)|結果報告|未登録|
|[到達性と証明の負荷で、統合構成を通常の記号方式と比べる（#588、事前登録）](symbolic-frontier-protocol.md)|計画・事前登録|—|
|[履歴ごとの証明再利用と総費用の比較（#44）](system-frontier.md)|結果報告|台帳 E-FRONTIER|

## 改訂と到達性の再検査（29件）

|文書|種別|成果の記録|
|---|---|---|
|[検査済みの行をいつ捨てるか](adaptive-audit-dev.md)|開発記録|[開発成果 F-ADAPTIVE-ROWS](research-map.md#f-adaptive-rows)|
|[再検査の状態を保存して途中から再開する（#520・#358 開発対照）](audit-checkpoint-dev.md)|開発記録|未登録|
|[二つの分岐を共有し、撤回後に別の経路を選べるか](branch-suffix-dev.md)|開発記録|[開発成果 F-BRANCH-SUFFIX](research-map.md#f-branch-suffix)|
|[始点別に検査した経路と未導出の共有（#74、#76）](checked-rows.md)|結果報告|台帳 E-ROWS|
|[ENVO の公開版をまたぐ再照会（#46、#74、#76）](envo-revisions.md)|結果報告|台帳 E-ENVO|
|[証拠の改訂に従う三方式の総費用（#74 段階3b、事前登録）](evidence-cost-protocol.md)|計画・事前登録|—|
|[証拠の改訂に従う三方式の総費用：結果（#74 段階3b）](evidence-cost.md)|結果報告|未登録|
|[到達性の要約と経路を同じ容量で保持する](folding-masks-dev.md)|開発記録|未登録|
|[登録済み基底証明を使う時点での再検査（#74 部分）](ground-revalidation.md)|開発記録|未登録|
|[再検査で何を残すか](incremental-audit-dev.md)|開発記録|[開発成果 F-INCR-AUDIT](research-map.md#f-incr-audit)|
|[逆辺表の寿命を出典の入れ替えから切り離す](live-reverse-dev.md)|開発記録|未登録|
|[終点別の逆向き探索で索引を使い回す](packed-reverse-dev.md)|開発記録|未登録|
|[改訂下の点対点探索（#76）](point-reachability.md)|結果報告|台帳 E-POINT|
|[証拠キャッシュの容量を揃えたとき、何を保存するか](proof-budget-dev.md)|開発記録|[開発成果 F-PROOF-BUDGET](research-map.md#f-proof-budget)|
|[更新後も共有できる到達性の要約](reachability-masks-dev.md)|開発記録|未登録|
|[LogiStream 設計提案 ｜ 問いごとに証明の範囲を選ぶ](reachability-shortcuts-dev.md)|開発記録|[開発成果 F-REACH-GATE](research-map.md#f-reach-gate)|
|[検査済み行の保持期間を照会履歴から選ぶ](retention-control-dev.md)|開発記録|[開発成果 F-RETENTION-CONTROL](research-map.md#f-retention-control)|
|[撤回後に再利用できる到達不能の根拠（#74、#76）](reusable-cuts.md)|結果報告|台帳 E-CUTS|
|[改訂をまたぐ探索木の保持（#76、#74 の部分実験）](revision-forest.md)|結果報告|台帳 E-REVISION|
|[現行版の検査済み行を優先する到達性照会](row-first-dev.md)|開発記録|[開発成果 F-ROW-FIRST](research-map.md#f-row-first)|
|[異なる始点から合流する経路の検査を共有する](shared-suffix-dev.md)|開発記録|[開発成果 F-SHARED-SUFFIX](research-map.md#f-shared-suffix)|
|[照会が集中する終点のための逆向き探索](target-cuts-dev.md)|開発記録|未登録|
|[逆向き探索をいつ休止し、いつ再開するか](target-sleep-dev.md)|開発記録|未登録|
|[証明検査・保持方式の単独効果と統合効果（#505、事前登録）](unified-audit-protocol.md)|計画・事前登録|—|
|[証明検査・保持方式の単独効果と統合効果：結果（#505）](unified-audit.md)|結果報告|未登録|
|[改訂をまたぐ検査済み経路の選択保持（#74、#90、#91、#96）](versioned-rows.md)|結果報告|台帳 E-VROWS|
|[撤回・失効で検査済み証明を更新する有限監査（#74 部分）](withdrawal-audit.md)|開発記録|未登録|
|[同一の撤回監査を3方式で比較する（#74 部分）](withdrawal-profile.md)|開発記録|未登録|
|[#74 継続する撤回・訂正の小規模対照：実行前の固定条件](withdrawal-stream.md)|開発記録|未登録|

## 証明の探索と保持（35件）

|文書|種別|成果の記録|
|---|---|---|
|[版と文脈が交替する列で再検査候補を選ぶ](cellxgene-admission-dev.md)|開発記録|未登録|
|[証拠を4枠に残すとき、5件目をいつ登録するか](cellxgene-bypass-dev.md)|開発記録|未登録|
|[証拠を毎回登録し、入れ替える位置を切り替える](cellxgene-victim-dev.md)|開発記録|未登録|
|[4枠の外にある証拠を、必要になってから保存する](evidence-spill-dev.md)|開発記録|未登録|
|[#69 非導出証明書の検査と資源制約付き比較（実験用）](experimental-negative-certificate.md)|開発記録|未登録|
|[規則削減を続けるか、少量の試行で決める](horn-adaptive-reduction-dev.md)|開発記録|未登録|
|[複数前提の証明を撤回後に再検査する](horn-alternatives-dev.md)|開発記録|[開発成果 F-HORN-ALTERNATIVES](research-map.md#f-horn-alternatives)|
|[探索と証明で異なる規則を使う](horn-backbone-dev.md)|開発記録|未登録|
|[#69 正負証明書付きの索引再利用（合成 dev、固定条件）](horn-bind-dev.md)|開発記録|未登録|
|[H系列の循環を含む証明探索：共通作業量上限での追試（#69）](horn-budget-h-followup.md)|開発記録|未登録|
|[Horn の最小根拠をどこまで展開するか](horn-cdph-dev.md)|開発記録|未登録|
|[更新列の特徴と過去の実測から Horn の推論方式を選ぶ](horn-choice-dev.md)|開発記録|未登録|
|[Common-cap development comparison (#69)](horn-common-cap-dev.md)|開発記録|未登録|
|[H系列の非導出検査：前提位置の再利用を試す（#69）](horn-cut-witness.md)|開発記録|未登録|
|[事実の追加と撤回で Horn の証拠を使い分ける](horn-delta-dev.md)|開発記録|未登録|
|[Horn の再探索に残す予算と、事実の参照履歴](horn-reserve-dev.md)|開発記録|未登録|
|[#204 循環と前提共有を分けた手書きの開発例](horn-ring-dev.md)|開発記録|未登録|
|[Closed wait SCC completion: matched non-SCC control (development)](horn-scc-peeling-control.md)|開発記録|未登録|
|[#69 循環対応・継続型タブリングと証明検査費用を考慮した探索計画の開発比較](horn-suspension-dev.md)|開発記録|未登録|
|[Trusted macro declaration check (development only)](horn-trusted-macro-dev.md)|開発記録|未登録|
|[循環する Horn 規則で、結論を保ったまま証明を更新する](horn-version-scc-dev.md)|開発記録|未登録|
|[#69 Python demand control: amortizing the rule-head map](index-reuse.md)|開発記録|未登録|
|[学習した案内が強い記号推論を上回る負荷の特定（#69、事前登録の草案）](neural-crossover-protocol.md)|計画・事前登録|—|
|[#206 LSRA/1 のバイト会計と、永続容量を比較する前提](proof-root-frame-byte-accounting-dev.md)|開発記録|未登録|
|[#206 直結証明に限った平坦・共有保存の往復試作](proof-root-layouts-dev.md)|開発記録|未登録|
|[#206 保存方式に共通の意味マニフェスト（開発用）](proof-root-manifest-dev.md)|開発記録|未登録|
|[書き込み上限を増やすと、証拠の再利用は増えるか](receipt-budget-dev.md)|開発記録|未登録|
|[証拠を上書きするときに、戻すための予算を残す](receipt-reserve-dev.md)|開発記録|未登録|
|[証拠を複製せずに二つの保存戦略を比較する](shadow-receipts-dev.md)|開発記録|未登録|
|[読み出しを維持したまま、証拠の上書きを止める](spill-freeze-dev.md)|開発記録|未登録|
|[#69: Stage B H-cell negative saturation diagnosis](stage-b-negative-diagnostic.md)|開発記録|未登録|
|[#69: 時間制限下の循環対応と関連範囲探索（Linux試作）](timed-horn-pilot.md)|開発記録|未登録|
|[保存方式をいつ切り替えるか](transfer-cost-dev.md)|開発記録|未登録|
|[#69: varied queries over fact revisions (Rust control)](varied-revisions.md)|開発記録|未登録|
|[Selected-witness label boundary (development only)](witness-label-boundary-dev.md)|開発記録|未登録|

## 証拠・確率・証明の信頼管理（17件）

|文書|種別|成果の記録|
|---|---|---|
|[#72 依存する証拠の確率境界：有限参照実験](dependent-bounds.md)|開発記録|未登録|
|[#72 同一の合成入力に対する手法別の計測](dependent-profile.md)|開発記録|未登録|
|[型付き信頼状態の契約（#71、仕様と反例の事前固定）](epistemic-contract.md)|契約・仕様|—|
|[証拠の改訂と証明の失効の契約（#74、仕様と反例の事前固定）](evidence-revision-contract.md)|契約・仕様|—|
|[#72 明示された有限分布に限った独立性検査](finite-independence.md)|開発記録|未登録|
|[#73 FLP-0 の出現位置と基底 IR の手動対応](flp-alignment.md)|開発記録|未登録|
|[#75：同一の合成群の将来区間（事前条件）](group-time-dev.md)|開発記録|未登録|
|[Lean 証明受理の契約（#73、仕様と反例の事前固定）](lean-admission-contract.md)|契約・仕様|—|
|[#73 Lean 入場前の封筒照合（段階1の限定実験）](lean-preflight.md)|開発記録|未登録|
|[#75：追加観測1回の価値（合成 dev の事前条件）](observation-value-dev.md)|開発記録|未登録|
|[#76：台帳で証明できることと観測の正しさ（合成 dev の事前条件）](paired-worlds-dev.md)|開発記録|未登録|
|[#72 検査済み証明から支持経路の区間へ](proof-evidence.md)|開発記録|未登録|
|[Received conclusion and proof (development only)](received-horn-evidence-dev.md)|開発記録|未登録|
|[#75 有料観測の欠測と棄権を分ける（合成 dev の固定条件）](report-loss-dev.md)|開発記録|未登録|
|[#76 異議付きの報告を再送したときの棄権（固定合成 dev）](selective-replay-dev.md)|開発記録|未登録|
|[#75 出典別の群条件率：合成 dev だけの事前条件](source-calibration-dev.md)|開発記録|未登録|
|[Two paid reports under one logical budget (#75 / R06)](two-step-evi-dev.md)|開発記録|未登録|

## 言語入力と意味忠実性（16件）

|文書|種別|成果の記録|
|---|---|---|
|[人物名の直接選択と位置参照の比較（#115、試験1）](binding-protocol.md)|計画・事前登録|—|
|[語順に対する不変性の事後診断（#115）](binding-repair.md)|開発記録|未登録|
|[語順正規化の別分割・別除外構文での再現（#115、試験2）](binding-replication-protocol.md)|計画・事前登録|—|
|[語順正規化の別分割・別除外構文での再現（#115、試験2）](binding-replication.md)|結果報告|台帳 E-BINDREP|
|[人物の選択と語順の正規化（#115）](binding.md)|結果報告|台帳 E-BINDING|
|[外部生成器への転移試験（#46）](external-transfer.md)|結果報告|台帳 E-TRANSFER|
|[外部の真偽問題での誤受理の測定（#46）](external-truth.md)|結果報告|台帳 E-TRUTH|
|[意味忠実性の評価（#77、事前登録）](faithfulness-eval-protocol.md)|計画・事前登録|—|
|[意味忠実性の評価の結果（#77）](faithfulness-eval.md)|結果報告|未登録|
|[入力経路の比較計画（#48）](input-equivalence.md)|結果報告|台帳 E-INPUT|
|[Synthetic R01 stratified receipt check (#77 AUD-04/08)](r01-stratified-receipt-dev.md)|開発記録|未登録|
|[R02 candidate-ledger development probe (#115)](r02-candidate-ledger-dev.md)|開発記録|未登録|
|[S3: 省略・照応・作用域の読みの検証付き探索（#127、事前登録）](s3-context-protocol.md)|計画・事前登録|—|
|[S3 公式評価の実行権（#127、#292）](s3-run-right.md)|契約・仕様|—|
|[意味忠実性・証明妥当性・前提の真偽を分けて記録する契約（#77 の契約部分）](semantic-faithfulness-contract.md)|契約・仕様|—|
|[#77 時制を落として肯定しないための手書き開発例](temporal-frame-dev.md)|開発記録|未登録|

## GKR（生成的知識）（24件）

|文書|種別|成果の記録|
|---|---|---|
|[Trust-boundary diagnostic for one local age rule (Refs #88)](gkr-age-evaluator-binding-dev.md)|開発記録|未登録|
|[Synthetic multiple-switch age replay (#87)](gkr-age-transition-table-dev.md)|開発記録|未登録|
|[固定開発用 GKR 年齢照会のプロセス間再検査](gkr-age-wire-dev.md)|開発記録|未登録|
|[Fixed synthetic clock and correction replay (#87)](gkr-clock-month-restart-dev.md)|開発記録|未登録|
|[#87 固定オフセットでの有効日照会 v1](gkr-clock.md)|契約・仕様|—|
|[日単位の契約境界と訂正の再照合（#87）](gkr-contract-temporal-boundary-dev.md)|開発記録|未登録|
|[#92 固定年齢ビューの費用内訳（合成 dev、実行前の条件）](gkr-cost-dev.md)|開発記録|未登録|
|[#87 日単位のイベント順と遅着・撤回の合成回帰](gkr-event-grid-dev.md)|開発記録|未登録|
|[Finite caller-selected GKR age view (#90)](gkr-finite-age-view-dev.md)|開発記録|未登録|
|[明示固定オフセットでの合成年齢再照合（#87）](gkr-fixed-offset-replay-dev.md)|開発記録|未登録|
|[Finite next change for UTC age (#90)](gkr-next-age-change-dev.md)|開発記録|未登録|
|[Period-cost break-even reference (development only)](gkr-period-cost-reference-dev.md)|開発記録|未登録|
|[#86 ローカル日付照会結果の再照合（合成・任意利用）](gkr-replay.md)|契約・仕様|—|
|[#91 同じ照会の反復を1バッチだけまとめる（合成 dev）](gkr-route-dev.md)|開発記録|未登録|
|[#90 現在の年齢根拠と次の意味変化日を同一版で読む](gkr-scheduled-age-view-dev.md)|開発記録|未登録|
|[Typed spouse view of a verified synthetic receipt](gkr-spouse-view-dev.md)|開発記録|未登録|
|[棚卸し数と補足の再照合（合成開発用・#86）](gkr-stock-observation-dev.md)|開発記録|未登録|
|[Explicit tenure intervals: synthetic reference (#87)](gkr-tenure-interval-reference-dev.md)|開発記録|未登録|
|[#90 二時点の年齢ビュー（合成 dev）](gkr-view-dev.md)|開発記録|未登録|
|[GKR：生成的知識表現と型付き時間依存関係の契約（#86）](gkr.md)|契約・仕様|—|
|[#208 合成試験の旧版と現行版の分離](gkr208-test-separation.md)|監査・注記|—|
|[Birth-month replay from a fixed synthetic committed history (#87 / #35)](parent-birth-month-commit-dev.md)|開発記録|未登録|
|[固定 parent 原本と GKR の照会（#358 / #86・開発対照）](parent-prefix-gkr-dev.md)|開発記録|境界試験の記録|
|[Fixed parent history with commit-bound GKR annotations](parent-temporal-commit-dev.md)|開発記録|未登録|

## AMC（記憶整理）・スナップショット・技能（33件）

|文書|種別|成果の記録|
|---|---|---|
|[Synthetic closure publication bound to an AMC index contract](amc-closure-publication-dev.md)|開発記録|未登録|
|[条件付き観測の版固定再生（#96、開発用）](amc-conditioned-replay-dev.md)|開発記録|未登録|
|[Repeated conflict comparison with explicit raw fallback](amc-conflict-repeat-dev.md)|開発記録|未登録|
|[Comparing active conflict occurrences in development (Refs #96)](amc-conflicting-occurrences-dev.md)|開発記録|未登録|
|[AMC：適応的記憶整理の契約（#94）](amc-consolidation.md)|契約・仕様|—|
|[#103：5周期の入力・出典・失敗分母の予備検査](amc-cycle-dev.md)|開発記録|未登録|
|[Repeatable equivalence preflight on one age exception (Refs #96)](amc-exception-repeat-dev.md)|開発記録|未登録|
|[Finite alias-map replay (development only)](amc-finite-alias-map-dev.md)|開発記録|未登録|
|[#96 同じ値を返す2経路で、撤回した根拠を見分ける](amc-paired-withdrawal-dev.md)|開発記録|未登録|
|[#98 合成監査を明示的に1周期だけ呼ぶ](amc-report-audit-cycle-dev.md)|開発記録|未登録|
|[#98 合成報告の監査：同じ座席数を伝える転載と、異なる報告](amc-report-audit-dev.md)|開発記録|未登録|
|[Fixed local seat-count lineage](amc-report-lineage-dev.md)|開発記録|未登録|
|[Synthetic rolling spend before dispatch (#100)](amc-rolling-spend-dev.md)|開発記録|未登録|
|[#103 整理時期と復元の有無で変わる台帳の読取行数（合成 dev）](amc-schedule-dev.md)|開発記録|未登録|
|[AMC：トランザクション型スナップショットと安全なロールバック（#99）](amc-transactions.md)|契約・仕様|境界試験の記録|
|[Offline ancestor-closure comparison (development only)](ancestor-closure-supervised-dev.md)|開発記録|未登録|
|[Opt-in offline supervisor matrix](ancestor-closure-supervised-matrix-dev.md)|開発記録|未登録|
|[Independent ordered ancestor-body comparator (development only)](ancestor-ordered-verifier-dev.md)|開発記録|未登録|
|[複数プロセスの同時書込で記録の混在と二重精算が起きないかを試す（#586・#358 開発対照）](concurrent-writers-dev.md)|開発記録|未登録|
|[統合系列の操作順序を乱数で変えて参照状態機械と照合する（#524・#358 開発対照）](integrated-order-dev.md)|開発記録|未登録|
|[#95 原記録の可逆性：合成 dev 4 件](raw-record-dev.md)|開発記録|未登録|
|[Synthetic raw-record sharing by scope](raw-record-scope-dev.md)|開発記録|未登録|
|[Held-out applicability evidence for a fixed counter skill (#101 / R04)](skill-heldout-applicability-dev.md)|開発記録|未登録|
|[Post-run cancellation across raw and publication changes (Refs #358)](snapshot-cancel-cross-dev.md)|開発記録|未登録|
|[Fixed candidate-only fallback after one documented delivery gap](snapshot-candidate-fallback-dev.md)|開発記録|境界試験の記録|
|[Snapshot publication generation at a serial handoff (#358)](snapshot-epoch-handoff-dev.md)|開発記録|境界試験の記録|
|[One fixed raw-correction, HME and receive trace (Refs #358)](snapshot-hme-receive-dev.md)|開発記録|境界試験の記録|
|[One cut, three decisions (Refs #99)](snapshot-policy-aba-dev.md)|開発記録|未登録|
|[Read current visibility at synthetic handoff (Refs #358)](snapshot-receive-visibility-dev.md)|開発記録|境界試験の記録|
|[Opt-in rollback target readability diagnostic (#99)](snapshot-rollback-readiness-dev.md)|開発記録|未登録|
|[Opt-in snapshot stage body substitution reproduction (#99)](snapshot-single-stage-dev.md)|開発記録|未登録|
|[Trusted snapshot verdict (synthetic development only)](snapshot-trusted-verdict-dev.md)|開発記録|未登録|
|[検査器選択世代の公開直前照合（合成開発対照）](snapshot-verifier-selection-dev.md)|開発記録|未登録|

## HME（異種記憶）と役割（6件）

|文書|種別|成果の記録|
|---|---|---|
|[Deferred HME catch-up control](hme-catchup-dev.md)|開発記録|未登録|
|[二つの候補ストアと固定役割の切替（開発診断）](hme-two-store-dev.md)|開発記録|未登録|
|[Reopening a fixed two-role HME development fixture](hme-two-store-resume-dev.md)|開発記録|未登録|
|[ADR — 異種記憶を候補生成に限定する（#107、提案）](hme.md)|計画・事前登録|台帳 E-HME|
|[Normalization direction: a finite real-vector reference (#110)](normalization-direction-reference-dev.md)|開発記録|未登録|
|[同じ容量とキーで役割の寄与を分離する実験（#45）](role-controls.md)|結果報告|台帳 E-ROLE|

## ニューラル機構と反復推論（13件）

|文書|種別|成果の記録|
|---|---|---|
|[#59 Error-bounded contrastive guidance: exact rational verification](certified-guidance.md)|契約・仕様|—|
|[Continual-score arithmetic reference (#102)](continual-score-reference-dev.md)|開発記録|未登録|
|[#57 exact decoupled scalar-gate affine reference (development only)](decoupled-affine-reference-dev.md)|開発記録|未登録|
|[Phase 6: Contrastive recurrent reasoning and bounded memory research](phase6-recurrent-research.md)|計画・事前登録|—|
|[Phase 6 Stage A: recurrent reference model, frozen manifest (#55)](phase6-stage-a.md)|結果報告|台帳 E-STAGEA|
|[Phase 6 Stage B: #55 Proof-LoopCD confirmatory manifest](phase6-stage-b.md)|結果報告|台帳 E-STAGEB|
|[Phase 6 Stage C: #56 adaptive recurrent depth, frozen manifest](phase6-stage-c.md)|結果報告|台帳 E-STAGEC|
|[Phase 6 Stage D: #56 iterative deepening at the same firing budget, frozen manifest](phase6-stage-d.md)|結果報告|台帳 E-STAGED|
|[Phase 6: #56 transactional reasoning workspace](phase6-transaction.md)|契約・仕様|—|
|[R05: isolate the attribution-label intervention (#118)](r05-attribution-ablation-design.md)|計画・事前登録|—|
|[#58 single-output affine reference (development only)](sparse-affine-reference-dev.md)|開発記録|未登録|
|[Synthetic Stage D run receipt (development only)](stage-d-run-receipt-dev.md)|開発記録|未登録|
|[Semantic SynapseCore: condition on the deviation bound](synapsecore-deviation-bound-note.md)|監査・注記|—|

## 協調実行と受け渡し（11件）

|文書|種別|成果の記録|
|---|---|---|
|[Direct local reasoning settlement (development, #355)](aoe-direct-settlement-dev.md)|開発記録|境界試験の記録|
|[A closed two-node plan before reservation (Refs #355)](aoe-fixed-plan-preflight-dev.md)|開発記録|境界試験の記録|
|[A fixed reasoning-to-evidence flow (Refs #355)](aoe-ground-projection-dev.md)|開発記録|境界試験の記録|
|[Permission at receipt and the next reservation (Refs #355)](aoe-policy-receipt-dev.md)|開発記録|境界試験の記録|
|[Single-connection handoff settlement control (#355 / #99)](aoe-sqlite-handoff-settlement-dev.md)|開発記録|未登録|
|[Claim-bound reward accounting (development only)](claim-bound-reward-dev.md)|開発記録|未登録|
|[Current commit, knowledge day and HME receipt (Refs #358)](commit-day-hme-live-spike.md)|開発記録|境界試験の記録|
|[Synthetic handoff receipt and start evidence](handoff-ack-dev.md)|開発記録|未登録|
|[Synthetic backlink (development only)](raw-backlink-dev.md)|開発記録|未登録|
|[Fixed synthetic receiver restart](receiver-journal-dev.md)|開発記録|境界試験の記録|
|[Serial publication changes at receiver journal boundaries](receiver-journal-publication-scope-dev.md)|開発記録|未登録|
