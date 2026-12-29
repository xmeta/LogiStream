# AMC：トランザクション型スナップショットと安全なロールバック（#99）

本書は #99 の最初の参照実装 [`logistream/core/snapshot_txn.py`](../logistream/core/snapshot_txn.py) と
故障注入試験 [`tests/test_snapshot_txn.py`](../tests/test_snapshot_txn.py) の契約を記す。
対象は合成の親子関係プロファイル（#35 の `ledger.py` と同じ有限領域）であり、性能・耐久性の
一般的優位は主張しない。研究仮説は未検証のまま扱う。

## 1. 構成

| 要素 | 実装 | 性質 |
|---|---|---|
| 原記録 | #35 の `Ledger`（ハッシュ連鎖の追記専用 `events` 表） | 公開とは別の追記単位。書込みロックは共有し、版のロールバックで追記を取り消さない |
| 方針イベント | `policy` 表（ACL / RETENTION / DELETE） | 追記のみ。ACL・DELETE は現在の方針で回答を絞る。RETENTION は公開時の競合検出にのみ使い、保持期限の評価は未実装 |
| 検証器版 | `verifier` 表 | 差替え後は旧版で検証した候補を公開しない |
| 候補本体 | `<db>.bodies/<sha256>` の不変ファイル | 内容アドレス。読取り時にハッシュを再検査 |
| 候補 manifest | `staged` 表（job ID ごとに一つ） | base 版、原記録 watermark、raw tip、方針 watermark、raw IDs、本体ハッシュ、operator 版、verifier 版、検査結果 |
| 公開済み版 | `snapshots` 表 | 旧版を保持し、ロールバック先として参照可能 |
| 公開ポインタ | `pointer` 表（一行）と `pointer_log` | CAS で切替。履歴を残す |

原記録の永続化経路は #35 の台帳だけで、新たな原記録ストアは作らない。

## 2. 手順

1. **stage(job, tip)**：現在のポインタを base として固定し、raw tip と watermark（その時点の
   原記録数）を固定する。導出（祖先閉包）を予算付きで計算し、予算超過なら `UNKNOWN` で何も
   置かない。原記録から独立に再生して本体と一致するか検査し、一時ファイル → fsync →
   rename → ディレクトリ fsync の順で本体を書き、最後に manifest を一つのトランザクションで
   `staged` に挿入する。同じ job ID の再実行は既存の候補を返す（冪等）。
2. **publish(job, tip)**：`BEGIN IMMEDIATE` の中で、manifest のハッシュ、base 版がまだ現行か、
   verifier 版、本体ハッシュ、watermark 以後の撤回・失効、方針 watermark 以後の ACL/保持/削除
   変更（候補の raw IDs に関わるもの）を検査し、再生検査をもう一度行ってから、`snapshots`
   への挿入とポインタの CAS を同じトランザクションで行う。競合は `REBASE_REQUIRED`、
   検査不一致は `REJECTED` で、現行版は変えない。初回公開で呼出し側が固定した raw tip が最新でなければ（公開までに原記録が追記された）`REBASE_REQUIRED` とし、見ていない撤回を見落とさない。検証済み部分を別の base に無検査で移植しない。
   既に公開した同じジョブの再試行は別で、manifest 照合後に当時の受領票
   （`COMMITTED / already published` と版 ID）を返す。再試行の tip が古くても
   再公開・再検証はせず、ロールバックも取り消さない。受領票は現在版や
   現時点の回答を保証しない。現在版は `current()` で確認し、照会には最新の tip を使う。
3. **rollback(expected, target)**：保持された公開済み版の manifest が版 ID と一致することを
   確認してからポインタだけを戻す。不一致なら `REJECTED`。原記録・撤回・方針イベントは変えない。
4. **answer(snapshot, query, tip, principal)**：読み手は版 ID を明示して固定する。回答は
   その版の本体から引くが、導出の支持集合に、**現在の**原記録で撤回・失効された記録、
   削除された記録、principal から見えない記録が含まれれば `UNKNOWN` を返す。これにより
   ロールバック後も撤回済みの事実が復活しない。版に無い事実は `NOT_IN_SNAPSHOT`
   （watermark 時点で導出されなかったという意味で、否定の証明ではない）。

復旧時に別ジョブの真正な候補レコードが取り違えられた場合、stage の再開と
publish は manifest 内の job が要求 ID と一致しなければ拒否します。
公開済み ID の冪等な受領にも同じ照合を先に行います。正しい再開や過去の受領は変えません。
単一ストア内の結び付けであり、署名、外部真正性や一般的な破損復旧は扱いません。

   読取時には、現在の tip まで検証した同じビューで、公開版の watermark に対応する
   ハッシュ（0 件なら GENESIS）が manifest の raw tip と一致することも確認する。
   正常な追記なら旧版を照会できる。復旧時に異なる原記録列が混在した場合や、
   原記録が watermark に満たない場合は、本体が正常でもヒット・不在ともに
   `UNKNOWN` とする。これは接頭部の整合性検査であり、外部 tip 自体の真正性は
   引き続き呼出し側の前提である。

   この有限プロファイルでは、支持に記録した原記録 ID が現在も有効かを照合する。
   `ADMIT` イベントの世代までは照合しない。同じ原記録を明示的に再承認した場合、
   他の条件を満たす旧版の回答は再び `VERIFIED` になり得る。これはロールバックが
   撤回を取り消したことではない。#74 で承認世代を束縛した証明を扱うには、原記録 ID
   と `ADMIT` イベントの組を別途束縛し、現在の承認世代に対して再検査する必要がある。
   過去の公開受領票は、その再検査の結果ではない。

