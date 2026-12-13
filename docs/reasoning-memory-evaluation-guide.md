# 推論と記憶の改善7案：接続図と最初の比較

対象は [改善7案の提案文書](https://github.com/xmeta/LogiStream/blob/b0f46ef6a0230ea3d3d10fdcbf0368f808fa7001/docs/reasoning-memory-proposals.md)。R-A〜R-G はこの資料内の識別子で、着手順、採用順、他ロードマップのIDではない。本書は設計・比較の補足であり、実装・追試・採用の報告ではない。

## どこを変えるか

```text
規則・事実の固定版と照会
  → R-D: 束縛に合う規則インスタンスを列挙
  → R-A: 循環と未解決前提を処理
      ↑ R-B: どの候補を先に進めるか、検査費込みで選ぶ
  → 独立した証明検査 → 結果（VERIFIED / NONDERIVED / UNKNOWN）
      ↕ R-C: 複数の証明候補を出典・規則・版につないで保持
        R-E: 更新・時間境界・欠測回復で必要な結果を失効／再評価
        R-F: 別の仮説版で変更候補を試し、影響を報告（正本へは書かない）
        R-G: 検索や計画が使う近似候補を保持（正本・証明検査の外）
```

矢印は想定上の受け渡しで、各案の完了を次の案の着手条件にはしない。R-A/B は同じ基礎Hornの負荷で別々に比較できる。R-D は変数を含む入力を扱う別の実験軸。R-E は全再計算を対照に単独で開始でき、R-F は全再推論を対照にして R-C の実装を待たずに検証できる。R-G は記号探索・証明の採用判断と分ける。

## 最初に判別すること

| 案・Issue | 最初の比較 | 混同しないこと |
|---|---|---|
| R-A [#204](https://github.com/xmeta/LogiStream/issues/204) | 同じ候補順と証明検査で、待機再開の有無、次に同じ待機再開器でSCC完了判定の有無を比較。外部支持あり・撤回・共有の少ない対照を入れる。 | 照会内の待機再開と、複数照会・複数版での再利用は別。キューの一時的な空きだけでは非導出を確定しない。 |
| R-B [#205](https://github.com/xmeta/LogiStream/issues/205) | 同じ探索器で既定順・費用見積もりの有無を比較し、推定・候補構築・検査も課金。短い規則が深い子の証明を要する対照を入れる。 | 探索保留が検査保留に移っただけでは改善ではない。予算内に検査を終えた正決定を全問で比較。 |
| R-C [#206](https://github.com/xmeta/LogiStream/issues/206) | 同じ代替経路集合を非共有／共有で保持した場合と、同じ総バイト上限で保持できる経路集合が変わる場合を別に測る。 | 証明を共有しても根拠は独立にならない。単一枝の撤回、共通部分の撤回、保存外の別証明を分ける。保存候補が尽きても否定ではない。 |
| R-D [#207](https://github.com/xmeta/LogiStream/issues/207) | 全基礎化＋索引と束縛付き二項結合を同じ結果で比較。三角形結合のように中間結果が膨らむ負荷と、選択性が高く膨らまない負荷を事前に指定。 | 多項結合の最悪時上界は全入力での速度優位を意味しない。列挙や照合が未完なら非導出を出さない。 |
| R-E [#208](https://github.com/xmeta/LogiStream/issues/208) | 一つの有効日を固定し、訂正到着前・到着後・到着後に旧認識日を指定、の三つを全再計算と比較。欠測から値が確定する例も含める。 | 差分エンジンの速さと、過去に知っていた答えの再現は別。値だけでなく、依存・出典・保留理由も照合。 |
| R-F [#209](https://github.com/xmeta/LogiStream/issues/209) | 変更数を揃え、小規模全探索を対照に、誤結論は消せても注入原因を直していない操作を分けて点検。 | 修復候補と真の原因は別。正しい結論の損失と検査未完了を報告し、自動では確定・登録しない。 |
| R-G [#210](https://github.com/xmeta/LogiStream/issues/210) | 同じキーと管理情報込みの総バイトで共有／固定分割／固定混合／動的配分を比べ、厳密辞書を別対照にする。偏り一定と反転を両方測る。 | 想起率改善と原記録・証明の保存は別。移行・再学習費を数え、近似結果は候補にとどめる。 |

## 比較の共通契約

- 固定するもの：問題ID、照会・事実・規則と各版、実効時点と認識時点（関係する実験のみ）、部品の版、証明要件、論理予算。独立評価の負荷と判定条件は結果を見る前に登録し、開発用とは分離する。
- 記録するもの：全入力数、検査済みの正決定（導出と非導出を別集計）、誤決定、保留（候補列挙・探索・検査・更新など理由別）、対照方式から回収／失った問題ID。非導出は指定した事実・規則から導けないことで、現実で偽という意味ではない。
- 費用の境界：索引作成、版・同値の確認、候補列挙、探索・再開、証拠の構築と検査、失効・復旧のうち該当工程を分けて計上。訪問単位は実時間と換算しない。時間・ピークメモリを比較する場合は固定した環境で別報告。
- 停止条件：誤受理・旧版の現版誤用・正本喪失は不可。予算不足や完全性未確認を理由に検査を省略しない。非支配の範囲が見つからなければ、研究結果は報告しても実装採用はしない。

## 開発結果と一次資料

- [#199 の開発比較（提案と同じ固定版）](https://github.com/xmeta/LogiStream/blob/b0f46ef6a0230ea3d3d10fdcbf0368f808fa7001/docs/horn-suspension-dev.md)：上限768、開発256問で循環時切替241、待機再開252（13回収・2減）、待機再開＋短い規則優先250。導出・非導出を含む正決定の件数で、実時間、ピークメモリ、独立評価はここからは分からない。[#201](https://github.com/xmeta/LogiStream/pull/201) の同値照合費を含む索引比較は別の開発負荷であり、#199の件数に合算しない。
- R-A：[SWI-Prolog公式のタブリング](https://www.swi-prolog.org/pldoc/man?section=tabling) は循環時の待機・答えの再利用の比較に使える。SLG全体を有限正基礎Hornの試作と同一視しない。
- R-C：[Green・Karvounarakis・Tannen, Provenance Semirings](https://www.cs.ucdavis.edu/~green/papers/pods07.pdf) は結合する根拠と代替の根拠の表現を分ける参考。出典の独立性、版の失効、検査器の健全性を保証する資料ではない。
- R-D：[Ngo et al., Worst-case Optimal Join Algorithms](https://arxiv.org/abs/1203.1952) と [Veldhuizen, Leapfrog Triejoin](https://openproceedings.org/2014/conf/icdt/Veldhuizen14.pdf) は多項結合の比較候補。Datalog全体や証明検査費は別に評価する。
- R-E：[Budiu et al., DBSP](https://arxiv.org/abs/2203.16684) は増分ビュー維持の強い対照を設計する参考。LogiStreamの有効時点・認識時点や出典契約は独自に照合する。
- R-F：[Zeller・Hildebrandt, Delta Debugging](https://www.st.cs.uni-saarland.de/publications/details/zeller-tse-2002/) は変更集合の縮約用の対照。縮約で得た最小条件を真の原因とみなさない。
- R-G：[Megiddo・Modha, Adaptive Replacement Cache](https://www.usenix.org/legacy/events/fast03/tech/megiddo.html) は非ニューラルの動的キャッシュ対照を検討する出発点。役割別配分やニューラル記憶の有効性の根拠ではない。

着手順の提案：R-A/B を共通ハーネスの独立した二因子にし、R-E は既存の再計算対照から並行。R-C は同容量と同じ証明集合の対照を分けた後、R-D/F/G はそれぞれの完了条件が判別可能になってから進める。


## 一次文献の拡充一覧（各Issueにも直接記載）

以下は各研究案の出発点となる一次資料であり、LogiStreamの優位性を既に証明した資料ではない。各Issue本文には、当該文献が支える論点と適用限界を記載した。

### R-A — 循環・タブリング
- Chen & Warren (1996), “Tabled Evaluation with Delaying for General Logic Programs,” JACM 43(1), 20–74. [DOI](https://doi.org/10.1145/227595.227597)：SLG、tabling、delaying。
- Bancilhon et al. (1986), “Magic Sets and Other Strange Ways to Implement Logic Programs,” PODS. [DOI](https://doi.org/10.1145/6012.15399)：query-boundなbottom-up評価。
- Bancilhon & Ramakrishnan (1986), “An Amateur’s Introduction to Recursive Query Processing Strategies.” [DOI](https://doi.org/10.1145/16894.16859)：recursive query処理とsemi-naiveの背景。
- [SWI-Prolog tabling manual](https://www.swi-prolog.org/pldoc/man?section=tabling)：実装仕様。

### R-B — 証明探索の費用計画
- Hart, Nilsson & Raphael (1968), “A Formal Basis for the Heuristic Determination of Minimum Cost Paths.” [DOI](https://doi.org/10.1109/TSSC.1968.300136)：heuristic cost searchと最適性条件。
- Allis, van der Meulen & van den Herik (1994), “Proof-number search.” [DOI](https://doi.org/10.1016/0004-3702(94)90004-3)：AND/OR木のproof/disproof指向探索。
- これらは独立検査費用を含むLogiStream型の予算最適化を直接実証しない。探索・証明構築・検査・推定費用を一括して測ることが本Issueの研究課題。

### R-C — Provenanceと共有証明グラフ
- Green, Karvounarakis & Tannen (2007), “Provenance Semirings.” [DOI](https://doi.org/10.1145/1265530.1265535)：why/alternative derivationの代数的表現。
- Buneman, Khanna & Tan (2001), “Why and Where: A Characterization of Data Provenance.” [DOI](https://doi.org/10.1007/3-540-44503-X_20)：why/where provenance。
- Fan, Koutris & Roy (2025), “Circuits and Formulas for Datalog over Semirings.” [arXiv](https://arxiv.org/abs/2504.08914)：再帰Datalog provenance回路のサイズ・深さ。
- Zhao et al. (2025), “Provenance Guided Rollback Suggestions.” [DOI](https://doi.org/10.1017/S147106842500002X)：更新影響下のprovenance利用。

### R-D — 関係IRとworst-case optimal joins
- Atserias, Grohe & Marx (2013), “Size Bounds and Query Plans for Relational Joins.” [DOI](https://doi.org/10.1137/110859440)：AGM/fractional edge-cover bound。
- Ngo, Porat, Ré & Rudra (2012), “Worst-case Optimal Join Algorithms.” [arXiv](https://arxiv.org/abs/1203.1952)：worst-case optimal join algorithm。
- Veldhuizen (2014), “Leapfrog Triejoin.” [arXiv](https://arxiv.org/abs/1210.0481) · [ICDT PDF](https://openproceedings.org/2014/conf/icdt/Veldhuizen14.pdf)：trie-based multiway join。
- Zhao et al. (2025/2026), “FlowLog: Efficient and Extensible Datalog via Incrementality.” [arXiv](https://arxiv.org/abs/2511.00865) · [active implementation](https://github.com/flowlog-rs/flowlog)：per-rule relational IRとDatalog-aware optimization。

### R-E — 二時間軸と増分維持
- Jensen, Soo & Snodgrass (1994), “Unifying Temporal Data Models via a Conceptual Model.” [DOI](https://doi.org/10.1016/0306-4379(94)90013-2)：valid-time/transaction-time。
- Chakravarthy & Kim (1994), “Resolution of Time Concepts in Temporal Databases.” [DOI](https://doi.org/10.1016/0020-0255(94)90059-0)：event-timeを含む時間概念、遡及/遅延更新。
- Kara et al. (2024), “F-IVM: Analytics over Relational Databases under Updates.” [DOI](https://doi.org/10.1007/s00778-023-00817-w)：higher-order IVMとfactorized computation。
- Budiu et al. (2025), “DBSP: Automatic Incremental View Maintenance for Rich Query Languages.” [DOI](https://doi.org/10.1007/s00778-025-00922-y) · [arXiv](https://arxiv.org/abs/2203.16684)：rich queryのincrementalization。
- Hammer et al. (2014), “Adapton: Composable, Demand-Driven Incremental Computation.” [DOI](https://doi.org/10.1145/2594291.2594324) · [project](https://matthewhammer.org/adapton/)：demand-driven dependency recomputation。

### R-F — 診断・原因帰属・修復
- Reiter (1987), “A Theory of Diagnosis from First Principles.” [DOI](https://doi.org/10.1016/0004-3702(87)90062-2)：model-based diagnosis/conflict/hitting set。
- Zeller & Hildebrandt (2002), “Simplifying and Isolating Failure-Inducing Input.” [DOI](https://doi.org/10.1109/32.988498) · [author page](https://www.st.cs.uni-saarland.de/papers/tse2002/)：Delta Debugging。
- Zhao et al. (2025), “Provenance Guided Rollback Suggestions.” [DOI](https://doi.org/10.1017/S147106842500002X) · [arXiv](https://arxiv.org/abs/2501.09225)：incremental Datalog fault localization and rollback suggestions。

### R-G — ニューラル外部記憶と動的配分
- Graves, Wayne & Danihelka (2014), “Neural Turing Machines.” [arXiv](https://arxiv.org/abs/1410.5401)：neural controller/external memory。
- Graves et al. (2016), “Hybrid Computing Using a Neural Network with Dynamic External Memory.” [DOI](https://doi.org/10.1038/nature20101)：Differentiable Neural Computer。
- Shazeer et al. (2017), “Outrageously Large Neural Networks: The Sparsely-Gated Mixture-of-Experts Layer.” [arXiv](https://arxiv.org/abs/1701.06538)：conditional computation/expert routing。expert計算容量は記憶容量と同義ではない。
- Megiddo & Modha (2003), “ARC: A Self-Tuning, Low Overhead Replacement Cache.” [USENIX](https://www.usenix.org/legacy/events/fast03/tech/megiddo.html)：非ニューラルの適応キャッシュ対照。

文献の性能値はそれぞれの論文の実験環境・タスクに限る。LogiStreamの実測値、同一条件での比較、実装採用の根拠として転用しない。
