# LSA-0

## 識別と適用範囲

- ID: LSA-0
- 親: なし（最初の基準）
- 固定ソース・実装スナップショット: [681049f80675d35981bb84bcc69e2118929225ac](https://github.com/xmeta/LogiStream/tree/681049f80675d35981bb84bcc69e2118929225ac)
- 互換範囲: 上記 commit の研究参照コードと各機構固有の型・版。新しい統合 API、保存形式、一般入力契約は宣言しない。
- 採否: 版管理上の基準。製品版の正式受入、研究全体の受入、Phase 6 各候補の既定化ではない。

## 構成とデータフロー

この固定版の README は再現資料で、学習済み LLM、本番システム、任意入力の利用手順ではないと明記する。
[Phase 5 受入記録](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/docs/phase5.md) の限定された構成は A-DIRECT（検査付き直接探索、厳密辞書、原記録からの再計算）を既定とする。
研究台帳の A-NEURAL は限定実験、A-PGEM、A-GKR 等は別個の採否を持つ。

1. 固定文法/型付き意味 IR → 候補生成。Rust 有限正 ground Horn カーネル
   [lib.rs](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/rust/semantic-kernel/src/lib.rs) は正の証明を検査する限定経路。
2. 観測・報告 → 明示的 ADMIT/RETRACT/EXPIRE → ハッシュ連鎖の原記録 → 外部で信頼した tip と照合した Snapshot。
   Python [Ledger](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/logistream/core/ledger.py#L69-L117) は有限 parent/ancestor プロファイル。
3. 原記録から探索 → 予算を費やした候補 → 現 tip・epoch・元照会・独立検査に束縛 → 公開または UNKNOWN/STALE 等。
   [Coordinator](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/logistream/core/reasoning_transaction.py#L158-L208) と
   [publish](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/logistream/core/reasoning_transaction.py#L302-L369)。
4. 別の有限試作 [SnapshotStore](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/logistream/core/snapshot_txn.py#L58-L118) は派生候補を不変ファイルと manifest にし、
   [answer](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/logistream/core/snapshot_txn.py#L322-L374) は現在の原記録・撤回・可視性を検査。
   [CheckpointedAudit](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/docs/audit-checkpoint-dev.md) は別の開発対照で、既定経路ではない。

これらはコードで確認できる部品の関係であり、一つの一般利用サービスとして直列接続済みであることは示さない。

## 差分、制約、不変条件

初回の版記録につき親との差分はなし。永続化や証明の再利用は個別の有限プロファイルに限定。
- 根拠の追加・撤回は明示的権限のある操作のみ。原記録を派生情報で置換しない。
- 公開時に現行版と証拠の再検査を要する。探索器・順位付け・保存候補は信頼の根ではない。
- 非導出と予算不足/未確認を区別。可視性を失った根拠は再利用しない。
- 論理予算を物理メモリ/RSS・実時間のハード上限とみなさない。外部 pin と DB の一括更新、汎用並行処理、学習型記憶統合は未証明。

## 測定条件と証拠

[Phase 5 の既存判定と証拠](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/docs/phase5.md) が限定受入の根拠。例：LS41-F は20グラフ×4更新段階×2照会×8経路、
1,280/1,280 一致（検査済944・非導出336）。同一 OS アカウントの別チェックアウトによる独立再実行。
[独立実行報告](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/docs/phase5.md) の Phase 5 表に記載された
[PR #41 review](https://github.com/xmeta/LogiStream/pull/41#pullrequestreview-6314061333) も参照。
これらは Phase 5 記録の報告値であり、本スナップショット全体や任意利用での再測定値ではない。

次の比較は固定条件、同一の照会/編集列、全再計算対照、正誤/棄権/根拠、更新/復旧/照会費用を区別して実施する。
中心仮説（同一品質で総費用改善）は UNRESOLVED。本体の総合性能、未知の実利用ログ、GPU/大規模モデル、物理ピーク RSS、全ライフサイクル費用は未認定。

## 採否・復帰

LSA-0 は初回の記録基準。既存の研究台帳・既定経路・結果を変更しない。
新候補の正式受入まではこの既定方針を維持する。後の復帰では証拠の現在性・現権限・原記録を再検査する。
