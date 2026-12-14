# 推論と記憶の改善7案：接続図と比較条件

[着手順は #123](https://github.com/xmeta/LogiStream/issues/123) を参照してください。R-A〜R-G は案の識別子で、矢印はデータの流れです。実装順や採用を示しません。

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

## 個別の比較条件・一次資料

- **探索**：[R-A 循環時の待機と再開](https://github.com/xmeta/LogiStream/issues/204) と [R-B 検査費込みの探索順](https://github.com/xmeta/LogiStream/issues/205) は別々に比較する。[R-D 関係IRと結合](https://github.com/xmeta/LogiStream/issues/207) は候補の列挙段階を扱う。
- **保持と更新**：[R-C 証明の共有](https://github.com/xmeta/LogiStream/issues/206) は代替経路を扱う（[原著PDF](https://www.cs.ucdavis.edu/~green/papers/pods07.pdf)）。共有しても証拠は独立にならない。[R-E 時点別の失効と再評価](https://github.com/xmeta/LogiStream/issues/208) は全再計算を対照に単独で検証できる。
- **候補の隔離**：[R-F 修復候補](https://github.com/xmeta/LogiStream/issues/209) では変更の縮約と原因の特定を区別する（[Delta Debugging 著者ページ](https://www.st.cs.uni-saarland.de/publications/details/zeller-tse-2002/)）。[R-G 近似記憶](https://github.com/xmeta/LogiStream/issues/210) の候補も正本や証明の代わりには使わない。

## 比較の共通契約

- 固定するもの：問題ID、照会・事実・規則と各版、実効時点と認識時点（関係する実験のみ）、部品の版、証明要件、論理予算。独立評価の負荷と判定条件は結果を見る前に登録し、開発用とは分離する。
- 記録するもの：全入力数、検査済みの正決定（導出と非導出を別集計）、誤決定、保留（候補列挙・探索・検査・更新など理由別）、対照方式から回収／失った問題ID。非導出は指定した事実・規則から導けないことで、現実で偽という意味ではない。
- 費用の境界：索引作成、版・同値の確認、候補列挙、探索・再開、証拠の構築と検査、失効・復旧のうち該当工程を分けて計上。訪問単位は実時間と換算しない。時間・ピークメモリを比較する場合は固定した環境で別報告。
- 停止条件：誤受理・旧版の現版誤用・正本喪失は不可。予算不足や完全性未確認を理由に検査を省略しない。非支配の範囲が見つからなければ、研究結果は報告しても実装採用はしない。

## 開発例の位置付け

[PR #199](https://github.com/xmeta/LogiStream/pull/199) の開発比較は固定版 `b0f46ef6` を対象とし、main への統合や採用を前提としない。
[提案](https://github.com/xmeta/LogiStream/blob/b0f46ef6a0230ea3d3d10fdcbf0368f808fa7001/docs/reasoning-memory-proposals.md)と[開発比較](https://github.com/xmeta/LogiStream/blob/b0f46ef6a0230ea3d3d10fdcbf0368f808fa7001/docs/horn-suspension-dev.md)は同じ候補版の記録で、実時間・ピークメモリ・独立評価の根拠ではない。
[#201 の索引比較](https://github.com/xmeta/LogiStream/pull/201)は別の負荷であり、件数を合算しない。


## 一次資料の検証済みレジストリ（2026-12-14）

この節は各Issue本文の一次資料補強を横断確認する索引である。出版版とpreprintを区別し、理論保証・論文内実測をLogiStreamでの実測や実装済み機能として転用しない。詳細な反例・比較契約・現在実装との差分は各Issue本文を正本とする。

### R-A — 循環対応タブリング（[#204](https://github.com/xmeta/LogiStream/issues/204)）
- Chen & Warren, “Tabled Evaluation with Delaying for General Logic Programs,” JACM 43(1), 20–74 (1996), [DOI](https://doi.org/10.1145/227595.227597)：SLG/table evaluationとdelaying。一般論理プログラムの意味論であり、現行有限正Hornの実装証明ではない。
- Bancilhon et al., “Magic Sets and Other Strange Ways to Implement Logic Programs,” PODS ’86, 1–15, [DOI](https://doi.org/10.1145/6012.15399)：query-bound bottom-up transformation。tablingとは別。
- Bancilhon & Ramakrishnan, “An Amateur’s Introduction to Recursive Query Processing Strategies,” SIGMOD ’86, 16–52, [DOI](https://doi.org/10.1145/16894.16859)：recursive query processing strategies。
- [SWI-Prolog tabling manual](https://www.swi-prolog.org/pldoc/man?section=tabling)、[XSB](https://xsb.sourceforge.net/) は公式実装参照。SWI sourceはBSD-2-Clause、XSBの公開source mirrorのLICENSEはGNU Library GPL v2。XSBはupstream配布条件を採用前に再確認。どちらもLogiStream依存ではない。

### R-B — 証明検査費用指向探索（[#205](https://github.com/xmeta/LogiStream/issues/205)）
- Hart, Nilsson & Raphael, “A Formal Basis for the Heuristic Determination of Minimum Cost Paths,” IEEE Trans. Systems Science and Cybernetics 4(2), 100–107 (1968), [DOI](https://doi.org/10.1109/TSSC.1968.300136)：A*とlower-bound heuristic。最適性にはadmissibility等の前提が必要。graph searchでno-reopen運用をするならconsistencyも関係する。
- Allis, van der Meulen & van den Herik, “Proof-number search,” Artificial Intelligence 66(1), 91–124 (1994), [DOI](https://doi.org/10.1016/0004-3702(94)90004-3)：AND/OR game-tree proof/disproof search。一般Horn証明検査の費用モデルではない。
- 両原著から採用する公式コード依存はない。候補順位のヒューリスティックと独立checkerを分離し、検査費を含むLogiStream型の総予算最適性は未実証。

### R-C — 因子分解・版付き証明記憶（[#206](https://github.com/xmeta/LogiStream/issues/206)）
- Green, Karvounarakis & Tannen, “Provenance Semirings,” PODS ’07, 31–40, [DOI](https://doi.org/10.1145/1265530.1265535) · [author PDF](https://www.cs.ucdavis.edu/~green/papers/pods07.pdf)：semiringによる代替導出/前提結合の由来表現。
- Buneman, Khanna & Tan, “Why and Where: A Characterization of Data Provenance,” ICDT 2001, LNCS 1973, 316–330, [DOI](https://doi.org/10.1007/3-540-44503-X_20)：why/where provenance。
- Fan, Koutris & Roy, “Circuits and Formulas for Datalog over Semirings,” PACMMOD 3(2), Article 93, 93:1–93:22 (2025), [ACM DOI](https://doi.org/10.1145/3725230) · [arXiv](https://arxiv.org/abs/2504.08914)。**最終出版先はPODSではなくPACMMOD**。circuit/formula size/depthの結果は対象semiring/論理条件に依存し、任意のproof setが常に小さなDAGになる保証ではない。
- Zhao et al., “Provenance Guided Rollback Suggestions,” TPLP 25(3), 256–280 (2025), [DOI](https://doi.org/10.1017/S147106842500002X)：増分Datalogのfault/rollbackに関する別研究。proof compressionや出典独立性の一般理論ではない。論文はCC BY 4.0だが、LogiStreamはコードを流用しない。

### R-D — 関係IR・遅延基礎化・多項結合（[#207](https://github.com/xmeta/LogiStream/issues/207)）
- Atserias, Grohe & Marx, “Size Bounds and Query Plans for Relational Joins,” SIAM J. Comput. 42(4), 1737–1767 (2013), [DOI](https://doi.org/10.1137/110859440)：AGM/fractional-edge-coverによるjoin result-size bound。bound自体は実行アルゴリズムではない。
- Ngo, Porat, Ré & Rudra, “Worst-case Optimal Join Algorithms,” PODS ’12, 37–48, [DOI](https://doi.org/10.1145/2213556.2213565) · [arXiv](https://arxiv.org/abs/1203.1952)：WCOJ algorithms。
- Veldhuizen, “Leapfrog Triejoin: A Simple, Worst-Case Optimal Join Algorithm,” ICDT 2014, 96–106, [DOI](https://doi.org/10.5441/002/icdt.2014.13) · [proceedings PDF](https://openproceedings.org/2014/conf/icdt/Veldhuizen14.pdf)。arXiv preprint title differs from final proceedings title.
- Zhao et al., “FlowLog: Efficient and Extensible Datalog via Incrementality,” PVLDB 19(3), 361–374 (2025), [DOI](https://doi.org/10.14778/3778092.3778098) · [official PDF](https://www.vldb.org/pvldb/vol19/p361-zhao.pdf) · [artifact](https://github.com/flowlog-rs/vldb26-artifact) · [active repo](https://github.com/flowlog-rs/flowlog)。2025 publication, VLDB 2026 presentation. FlowLog uses per-rule relational IR, structural planning and SIP; it is **not** an implementation of NPRR/Leapfrog WCOJ, which the paper treats as future work. Reported 41 program-dataset pairs, 64-core EPYC/256GB, 21/41 fastest at 4 threads and 36/41 at 64 threads are FlowLog's own results, not LogiStream measurements. Official artifact is Apache-2.0; pinned Rust 1.89.0, differential-dataflow 0.16.2 and timely 0.23.0 require their own dependency/license audit.

### R-E — 時間依存・需要駆動型増分知識（[#208](https://github.com/xmeta/LogiStream/issues/208)）
- Jensen, Soo & Snodgrass, “Unifying Temporal Data Models via a Conceptual Model,” Information Systems 19(7), 513–547 (1994), [DOI](https://doi.org/10.1016/0306-4379(94)90013-2)：valid/transaction time。
- Chakravarthy & Kim, “Resolution of Time Concepts in Temporal Databases,” Information Sciences 80(1–2), 91–125 (1994), [DOI](https://doi.org/10.1016/0020-0255(94)90059-0)：retroactive/proactive corrections and event-time concept.
- Akidau et al., “The Dataflow Model: A Practical Approach to Balancing Correctness, Latency, and Cost in Massive-Scale, Unbounded, Out-of-Order Data Processing,” PVLDB 8(12), 1792–1803 (2015), [DOI](https://doi.org/10.14778/2824032.2824076) · [PDF](https://www.vldb.org/pvldb/vol8/p1792-Akidau.pdf)：stream event-time/processing-time, windows, triggers, watermarks.
- Kara et al., “F-IVM: Analytics over Relational Databases under Updates,” VLDB Journal 33, 903–929 (2024; online 2023), [DOI](https://doi.org/10.1007/s00778-023-00817-w) · [official code](https://github.com/fdbresearch/FIVM)：higher-order IVM/factorization/rings. Experiments use DBToaster v2.3 single-threaded backend, Xeon Silver 4214/188GB, ordered update batches of 1,000; no generic event-time knowledge proof.
- DBSP 2023 version: Budiu, Chajed, McSherry, Ryzhyk & Tannen, PVLDB 16(7), 1601–1614, [DOI](https://doi.org/10.14778/3587136.3587137) · [PDF](https://www.vldb.org/pvldb/vol16/p1601-budiu.pdf). Extended journal version: Budiu et al., VLDB Journal 34(4), Article 39 (2025), [DOI](https://doi.org/10.1007/s00778-025-00922-y). These versions have different author lists and must not be conflated. DBSP incrementalizes programs expressed in its language/primitive operator algebra; it does not define LogiStream's time/provenance semantics.
- Hammer et al., “Adapton: Composable, Demand-Driven Incremental Computation,” PLDI ’14, 156–166, [DOI](https://doi.org/10.1145/2594291.2594324) · [author project](https://matthewhammer.org/adapton/). Demand-driven recomputation, not temporal database semantics.
- Existing GKR has t_valid/t_known, known_at, Event.at and Fact.valid_from; the unresolved issue is independent event-time query/window/watermark/late-data semantics, not absence of any event timestamp. F-IVM code repo Apache-2.0; Dataflow paper CC BY-NC-ND 3.0; DBSP 2023 paper CC BY-NC-ND 4.0; no external code added.

### R-F — 証明依存型原因分析・修復（[#209](https://github.com/xmeta/LogiStream/issues/209)）
- Reiter, “A Theory of Diagnosis from First Principles,” Artificial Intelligence 32(1), 57–95 (1987), [DOI](https://doi.org/10.1016/0004-3702(87)90062-2)：model-based diagnosis relative to system description/observations, not ground-truth causal discovery.
- Zeller & Hildebrandt, “Simplifying and Isolating Failure-Inducing Input,” IEEE TSE 28(2), 183–200 (2002), [DOI](https://doi.org/10.1109/32.988498) · [author page](https://www.st.cs.uni-saarland.de/publications/details/zeller-tse-2002/)：ddmin's 1-minimal input under a test oracle, not global minimum/true cause.
- Zhao et al., “Provenance Guided Rollback Suggestions,” TPLP 25(3), 256–280 (2025), [DOI](https://doi.org/10.1017/S147106842500002X) · [arXiv](https://arxiv.org/abs/2501.09225)：incremental Soufflé/Doop/DaCapo benchmark, not general diagnosis. The reported 26.9× is a benchmark-specific geometric mean vs delta debugging; several cases are slower, and negation can make the full method non-optimal. Article CC BY 4.0. Prototype repository has README but no root LICENSE observed; no code reuse permitted without license clarification. Soufflé upstream is UPL-1.0, which does not automatically license the modified prototype.

### R-G — 適応的ニューラル記憶（[#210](https://github.com/xmeta/LogiStream/issues/210)）
- Graves, Wayne & Danihelka, “Neural Turing Machines,” arXiv:1410.5401 (2014), [arXiv](https://arxiv.org/abs/1410.5401)：differentiable external read/write memory on algorithmic tasks.
- Graves et al., “Hybrid Computing Using a Neural Network with Dynamic External Memory,” Nature 538(7626), 471–476 (2016), [DOI](https://doi.org/10.1038/nature20101)：DNC allocation/content addressing and structured tasks.
- Shazeer et al., “Outrageously Large Neural Networks: The Sparsely-Gated Mixture-of-Experts Layer,” ICLR 2017, [arXiv](https://arxiv.org/abs/1701.06538)：conditional expert computation; expert parameter capacity is not external-memory capacity.
- Megiddo & Modha, “ARC: A Self-Tuning, Low Overhead Replacement Cache,” FAST ’03, 115–130 (2003), [USENIX](https://www.usenix.org/conference/fast-03/presentation/arc-self-tuning-low-overhead-replacement-cache)：23 real-life page-reference traces; cache hit-rate results are not semantic memory recall.
- LogiStream's Phase 5 and existing experiment.py/results.json are synthetic mechanism checks; they do not establish persistent long-term memory, role-aware dynamic allocation, or forgetting robustness. No NTM/DNC/MoE/ARC code or weights are imported.

### License and implementation rule
Paper reuse terms do not grant code reuse rights. Only the FlowLog artifact (Apache-2.0), F-IVM repo (Apache-2.0), Soufflé upstream (UPL-1.0), SWI-Prolog (BSD-2-Clause), and XSB mirror (GNU Library GPL v2) have been specifically checked above; FlowLog's pinned dependencies require their own license closure audit. The modified Soufflé rollback prototype has no root LICENSE observed. No external implementation or dependency from these references has been added to LogiStream.
