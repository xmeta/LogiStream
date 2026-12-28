# LSA-0-candidate-001-r2

## 識別、範囲、採否

- ID: LSA-0-candidate-001-r2
- 親: LSA-0。先行候補: [LSA-0-candidate-001-r1](LSA-0-candidate-001-r1.md)。r1 を改変しない。
- 固定ソース: [681049f80675d35981bb84bcc69e2118929225ac](https://github.com/xmeta/LogiStream/tree/681049f80675d35981bb84bcc69e2118929225ac)
- 実装・互換範囲: 入力境界の設計追補。本体への実装 SHA、API、永続互換版は未定。
- 採否: PROPOSED。current と既定経路は不変。

## 構成、データフロー、r1との差分

r1 の版固定/版追随ハンドル、現在の証拠/可視性による再読の構想は維持する。
独立担当が ID 再利用による誤表示を検出したため、原記録識別と承認状態の区別を入力境界に明示する。
信頼された台帳/系譜 → 原記録 ID と不変内容 → ADMIT/RETRACT/EXPIRE の制御イベントによる承認世代
→ 現行 tip/epoch と公開世代 → 現行の policy・主体・照会 → 再検査された答え。

固定版の既存コードでは：
- [Ledger.transition](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/logistream/core/ledger.py#L35-L66) は原記録への参照と内容を照合し、同じ原記録の再 ADMIT を許す。
  これは別内容への ID の再割当ではなく、新しい制御イベント。承認世代は変化する。
- [RevisionForest.update](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/logistream/experiments/revision_forest.py#L60-L78) は再利用可能な slot と追加順の record を分離する。
  slot の再利用を、同じ原記録の再利用とみなさない。
- [Coordinator](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/logistream/core/reasoning_transaction.py#L158-L201) は復帰時も epoch を進め、
  [Transaction.publish](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/logistream/core/reasoning_transaction.py#L302-L369) は現 tip/epoch に束縛。
- [SnapshotStore.answer](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/logistream/core/snapshot_txn.py#L322-L374) は現行原記録の系譜、撤回、可視性を照合する。

上記は個別の既存有限機構。台帳をまたいだ真正な ID 発行、認可されたハンドル、承認世代の一般 API と合流実装は未実装・未検証。

特に、[amc-transactions.md](https://github.com/xmeta/LogiStream/blob/681049f80675d35981bb84bcc69e2118929225ac/docs/amc-transactions.md#L52-L60) は、原記録 ID の現在有効性を検査する一方で ADMIT イベントの世代を照合しないと明記している。例：原記録1を明示的に ADMIT して旧スナップショットを公開し、後に RETRACT、その後同じ原記録1を正当に再 ADMIT した場合、現行 ACL 等の他条件が成立すれば旧版回答は再び VERIFIED になり得る。これは既存の有限プロファイルの契約であり ID 再割当とは異なる。r2 の新承認世代による旧票の区別は追加提案であり、現実装の保証ではない。原記録 ID の保持と承認世代の束縛を別々に検証する。

## 制約・不変条件

1. 同じ台帳/系譜にある原記録番号は不変の内容と結合する。同一番号への別内容割当は拒否。
2. 同一原記録の撤回後の正当な再 ADMIT は許容し、新しい制御イベントにより承認世代を更新する。過去の承認票で現在の承認を代替しない。
3. 異なる台帳の同番号、チェックポイントの tip 復帰、公開待ち、ACL 移行を別の状態として扱う。完全な束縛の確認なしに旧回答を現在としない。
4. r1 の主体・照会・版・可視性・予算・根拠の制約を維持。旧/不可視証拠の誤再表示を一件でも許さない。

## 測定と証拠

r1 の私的合成結果（独立18/18、64 traceの6,528/6,528一致と ID 再割当の2件誤受理）は r1 の適用範囲のまま保持し、r2 の試験結果に読み替えない。
r2 では固定版ソースの別担当読み取りで上記の区別を確認したとの報告。新しい入口実装、テスト、性能・公式 CI は未検証。
採用前に #1～#4 を満たす境界を実装し、既存正当再 ADMIT、異台帳同番号、再割当残存、混合復帰、公開待ち、ACL 縮退を独立対照で確認する。
r1 の全再構成対照および計測項目・資源/品質ゲートを満たし、試験条件を実行前に固定する。

## 採否と復帰

誤受理・照会/主体/世代取り違え、正当な再 ADMIT の誤拒否、品質/資源退行があれば停止し、既存の現版再検査に戻す。
互換移行・正式な採用根拠はまだないため昇格しない。