5. **rebuild(snapshot, tip)**：派生本体が壊れた場合、原記録から再生して manifest の本体ハッシュと
   一致するときだけ書き戻す。逆方向（派生から原記録を直す）は行わない。

公開済み版の manifest は、正準 JSON の SHA-256 が指定された版 ID と一致してから利用する。
保存型が SQLite TEXT であり、DB の文字コードで厳密に復号できることも必要とする。
一致しない manifest（別の正常な版のものを含む）は、照会なら `UNKNOWN`、再構築なら
`REJECTED` とし、不一致の本体を読取り・再作成しない。この照合は版の一貫性の検査であり、
署名・外部の真正性検証や manifest 自体の復旧ではない。公開済みジョブの履歴受領票は変更しない。

## 3. 耐久性の前提

* SQLite の原子的コミット（WAL、`synchronous=FULL`）を前提とする。ポインタ・`snapshots`・
  `staged`・原記録は同じ SQLite ファイルにあり、**単一ストア内の原子性のみ**を保証する。
* 候補本体は別ファイルだが、manifest が公開されるより前に fsync 済みであり、読取り時に
  ハッシュを検査する。本体が欠損・破損していれば公開を拒否し、公開後なら `UNKNOWN` と
  rebuild で扱う。
* 複数ストア（別DB・オブジェクトストア・ニューラル重み等）に跨る原子性は**未実装**。
* ファイルシステムやディスクが fsync を守らない場合の保証は無い。電源断の実機試験はしていない
  （プロセス強制終了 `os._exit` と例外注入で模擬した）。

## 4. 中断点と可視状態（試験で確認）

