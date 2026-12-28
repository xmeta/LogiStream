# LSA-0-candidate-001-r5

## 識別・範囲・採否

- ID: LSA-0-candidate-001-r5、親 LSA-0。[r1](LSA-0-candidate-001-r1.md)、[r2](LSA-0-candidate-001-r2.md)、[r3](LSA-0-candidate-001-r3.md)、[r4](LSA-0-candidate-001-r4.md) の履歴・原データを変更しない。
- 固定歴史ソース [f06caa62b418f3c6d280a46b4362709b1b485c9c](https://github.com/xmeta/LogiStream/tree/f06caa62b418f3c6d280a46b4362709b1b485c9c) の6公開ソース、r3 [logical plan](../evidence/LSA-0-candidate-001-r3/plan.json) SHA-256 `ea2451f9a929395e7f5b761d465f4eaa5dc10a88d8e0270c3a89a62a22e8a7e6`。選択器の設計固定元 c2e66e2c528a73f243c54d7cd88c32712cffe788。測定は後述の私的原文であり、将来の統合Git commit を実測版とみなさない。
- 実験的 [selector](../../../reproduction/cellxgene_recheck_selector_dev.py) と [tests](../../../tests/test_cellxgene_recheck_selector_dev.py) を opt-in 開発対照として追加する。r5 構想の製品実装版は未定（implementation_sha=null）。採否: **PROPOSED、既定経路への昇格 NO-GO/HOLD**。既定 direct、current=LSA-0、promotion=null を維持する。
- r4は同一固定負荷の二経路（direct対常時再検査）を別時刻2回測定した別の証拠。本追補は実際の選択器を含む**三経路の物理測定は1回だけ**であり、独立検証者による再集計と機能検査を第二の物理測定と数えない。

## 構成・信頼境界・r4との差分

同じ有限 CELLxGENE schema/PATO 参照規定の入力を、原本の有限整数Horn求解/証拠検査と明示版・文脈に束縛する。次の3経路（A/B/Cは経路名であり、後述の系列A/B/Cとは別）を比較する。

- direct: 全照会を native evaluate、cap4,096。
- unconditional: 直前の自インスタンスの決定票がある場合に実 native recheck を試行、UNKNOWN のときは残capだけevaluate。初回/直前UNKNOWNはevaluate。stream先頭で票消去。
- selector C: exact FieldInputの7欄（schema/tissue、organism、presence、value、availability、profile_complete）を不変の組み込み値として取り込み、完全な型境界と単一serial stream/principal/modeを検査。直前の自分の決定票があり exact key が合致する場合でも、必ず実 native recheck に委ねる。違う・不明の場合はnative evaluate、再検査失敗は残capのevaluate。最終native Decision（理由、binding、証拠、操作ごとの費用）は変えず、Selection にルートとrecheck/fullの合算tickを分離して保持する。UNKNOWN、不正ラベル又は例外の先頭で旧stateを消去、外部票の持込・他instance共有・永続キャッシュなし。

ラベルは信頼された逐次呼出側のscope guardであって本人確認・認可・ACLや外部送達時保証ではない。exact built-in型でないオブジェクトの比較、hash、文字列化を呼び出さない。キー一致は再検査を試すかを選ぶだけで、根拠・認可・結論の正しさを証明しない。常に原本binding、正証明/完全cutと予算制約に従い、UNKNOWNに部分根拠を付けない。並行・私的メモリ改変・任意データ・実ストアの契約は対象外。

実測時の実験原文：selector 5,636 B SHA-256 `963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165`、test 20,623 B SHA-256 `81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847`、computed Git blobそれぞれ `3cf4aec557ccef44792a4fce63c4dfe983bcc872`・`fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e`。歴史原文は [完全作者記録](../evidence/LSA-0-candidate-001-r5/functional-author.md) の2追加file unified diff に不変に保存し、将来実験live fileを改善する際にも本記録を最新コードで書き換えない。ここから復元した原文と今回追加2fileは同じbyteとする（将来のlive file更新は禁止していない）。

## 機能実験と独立境界検証

固定3系列×3mode×8照会＝72要求、3経路216最終出力。手ラベルに対応する事実集合、原9 Horn規則、正証明及び完全cut、全binding bytes、UNKNOWN理由と部分証拠なし、各段と残cap/合算capを照合。作者と実装非関与担当がそれぞれメモリ内で実原文と6固定ソースを実行、既存テストと別の独立参照loopを使用。各6/6新unittest非skip成功、各経路54 ALLOW/12 DENY/6 UNKNOWN、誤受理・cap逸脱0（この固定負荷のみ）。

| 経路 | 決定 / UNKNOWN | 総論理tick | recheck dispatch | evaluate dispatch |
|---|---:|---:|---:|---:|
| direct | 66 / 6 | 22,371 | 0 | 72 |
| unconditional | 66 / 6 | 15,806 | 57 | 48 |
| selector | 66 / 6 | 15,806 | 24 | 48 |

回避33回はすべて0 metered tickのbinding拒否であり、常時再検査比の論理tick改善は0。directとの差6,565tickは先行の再検査の性質を引き継ぎ、選択器の追加効果ではない。各modeのAは7→7、Bは7→0、Cは5→1。C系列の選択器route列は INITIAL, RECHECKED, UNMATCHED, UNMATCHED, UNMATCHED, INITIAL, UNMATCHED, INITIAL。

[独立機能検証報告](../evidence/LSA-0-candidate-001-r5/functional-independent-report.md)、[入力照合](../evidence/LSA-0-candidate-001-r5/functional-input-validation.json)、[独立検証コード](../evidence/LSA-0-candidate-001-r5/functional-independent-verify.py)、[実際の結果と72行摘要](../evidence/LSA-0-candidate-001-r5/functional-independent-result.json)。独立摘要行SHA `30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930`。詳細証拠含む全行digest `647737f19a3f1bad5377be64b78ca14e27cb2f4aad060461ba2bd3d1684f419f` は当時の記録値であり詳細列のraw保存はない。全72行摘要は保存しており、旧r3行と原論理tickを別計算で照合できる。

独立追加条件：欄の異物51、外側6、7欄の値差21、別scope15、不正cap12、初期/持込3、初期予算9、再検査予算9、汚損票の残cap fallback48、UNKNOWN消去3、異物保持キー9、snapshot3、拡張型付き反復216対。汚損proof/cut/binding/objectの実recheck→残予算fallbackを検証し、根拠・reason・合算費用、誤受理を照合。拡張対は同じ有限プロファイルで、独立実データセットの意味ではない。機能検査は物理効果の判定と別。

## 三経路の固定物理実測（実験1回、独立static再集計のみ）

2026-12-26 16:00:12.108072 UTC 事前計画保存・照合、16:00:57.051 UTC 起動記録、親全経過32.435629873秒。事前計画SHA `1678436a0f08fbd3010709b1e21391d658dd033753970eabd97ed2c47a272052` ([physical-plan.json](../evidence/LSA-0-candidate-001-r5/physical-plan.json))。同じ6 source + 上記私的selector原文を全3経路で読み込む。事前独立採点72×3を照合し、r3行digest `d19fd467f40c4b67751977f1d4daacd1a743d65adbfe63ffe766e93ad6469218` とselector摘要digestの両方、全dispatch/論理tick/品質一致を前条件とした。

3系列（A同じ有効入力反復、B版/文脈交替、C同一版内の混合）×3mode×12 triplet、全6経路順を各2回、固定seed20261227のLCG Fisher–Yates各cell順をround-robin。全108/108完走・欠損失敗なし、順次324 fresh計測子＋1前照合子（PIDログなし、個別subprocess実行コードと完走に基づく）。各子cold1、warmup8、timed32、no-op32の8要求stream。計時82,944要求（各経路27,648、決定25,344/UNKNOWN2,304）、cold2,592、warmup20,736、no-op消費82,944（再求解なし）。timeout総120秒/子20秒。CPython3.12.16 `-I -S -B` Linux6.18.64 x86_64、専用読み取り専用環境で原本メモリ内ロード。外部Cloud負荷、CPU固定等は統制しない。

warmはFieldInput作成、Cの毎stream constructor・キー/ラベル比較・Selection、同じnative準備/binding/solver/recheck/fallback、各合算cap guard、結果CRC消費・決定数/tick集計・票リセット更新を含む。module/payload/static spec準備、cold、warmup、no-op、親全体wallは別計、差引なし。wall perf_counter_ns、子CPU process_time_ns、広告分解能1 ns（実精度保証なし）。物理RSSは Linux RUSAGE_SELF ru_maxrss KiB、全子（Python/harness/原本・module・warmup含む）で、増分やsolver単独でない。timed stream CRC32/tick/decided照合は代表tupleのみraw保存、82,944要求の逐要求独立意味採点や衝突耐性を意味しない。

## 三経路の結果・採否

各数値は各12 triplet内の対比中央値［記述的95% bootstrap区間］。seed20261227+j（0始まりcell番号）、同じtripletの12個indexを10,000回復元標本化、中央値の線形inclusive分位点、同じdrawを各指標/比に使用。モード間・系列間合算なし。比較単位は個々の要求でなくtriplet。p95は12個256要求blockのnearest-rank最大値、個別応答p95ではない。小標本・限定負荷の記述であり統計的非劣性や製品一般化を証明しない。

<!-- physical-history table:start -->
| 系列・mode | C/direct wall | C/direct CPU | C/unconditional wall | C/unconditional CPU |
|---|---:|---:|---:|---:|
| A whole | 0.477 [0.444, 0.537] | 0.483 [0.444, 0.538] | 0.995 [0.948, 1.121] | 0.995 [0.948, 1.121] |
| A cone | 0.391 [0.351, 0.417] | 0.391 [0.354, 0.417] | 1.172 [0.913, 1.284] | 1.172 [0.914, 1.285] |
| A suspended | 0.548 [0.460, 0.681] | 0.548 [0.458, 0.681] | 1.116 [0.965, 1.219] | 1.116 [0.965, 1.217] |
| B whole | 1.018 [0.929, 1.211] | 1.018 [0.936, 1.210] | 0.873 [0.727, 0.973] | 0.873 [0.727, 0.973] |
| B cone | 1.101 [0.920, 1.279] | 1.101 [0.920, 1.280] | 0.896 [0.684, 1.064] | 0.896 [0.683, 1.066] |
| B suspended | 1.156 [0.967, 1.256] | 1.156 [0.967, 1.252] | 0.915 [0.834, 0.963] | 0.915 [0.834, 0.965] |
| C whole | 0.980 [0.883, 1.124] | 0.979 [0.883, 1.124] | 0.910 [0.721, 0.978] | 0.910 [0.722, 0.978] |
| C cone | 0.994 [0.905, 1.191] | 0.994 [0.905, 1.184] | 0.852 [0.781, 1.145] | 0.852 [0.781, 1.150] |
| C suspended | 1.040 [0.838, 1.179] | 1.040 [0.851, 1.179] | 0.860 [0.791, 1.014] | 0.860 [0.791, 1.014] |
<!-- physical-history table:end -->

事前finite screen: C/direct全9cellでwall・CPU・RSS_warm/RSS_final比の記述95%上限≤1、RSSはさらに全対非増加（max≤1）、事前指定A whole wall区間上限<.95の実用改善条件。A whole改善上限.537470<.95成立、A全3cell warm時間の区間は1未満だが、交替B/混合C全6cellのwall/CPU区間は1を跨ぎ、非劣化条件を満たさない。RSSはB wholeの区間上限1.004310、6cellで全対非増加条件未達（最大1.00862）、等しい中央値でRSS改善を立証できない。全finite条件を満たすのはA coneのみ。**NO_GO_HOLD**。既定directを変更しない。

B交替でC/unconditionalのwhole/suspendedは区間が1未満、coneは1を跨ぐ。混合C wholeも区間1未満、他条件で一様なselector追加改善はない。観測された回避33dispatchの物理負担低減の可能性を支持する条件はあるが、直接経路への一律非劣化は得られない。個別応答遅延、実運用I/O/復旧、他ソース・権限、別環境比較未測定。

[初回物理原raw](../evidence/LSA-0-candidate-001-r5/raw.json) 55,593 B SHA-256 `3b8710c0a14b6d4b7537d3e9965500c3f0ef632a9aeac44bb63c68bf759815f4`、[原報告](../evidence/LSA-0-candidate-001-r5/physical-report.md)、[worker](../evidence/LSA-0-candidate-001-r5/worker.py)、[orchestrator](../evidence/LSA-0-candidate-001-r5/orchestrator.py)、[原集計コード](../evidence/LSA-0-candidate-001-r5/analysis.py)。[原集計manifest](../evidence/LSA-0-candidate-001-r5/summary-manifest.json) の4partを連結した元149,368 B SHA-256 `86fd39fd2eb29202ab77e9d1d69d215c1973c9182e00bd003a40c8d58a317dbe`。別担当の[独立再集計報告](../evidence/LSA-0-candidate-001-r5/physical-independent-report.md)、[audit](../evidence/LSA-0-candidate-001-r5/physical-independent-audit.json)、[独立集計コード](../evidence/LSA-0-candidate-001-r5/independent-recalculate-cell.py) と [A](../evidence/LSA-0-candidate-001-r5/independent-summary-cells-1.json)・[B](../evidence/LSA-0-candidate-001-r5/independent-summary-cells-2.json)・[C](../evidence/LSA-0-candidate-001-r5/independent-summary-cells-3.json) は全9×15指標×（各arm/比の全統計）5,670数値を相対/絶対誤差1e-13以内で一致させた。**独立物理再測定 NOT_RUN**。判定未達後の有利な試行選別禁止。

## 別の計装診断（原因の仮説、性能試験ではない）

実装担当が他の独立raw再集計の完了を待ち、一回のみcProfile計装診断を実施。[固定plan](../evidence/LSA-0-candidate-001-r5/profile-plan.md) SHA `88a823cfdf942b7c43c4fd4fdef58eb11ab90985b537740cdbf27b1bd01efe33` は16:08:32 UTC保存、16:11頃開始、[結果](../evidence/LSA-0-candidate-001-r5/profile-result.md) 原SHA `909895d0e6dd81a5e19af9a22767708643ac08248dd3d01a6de91c1cf69a0714`、公開派生SHAは[provenance](../evidence/LSA-0-candidate-001-r5/provenance.json)に分離。16:12:00 UTC結果保存。[exact stdout](../evidence/LSA-0-candidate-001-r5/profile-stdout.txt) 6,477 B SHA `df8d2097ddef58af797252251296d67eb44b8c4efe1223d47ee63daa905958c4`、実行終了0、PREEXEC_HASHES_VERIFIED。runner SHA `1d299eb22a401fb3c919fa2c355ae0cd75b1770d2767498285f8d7401795db67`、payload SHA `705917e78989f4f49c440fd349f7c000be657277a6ce24b646e2f1a004a01527`。6公開原本＋私的selector 963589…、固定r3planを使用。

A・B系列のsuspended modeのみ、事前組立済入力/label、各arm warmup8×8、計装対象128×8=1,024照会、固定順B direct→selector、A selector→direct。A/B各1,024対（全2,048対、4,096最終出力）完全品質・binding・独立証拠一致、UNKNOWN0、追加scope guard2件は無根拠/無費用で棄権。品質判定は計装窓外。Aの論理tick 201,728→49,408、eval1024→128、recheck0→896、B各214,400tick、eval1024、小計recheck0。各selector実測call：_exact_key1024、_same_key896、_key_shape2816、Selection.__init__1024、step1024、RecheckSelector.__init__128。追加形状検査と途中の型比較に改善余地がある。

ただしBの計装runner差 +44.669754ms のうちnative evaluate累積差 +31.699571ms（**同じeval回数・論理tickでも差**）、runnerからその包含時間を引いた残差 +12.970183ms、selector stepからevaluate累積を除いた値12.848420ms。nonnative残差をselector比較だけの時間・物理遅延の原因と断定しない。包含時間は重複、自己時間/計装負荷・順序・環境変動も未校正。単一計装実測だけでCPU/RSS/p95、非計装の速度、因果効果、別条件の変動を立証しない。

次の最小仮説（**未実装・未測定**）：_same_keyの本体だけでexact tuple/長さ7の両containerを確認し、各対のexact型を外国オブジェクト比較前に確認して7欄を順次比較、最初の不一致でfalseへ。後続の異物欄を比較しない（不一致ならtrueにならない）。trueの全経路で7欄すべてを型検査・比較し、元の異物のeq/hash/strを呼ばない。現在キーcapturingとprior own receipt、native全検査、fallback残cap、scope/Selection契約不変。Aの正しい合致経路を劣化させない。異物左右各欄・差の先頭/中間/末尾、壊れたretained key、6既存試験・72×3・残予算を独立検証し、改良版の物理非劣化について新条件固定の別認可評価を待つ。型検査回数が減っても速度向上は推定でしかない。選択器wrapperの計装差を物理改善量に置換しない。

## 史料保全・再現・受入

[provenance.json](../evidence/LSA-0-candidate-001-r5/provenance.json) は公開用に共有パスだけを相対リンクに置換した派生報告/auditと、原SHA・公開SHA、固定原本・集計の区別を保持する。全原raw、実行コード、独立集計3file、selector作者完全差分を保持。役割：実験selector/test/機能原記録と計装診断の作成担当、初回三経路物理測定・r5編集担当、別の独立機能検証・独立静的再集計担当（先行二経路の独立再測定も担当）。三者はいずれも本記録の証拠作成・実装・編集に関与しており、r5正式査読者は別担当とする。

通常のリポジトリ直下:
- `python -B -m unittest tests.test_cellxgene_recheck_selector_dev -v`：実験selector/testの有限機能試験。歴史物理時刻の再現テストではない。
- `python -B -m reproduction.cellxgene_selector_history` および `python -B -m unittest tests.test_cellxgene_selector_history -v`：固定原物/摘要・9cellの決定論再集計、profile stdout/計装計数・残差、比較表・索引追加の構造監査。過去計測時刻/RSSの再実測・速度閾値固定なし。保存したrunnerコードをこの監査から起動しない。アーカイブの歴史ソースは完全作者diffから復元・hash確認し、将来のactive実験fileと混同しない。

歴史再現（別許可が必要）：固定歴史Gitオブジェクトが取得済みの非partial/promisor完全checkout、ネットを使わず、既存r3 `source_database` で6原本を検査。r3生planと物理事前planのhashをチェックし、公開planのsource_sha列挙順のpath→{source,blob,sha256} compact JSONを生成しSHA `3e5ae8c26e6545af2ad42c55f708291cb52d69f738c633541ba2546be2199a06` を確認。歴史selector/testは完全作者diffから復元し双方hash照合。独立機能scriptはこの6source JSON・公開r3 plan生原文・r4初回事前physical-plan.json・2path→歴史source compact JSONが引数。物理orchestratorは worker原文、6source JSON、r3 plan生原文、selector歴史原文、r5 physical-plan.json を引数（それぞれUTF8文字列）。前照合のみを先行させ、別途測定許可・条件固定なしに計時しない。元raw上書き禁止、旧時刻値との一致を要求しない。

profile payloadは `sources` の配列を horn_budget_solver → _horn_original_evidence → semantic_core → horn_original_check → horn_indexed_original_dev → cellxgene_sex_profile_dev の順に、各オブジェクトの挿入順 path/source/blob/sha256 とし、`selector` は path/source/sha256/blobの順、次に解析済r3 `plan`。compact JSON（ASCII、区切り","/":"）で48,318 B SHA `705917e78989f4f49c440fd349f7c000be657277a6ce24b646e2f1a004a01527` に復元可能であることを受領6原本でバイト確認済み。固定planのpython fence runner原文末尾LF含9,048 B SHA `1d299eb22a401fb3c919fa2c355ae0cd75b1770d2767498285f8d7401795db67` を `-I -S -B -c` へ、payloadはargv。計装測定も別許可時だけ実施する。

今回実際の元機能検証/物理/計装は取得済原本をメモリ内で実行。歴史Git CLI経路および通常実ファイルcheckoutによる本追補監査は作成段階で未実施、自然CIは正確なHEADの機能・静的構造・旧回帰のみ。採用前には事前固定した実用負荷・全安全/品質・期限内検査済正答/CPU/全体RSS/個別応答p95非劣化＋改善条件を別実験と正式ゲートで満たすこと。本候補は現行LSA-0から変更しない。復帰は従来の直接求解・原本検査、過去の権限や撤回根拠の復元なし。
