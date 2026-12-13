# ADR — 異種記憶を候補生成に限定する（#107、提案）

## 判断と依存関係

#107 の MES-MoE に関する記述を検証すべき仮説に分ける。命題の採否と
候補の計算量を分離する。型付き入力 → 権限と版を確定した正本 → 適格性判定
→ 厳密経路または候補 → 証人検査 → 回答。既定の Phase 5 経路は変えない。
候補がなくても未導出とはしない。適用可能な完全探索が終わらなければ UNKNOWN。
不変の台帳に対する VERIFIED は現実の真偽や確率1を意味しない。

書込は信頼済みイベントから別途派生索引を更新し、読出し側から正本を変更しない。
実験用の型と経路判定は [参照コード](../logistream/experiments/hme_gate.py) に置く。
予算は呼出枠であり時間上限ではない。更新済み位置の不一致は厳密経路に戻す。
未処理ログの再生、再索引の公開、停止・復旧の費用は #99、#103 で測る。
E/R/A/W は論理的分担で、物理的な4分割は要求しない。#94 の保管階層とは独立。
追出しは撤回ではなく、後から容量を増やしても失った状態は戻らない。

[出典記録 #107](https://github.com/xmeta/LogiStream/issues/107) にある
mikan-919, *MES-MoE: Orthogonal Division of Labor Between Episodic Slot Banks
and Householder Tensor-Product States in Constant-Memory Language Models*,
pp.1–6 に関する書誌とダイジェストは Issue からの転記。PDF自体の照合・公開許諾、
関連コードの版と利用条件、原報値の再現は #49 で未完了。原稿や実装を取り込まない。
原報に関する以下の記述は著者報告としてのみ扱う。固定幅の同質記憶が常に劣る
とは仮定しない。#45 の偏り下での負の結果、#55 の対照デコードの未達、#56 の
Stage C の条件とは独立に検証する。

## 計画の対応表

各行は実験前の設計候補。manifest が null の間は評価条件未固定で、実測値も
採否も未確定。実験開始前に別の不変なマニフェストで実装版、分割、独立テスト、
seed、予算、採否条件を固定する。既存の Stage C に追記しない。

~~~json
{
  "source": {
    "issue": 107,
    "version": "2026-12",
    "sha256": "1c27fb3d5ca55771f53524099ad556da7b974e70c5a357d3124d0be38a614775",
    "status": "ISSUE_TRANSCRIPTION",
    "independently_verified": false,
    "author_reports": [
      "Table 2: Hard-MQAR 4K NoPE 79.30%, half-width C=256 65.62%",
      "Table 3: S3 78.32% at L=32 and 38.23% at L=256"
    ]
  },
  "plans": [
    {"id":"H-HME","issue":107,"target":"同じ混合系列で異種経路が品質と総費用を改善するか","counterexample":"統合により最悪群が悪化","controls":"厳密経路、同質共有、同質分割、全実行、選択実行","data":"原子・束縛・操作・訂正・多段証明の混合系列","manifest":null,"result":null,"acceptance":"PENDING"},
    {"id":"H-HME-E","issue":108,"target":"NoPE 候補の共有容量が偏りに強いか","counterexample":"類似キー統合で別出典が消える","controls":"辞書、固定枠、共有枠、追出しなし","data":"偏った多値照会と改訂","manifest":null,"result":null,"acceptance":"PENDING"},
    {"id":"H-HME-ROUTER","issue":109,"target":"版付き型判定と整合した読書きで探索費用を削減できるか","counterexample":"閾値越え・旧版・更新漏れ","controls":"全実行、決定的経路、学習スコア、上限専用オラクル","data":"役割反転、分布変化、権限不一致を含む系列","manifest":null,"result":null,"acceptance":"PENDING"},
    {"id":"H-HME-R","issue":110,"target":"因果的な意味束縛とテンソル積で未知組合せに転移できるか","counterexample":"相関因子・相殺・未来情報漏洩","controls":"完全タプル、隣接参照、無移動、片因子・両因子移動","data":"離れた項、交差束縛、未来接尾辞の摂動","manifest":null,"result":null,"acceptance":"PENDING"},
    {"id":"H-HME-A","issue":57,"target":"直交・アフィン更新が操作順を追跡できるか","counterexample":"ノルム保存下でも順序誤りが蓄積","controls":"厳密置換、有限状態機械、消去と書込の分離","data":"S3・S5の非可換操作と未知表現","manifest":null,"result":null,"acceptance":"PENDING"},
    {"id":"H-HME-W","issue":56,"target":"不変の共有記憶を読む反復作業領域で探索を節約できるか","counterexample":"周期・誤停止・旧状態の混入","controls":"直接合成、BFS、固定深度、適応停止","data":"分岐、不在、例外、改訂を含む多段系列","manifest":null,"result":null,"acceptance":"PENDING"}
  ]
}
~~~

#69 で正確な辞書・既知操作の直接計算との損益分岐を調べる。#70 では
学習、更新、照会、検査、移行、失効、再構築の費用を通算し、パラメータ数、
状態量と時間を別々に統制する。各群・最悪群と全入力の被覆、誤受理、棄権、
遅延分布、RSS、永続容量を比較し、個別の最高値を合成しない。
