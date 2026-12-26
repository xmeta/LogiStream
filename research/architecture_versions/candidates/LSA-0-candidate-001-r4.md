# LSA-0-candidate-001-r4

## 識別、範囲、採否

- ID: LSA-0-candidate-001-r4。親: LSA-0。先行 [r1](LSA-0-candidate-001-r1.md)・[r2](LSA-0-candidate-001-r2.md)・[r3](LSA-0-candidate-001-r3.md) の記録は変更しない。
- 固定歴史ソース: [f06caa62b418f3c6d280a46b4362709b1b485c9c](https://github.com/xmeta/LogiStream/tree/f06caa62b418f3c6d280a46b4362709b1b485c9c)。#529 の有限開発対照を使用する。r4 記録の追加先基準 [0c9cd285219b9018a819854363c31a5c626fd6e4](https://github.com/xmeta/LogiStream/tree/0c9cd285219b9018a819854363c31a5c626fd6e4) の現行・#535 のバッチ対照を測ったものではない。
- 実装・互換版: r1/r2 構想の統合実装版は未定（implementation_sha=null）。採否: **PROPOSED、一律の既定再検査は NO-GO**。記録追加時には index の current=LSA-0、promotion=null を維持し、LSA-1 を発行しない。
- r3 の限定論理tick結果に、同じ固定負荷の物理測定と別時刻再測定を追補する。新しい制御フロー、製品 API、既定ソルバ、外部認可、スキーマの変更は行わない。

## 構成、固定負荷と検査境界

7 ケースの限定 CELLxGENE sex profile → 8照会列 × 3系列 × 3 mode → 明示の版・文脈・原本拘束 → 正証明と完全 cut の検査済み決定（決定できなければ UNKNOWN、部分証拠なし）。

対照 direct は各照会で常に evaluate。trial は直前の決定票がある場合に実際に recheck、UNKNOWN 時だけ残りの cap で evaluate。初回/直前 UNKNOWN の場合は直接 evaluate。各 stream で票を消去する。双方同じ総論理 cap 4,096、全結果を消費する。再検査の一致は承認/署名/ACL の保証ではない。

固定 r3 [公開 plan](../evidence/LSA-0-candidate-001-r3/plan.json) そのもの（SHA-256 `ea2451f9a929395e7f5b761d465f4eaa5dc10a88d8e0270c3a89a62a22e8a7e6`）。A は同じ有効入力の反復、B は版・文脈交替、C は同一版の混合（同じ照会、別根拠、訂正相当の期待入力、欠落・未観測）。実際の ledger 更新/SQLite/I/O を発生させたものではない。

初回・再測定とも計時前、固定6原本の Git blob + SHA-256、72行=144最終出力（各経路54 ALLOW /12 DENY /6 UNKNOWN、誤受理0、cap超過0、全結論・理由・binding・正証明/完全 cut・UNKNOWN 部分証拠なし）を検査。canonical rows SHA-256 `d19fd467f40c4b67751977f1d4daacd1a743d65adbfe63ffe766e93ad6469218`。再測定の別担当は元実装・元測定・r3 原文非関与で、固定コードの実APIを別の前照合実装で再評価した。元結果は既知、同じ測定コード・同じ Cloud 種別を再実行しており盲検・独立測定ハーネス・別機種・独立実データではない。

## 物理計画、分母、費用範囲

初回 [固定計画](../evidence/LSA-0-candidate-001-r4/physical-plan.json) は 2026-12-26 15:38:02 UTC 保存、raw 保存は同日15:39:23 UTC（計測の正確な絶対開始時刻ではない）。再測定 [事前登録](../evidence/LSA-0-candidate-001-r4/repeat-plan.json) は15:44:56.128 UTC保存受理・照合済み、15:45:47 UTC開始。両者の記録を別々に保持する。

各回9セル×12 paired block（108/108完走、各セル 6 AB/6 BA、順番は交互で乱順化ではない）、順次 fresh Python 子216個＋ハーネス前照合子1個。各子 cold 1 stream（8要求）、warmup 8（64）、timed 32（256）、no-op 32（256消費）で、各回55,296 timed要求（各経路27,648、decided25,344/UNKNOWN2,304）、cold1,728、warmup13,824、no-op消費55,296。失敗・欠損・打切り0。PIDは記録されていない。fresh childは各arm別subprocess呼出と全完走のコード・記録による。対を比較単位とし、個々の要求を独立サンプルとして扱わない。

各回親予算120秒、子20秒、途中の回数変更/結果選別/再試行なし。初回21.394201545秒、再測定24.078184175秒（親前照合開始から全child待機を含む）。CPython3.12.16、Linux6.18.64 x86_64、`-I -S -B`、専用読み取り専用環境でメモリ内固定原本。時計は perf_counter_ns（wall）・process_time_ns（当該子CPU）、広告分解能1ns、実効精度保証なし。固定CPUや外部負荷は制御していない。

warm 計時範囲には FieldInput 生成、binding/compile/solver/recheck/fallback、判定・票更新・stream消去、同一の軽量結果CRC消費を含める。静的spec準備/ソース読み込み・payload parse、初回cold・warmup・no-opは別。no-op は同じ入力生成・結果消費、solver/票更新なしで差し引かない。親全体wallは起動等を含むが製品利用者の end-to-end ではない。RSS は Linux `RUSAGE_SELF.ru_maxrss` KiB、harness/原本・module・warmup を含む子全体の最大値で、solver単独/増分のメモリではない。

timed の各streamは status/reason/binding/evidence ID のCRC32、論理tick合計と決定数を照合した。CRC32 は意味同値の証明や衝突耐性の保証ではない。raw の各子には代表tupleのみ記録（逐要求の意味ラベル/独立採点なし）。独立前照合は上記固定72行、計時55,296全要求を個別独立意味採点済みとはしない。

## 固定結果と独立再集計

下表は同じ対の trial/direct 比の中央値と、paired index 12個の再標本化10,000回（seed 20261226+ゼロ始まりセル番号、中央値の線形 inclusive 2.5%/97.5%分位点）による記述的95%区間。小標本、分布や独立性仮定の限界、他セルへの一般化・多重比較・非劣化の統計的保証なし。各 mode と系列を別々に、二回を合算せず表示する。

<!-- physical-history table:start -->
| 系列・mode | 初回 warm wall | 再測定 warm wall | 初回 warm CPU | 再測定 warm CPU |
|---|---:|---:|---:|---:|
| A whole | 0.410 [0.369, 0.469] | 0.423 [0.369, 0.493] | 0.410 [0.369, 0.469] | 0.423 [0.369, 0.493] |
| A cone | 0.398 [0.344, 0.457] | 0.331 [0.316, 0.348] | 0.398 [0.344, 0.457] | 0.331 [0.316, 0.348] |
| A suspended | 0.603 [0.446, 0.654] | 0.487 [0.427, 0.538] | 0.603 [0.446, 0.654] | 0.487 [0.427, 0.538] |
| B whole | 1.184 [0.975, 1.340] | 1.193 [0.966, 1.305] | 1.184 [0.975, 1.340] | 1.193 [0.966, 1.305] |
| B cone | 1.166 [1.078, 1.306] | 0.951 [0.767, 1.226] | 1.166 [1.078, 1.306] | 0.951 [0.769, 1.226] |
| B suspended | 1.212 [1.123, 1.339] | 1.298 [1.167, 1.447] | 1.212 [1.122, 1.339] | 1.298 [1.167, 1.448] |
| C whole | 1.099 [1.032, 1.214] | 1.102 [0.940, 1.336] | 1.095 [1.032, 1.214] | 1.102 [0.940, 1.336] |
| C cone | 0.962 [0.881, 1.013] | 0.956 [0.768, 1.097] | 0.962 [0.880, 1.017] | 0.956 [0.768, 1.097] |
| C suspended | 1.020 [0.944, 1.156] | 0.882 [0.715, 1.305] | 1.020 [0.943, 1.156] | 0.882 [0.715, 1.305] |
<!-- physical-history table:end -->

- A は両回、3 mode全36対の warm wall/CPU が短い。B suspended は両回の中央値・区間が1を上回る（warm wall初回11/12対、再測定12/12対が退行）。B wholeの中央値は両回1超、区間は1を跨ぐ。B coneは中央値が1.166→0.951に反転し、再測定区間は1を跨ぐ。
- C whole は初回1.099 [1.032, 1.214] の退行区間が再測定1.102 [0.940, 1.336] で再現されず、再測定のC全modeのwall/CPU区間は1を跨ぐ。C suspendedは中央値方向が1.020→0.882に反転。再測定C suspendedの親全体wall比1.080はwarmと方向が異なる。
- B の論理拒否tickゼロは物理費用ゼロではない。C wholeは論理tick削減11.22%にもかかわらず、warm中央値は両回1超。初回C whole warmブロックp95 32.60→79.67ms、再測定42.71→43.10ms。12個の256要求ブロックのnearest-rank p95は最大ブロックであり、個別照会p95ではない。
- 両回の各セルRSS中央値は両経路で等しい（14,464 または14,592 KiB）。RSS改善や統計的非劣性は未立証。初回A suspended親wall比0.988に対してwarm比0.603、起動費等は無視できない。
- 全条件の raw paired block、各arm合計/中央値/範囲/p95・比・記述区間は初回 [A](../evidence/LSA-0-candidate-001-r4/initial-summary-A.json)・[B](../evidence/LSA-0-candidate-001-r4/initial-summary-B.json)・[C](../evidence/LSA-0-candidate-001-r4/initial-summary-C.json) に保持。独立の [初回再集計](../evidence/LSA-0-candidate-001-r4/initial-recalculation.json) は9セル×15指標の2,295スカラーが相対/絶対許容誤差1e-13以内で一致。[再測定集計](../evidence/LSA-0-candidate-001-r4/repeat-recalculation.json) は新rawから別算、初回と数値一致を要求しない。[再検証報告](../evidence/LSA-0-candidate-001-r4/repeat-report.md) に共通費・粗い時刻・範囲・順序別中央値・各対向き等を記録。報告のみ公開リンクを整えた派生文書であり、元報告SHA-256 `0c397a241659e7bf7f5cd2e230336f04c7c0203322a7611bd271e7807ae4c6db` と区別する。

初回 [raw](../evidence/LSA-0-candidate-001-r4/initial-raw.json) SHA-256 `bd12c6647e5998e99e992946b030b9faa3e246fbd8afec900c3ee9251f243b00` と再測定 [raw](../evidence/LSA-0-candidate-001-r4/repeat-raw.json) SHA-256 `27db264b3010068ebef9a4b4676af87e2ed3df042989c6fd5dd6c7db7762d14c` は原バイト。別々の事前計画・rawを変更せず、共通測定 [worker](../evidence/LSA-0-candidate-001-r4/worker.py)・[orchestrator](../evidence/LSA-0-candidate-001-r4/orchestrator.py) は同一原文のみ保存。[原集計コード](../evidence/LSA-0-candidate-001-r4/initial-analysis.py)、[独立前照合](../evidence/LSA-0-candidate-001-r4/independent-verify.py)、[独立集計コード](../evidence/LSA-0-candidate-001-r4/independent-analyze.py) も実行原文。[入力照合と独立前照合結果](../evidence/LSA-0-candidate-001-r4/input-checks.json) は6固定blob/shaの確認記録であって、署名/外部アクセス権限の証明ではない。

## 再現と検査

リポジトリ直下で：
- `python -B -m reproduction.cellxgene_recheck_physical_history`：保存物のSHA-256、事前計画、108対×2と全分母、固定r3の論理結果・原物理summary/独立再集計、9セル×15指標、比較表とr4行を決定論的に検算。保存コードを実行せず、性能測定も Git オブジェクトの取得も行わない。
- `python -B -m unittest tests.test_cellxgene_recheck_physical_history -v`：構造検査のみ。通常CIで時刻を再測定、性能閾値への固定、原環境の再構築を要求しない。

歴史再現は、全6本の Git オブジェクトと固定 r3 事前planが既にある完全な非partial/promisor checkoutでネットを使わず、別途実行許可・新実験の予算/条件を固定してから行う。既存 `reproduction.cellxgene_recheck_cost_history` の `read_artifacts`・`load_artifact_bytes`・`source_database` を利用し、既存のオブジェクト検査を省略しない。そこから得た各ソースを公開planの `source_sha` 列挙順に並べ、path→{source, blob, sha256} の辞書を `json.dumps(..., ensure_ascii=True, separators=(",", ":"))` で生成。UTF-8 payload SHA-256 を `3e5ae8c26e6545af2ad42c55f708291cb52d69f738c633541ba2546be2199a06` と照合する。r3 planは元バイトをUTF-8に復号し、r4 `physical-plan.json` と `repeat-plan.json` も保存バイトをそのまま使う。古い raw を上書きしない。

独立前照合には `[python, "-I", "-S", "-B", "-c", independent_verify_text, source_payload, logical_plan_text, physical_plan_text, repeat_plan_text]` を使う（事前に全SHA照合）。72行完全照合が成功するまでは計時しない。別途手動計時は `[python, "-I", "-S", "-B", "-c", orchestrator_text, worker_text, source_payload, logical_plan_text, physical_plan_text]`。標準出力は新しい別記録に保存し、親120秒/子20秒/失敗時停止を維持する。計時が別時刻になるので比・時刻・RSSの旧値への完全一致は要求しない。元計測の事前計画は新実験の事前登録と同一視しない。コードの引数は原文のもの。歴史 Git object/CLI ルートと、この手順による再計時は本追補作成時に未実行。元の二回は取得済み固定6公開ソースをメモリ内で直接実行した記録である。

## 採否・残課題・復帰

本追補の結論は **既定経路への一律再検査は NO-GO**。候補の選択制御は別仮説として、同じ固定入力/版/文脈の信頼できる期待値が明らかに異なる場合に再検査試行を省く可能性を検討できるが、合致しても必ず原本拘束・証拠の完全再検査が必要。選択キーを根拠や認可に使わない。選択制御の品質、費用、誤選択、実運用上の改善は未評価であり、昇格理由にしない。

本実験では SQLite/I/O、更新/復旧/棄権の待ち時間を含む全ライフサイクル、異なる実用負荷・別環境・製品への外挿、資源非劣化、外部送達時の認可は未検証。r1/r2構想の版固定/追随、永続化、ACL撤回、競合等の条件を満たすことと別問題。採用には事前に固定した実用負荷ごとに安全性、期限内検査済正答率、CPU、実ピークRSS、個別応答p95の非劣化と実用改善幅/不確実性条件を満たす必要がある。復帰先は従来の明示現版照会・原本検査・全生成であり、過去の権限・旧根拠を復元しない。