| 中断点 | 可視状態 | 試験 |
|---|---|---|
| 本体の一時書込み後（stage） | 何も staged されない。現行版のまま | `test_torn_or_corrupt_candidate_rejected_and_rebuilt` |
| ディスク不足（ENOSPC）を一時書込みで注入 | 現行版のまま。再試行で stage 可能 | `test_disk_full_leaves_state_unchanged` |
| publish: BEGIN 直後 / 検査後 / snapshots 挿入後 / コミット直前 | 旧版のみ（例外とプロセス強制終了の両方） | `test_crash_at_each_publish_point_shows_old_or_new_only`、`test_process_kill_mid_publish` |
| publish: コミット後 | 新版のみ。再実行は `already published` | 例外: `test_crash_at_each_publish_point_shows_old_or_new_only`、プロセス終了: [`test_interrupted_publish_with_reader_and_competing_job`](../tests/test_snapshot_recovery.py#L54-L84) |
| 本体の破損・切詰め | 公開拒否、公開後は `UNKNOWN`、rebuild で復旧 | `test_torn_or_corrupt_candidate_rejected_and_rebuilt` |
| staging manifest 改変 | 公開拒否 | `test_manifest_tamper_rejected` |
| 公開済み manifest の破損・別版への取り違え | 固定版の照会は `UNKNOWN`、ロールバック・再構築は拒否。ポインタ、履歴及び他版の本体は不変 | `tests.test_snapshot_committed_manifest_dev` |
| 重複ジョブ・base 競合 | 冪等再開、後発は `REBASE_REQUIRED` | `test_duplicate_jobs_and_base_conflict` |
| 長時間読者 | 固定した旧版を読み続ける | `test_long_reader_keeps_pinned_version` |
| watermark 後の撤回、ロールバック | 公開は `REBASE_REQUIRED`、撤回は旧版でも復活しない、原記録数不変 | `test_retraction_after_watermark_and_no_resurrection_on_rollback` |
| ACL・削除の変更 | 公開は `REBASE_REQUIRED`、回答は現在の方針で絞る | `test_policy_changes` |
| 検証器差替え・検証後の原記録追加 | 旧検証器の候補は拒否。追加後も候補は見ていない事実を主張しない | `test_verifier_swap_and_revision_after_validation` |
| 初回公開時に raw tip が古い | `REBASE_REQUIRED`、現行版維持 | `test_stale_raw_tip_at_publish` |
| 予算枯渇 | `UNKNOWN`、現行版維持 | `test_budget_exhaustion_keeps_current` |
| 独立再生 | 台帳単独からの再生が本体と一致 | `test_independent_replay_matches` |

### 4.1 公開応答が届かなかった場合の再開トレース

`python -B -m unittest tests.test_snapshot_recovery -v`。一時 DB の単一書込み者と別接続の読者で、
次の順序を固定する。数値はこの合成例の原記録数とポインタ世代であり、性能指標ではない。

| 操作 | 期待する可視状態 |
|---|---|
| a→b を公開。b→c 追加後に競合候補、c→d 追加後に公開候補を作る | 旧版（2件、世代1）。両候補は同じ旧版を基準とする |
| CAS 後・commit 直前に別接続で読み、書込みプロセスを終了 | 別接続からは新候補が見えず、再接続後も旧版 |
| 同じジョブを再実行し、commit 直後・応答前に書込みプロセスを終了 | 新版（6件、世代2）。読者が固定した旧版も照会可能 |
| 全接続を閉じて再開し、同じジョブと競合候補を再試行 | 世代2のまま。競合候補（4件）は基準版の変更で拒否 |
| a→b を撤回し旧版に戻し、再接続 | 7件、世代3。両版で撤回した支持は UNKNOWN。競合候補は基準版が再び一致しても撤回で拒否 |

撤回前の各版について #35 の `Ledger.read` でその時点の tip と件数を照合し、8×8 通りを
`ledger.solve` で検査する。正例は証明も再検査する。導出は本体作成時の `closure` を使わないが、
原記録の再生は同じ台帳を使う。非導出と版内の不在はこの有限例だけで対応付け、否定の証明とはしない。
固定したのは版 ID であって SQLite の長時間トランザクションではない。プロセス終了は
`os._exit` で模擬し、実機電源断、並行負荷、多ストアの耐久性は評価しない。

### 4.2 版 ID の固定と SQLite 読取トランザクションの違い

`answer` は指定した履歴版の内容を**現在の**撤回・方針で絞る。過去の権限を再現する API ではない。
WAL で `BEGIN` 後に `current()` を読むと、別接続が更新を確定しても、その読取は古い方針を
参照し続ける。論理 DELETE は原記録の tip を変えないので、最新 tip を渡しても防げない。
そのため接続が `in_transaction` の間は、書込み中も含め、有効な照会には一律 UNKNOWN を返す。
呼出し側のトランザクションを勝手に終了しない。呼出し側で終了後に最新 tip と同じ版 ID で
再照会するか、別の新しい接続を使う。呼出し側の取引や未消費カーソルがない接続では、
`answer` が短い読取トランザクションを自分で開始・終了し、版の manifest、原記録、
方針を最初の読取で固定した一つの確定ビューで照合する。渡した tip がそのビューと
一致しない場合や、台帳の検証が `ValueError` を返す場合は `UNKNOWN` とし、古い根拠を確定しない。
これ以外の例外まで `UNKNOWN` に変換する契約ではない。
これは派生版 ID を固定する既存の契約を変えない。回答が返る時点での最新性、
外部 SQL の未消費カーソル、複数ストアや任意の同時操作全体の線形化は保証しない。

`python -B -m unittest tests.test_snapshot_readers -v` は次の一時 DB だけを使う。

* 本実装の WAL：読取トランザクションを保ったまま、別接続で撤回又は論理削除を確定。
  また、公開直前に書込み側を止め、別の書込み側が同一候補の公開を試す。試験接続のみ
  busy_timeout=0 で SQLITE_BUSY を確認。読者が見ているポインタは読取終了まで旧版であり、
  終了後は新版。全接続を閉じて再開し、同じジョブの再試行で世代が増えないこと、別候補が
  基準版不一致で拒否されること、原記録と #35 の証明探索で旧・新版の回答が一致することを検査。
* 対照は別の #35 台帳。DELETE ジャーナルでは読取中の commit が SQLITE_BUSY となり、
  読取終了後の再試行で追記できる。WAL では読取を終了する前に追記できる。
  これは同じ操作順の違いで、性能・耐障害性の比較ではない。実装側の設定は変えない。

## 5. 残る作業

* **R12 部分**：概念・技能・ニューラル差分の更新候補を独立評価器と固定基準で検査して
  COMMIT/ROLLBACK すること、評価器や基準を候補側から変えられないことの検査は、#77（R01）と
  #94/#95/#96/#74/#90 に依存するため本 PR では行わない。
* **期限失効**の時計境界（#86 の型付き時間依存）との接続、#74/#90 の改訂・失効契約との共通化。
* **性能**：オンライン p99、ロック時間、復旧時間、CPU/I/O 競合、資源上限（候補・旧版・WAL・
  一時領域・検証費用）は未測定。測定する場合は仮説・負荷・予算・判定基準を事前登録してから行う。
* 旧版の保持期間と回収（GC）は未実装。現状は全版を保持する。
* 単一書込み者を前提とする。複数プロセスの同時 publish は SQLite のロックで直列化されるが、
  並行負荷下の試験は未実施。[同時書込の開発対照](concurrent-writers-dev.md)（#586）で、
  6 プロセスの同時 stage・publish と読者を固定条件の 20 回だけ確かめ、同じ本体の同時 stage が
  一時ファイル名の衝突で失敗する不具合を直した（本体の書込みを書込みロックの内側へ移した）。
