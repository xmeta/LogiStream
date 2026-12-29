# 複数プロセスの同時書込で記録の混在と二重精算が起きないかを試す（#586・#358 開発対照）

これまでの #358 系の対照（[差分再検査の再開点](audit-checkpoint-dev.md)、[統合系列の乱数順序](integrated-order-dev.md) など）は、すべて単一の書込者で確かめている。今回の [concurrent_writers_dev.py](../reproduction/concurrent_writers_dev.py) は、既存の3部品に複数の OS プロセスから同じ SQLite ファイルへ同時に書かせ、原記録・公開ポインタ・精算の行が壊れないかを確かめる。合成の開発対照で、性能・耐久性は主張しない。`unified_audit.py`（#505）と既定の推論経路は変えない。

## 並行書込の前提（main `1f397be` で確認）

| 部品 | 並行時の仕組み | 本対照での扱い |
|---|---|---|
| #35 `Ledger.append` | `BEGIN IMMEDIATE` の中で全再生し、呼出し側の tip と違えば `unexpected tip` で拒否する（tip の CAS） | S1 |
| #99 `SnapshotStore` の stage・publish | 公開は `BEGIN IMMEDIATE` の中でのポインタの CAS。候補本体は内容のダイジェストを名前にしたファイル | S2 |
| #411 の精算受取 `receive` | `BEGIN IMMEDIATE` と主キー。これまで `:memory:` の1接続だけで確認 | S3。ファイル DB（WAL）で使うため、表の作成を `create_schema` に切り出した（動作は不変） |
| `audit_checkpoint`・`revision_forest`・`gkr_replay` | 単一書込・静止状態の信頼側と契約に明記 | 扱わない |

## 見つかった不具合と修正

同じ内容の候補を複数プロセスが同時に stage すると、候補本体の一時ファイル名 `<digest>.tmp` が全員で同じになる。本体の書込みは SQLite のロックの外だったため、一方が書いている一時ファイルを他方が切り詰めて書き直し、先に rename したほうが相手の一時ファイルを消す。後の rename は `FileNotFoundError` で stage ごと失敗した。Issue #586 で読んだ範囲の仮説として書いたもので、開発中の S2（各2回）では2回とも 6 プロセス中 4〜5 プロセスが失敗した。誤った回答や公開は起きていない（失敗した stage は何も登録しない）。

修正は、stage と rebuild の本体書込みを、その店の SQLite の書込みロック（`BEGIN IMMEDIATE`）の内側へ移すこと。後から来た書込者はロックを待ち、完成した本体を見つけて書かずに進む。一時ファイル名、中断 hook（`after_tmp_write`）、中断後に残る一時ファイルの扱いは変えていない。代わりに、本体の書込みと fsync の間はロックを持つので、その間はほかの追記・公開も待つ。

確定順序の再現は `SameBodyStageTests` で、スレッド2本と別接続2つを同期点で並べる。待ち時間には頼らない。1本目は本体の一時ファイルを書いた直後（`after_tmp_write`）で止まり、2本目の接続が `BEGIN IMMEDIATE` を発行したことを知らせるまで待つ。修正後は、2本目のロック取得は1本目の stage 行が確定した後にしか返らず（ロックの中で1本目の行が1件見える）、2本目は本体を書き直さない。負例として、修正前の stage をそのまま写した `LegacyStore` に同じ同期点を与えると、2本目がロックを試す前に共有の一時ファイルを書き直して rename し、1本目が必ず `FileNotFoundError` になる。

既存の試験 `test_stage_rechecks_late_existing_record_inside_transaction` は、他者の stage 行が入り込む隙間を `_write_body` で作っていた。本体の書込みがロックの内側に移ったため、隙間を作る位置をロック直前の `_check` に移した（試験の意図は同じ）。

## 結果を見る前に固定した条件

Issue #586 で次を固定した。プロセスは `multiprocessing` の spawn で起動し、barrier で揃えてから書かせる。各シナリオ 20 回、毎回新しい一時ファイル。

| シナリオ | 内容 | 判定 |
|---|---|---|
| S1a | 6 プロセスが genesis tip で 2 件のバッチを同時に追記 | 成功ちょうど 1、残り 5 は `unexpected tip`、台帳は勝者の 2 件 |
| S1b | 6 プロセス × 5 バッチ × 2 件。tip 不一致かロック待ち超過なら最新 tip を読み直して再試行（1 バッチ 200 回まで） | 独立の全再生で鎖が正しく 60 件、各記録ちょうど 1 回、バッチの 2 件が連続、プロセス内の順序を保存 |
| S1c | S1b に加え、1 プロセスが最初の挿入の直後（commit 前）に `os._exit` | 死んだプロセスの記録は 0 件、残り 5 プロセスは S1b と同じ条件で 50 件 |
| S2 | 公開済み（世代1）に原記録を追加し、6 プロセスが別々の job を同じ tip で同時に stage、全員の stage 後に同時に publish。2 読者プロセスが `current()` と `answer` を繰り返す | 全 stage が `STAGED`、`COMMITTED` ちょうど 1、残り 5 は `REBASE_REQUIRED`、世代 2、`pointer_log` 2 行。読者の観測は旧版・世代1か新版・世代2だけ、世代は減らない、回答は `VERIFIED` か `UNKNOWN` だけ |
| S3 | #411 の同じ受取を 8 プロセスが同時に送る（WAL） | `ACCEPTED` 1、`DUPLICATE` 7、(精算行, handoff 行, 単位) = (1, 1, 2) |
| S3k | 1 プロセスが精算行の挿入直後（commit 前）に `os._exit` | `ACCEPTED` 1、`DUPLICATE` 6、(1, 1, 2) |

競合が実際に起きた被覆として、S1b の tip 不一致による拒否が 20 回の合計で 1 回以上あることも固定した。

S1c と S3k では、終了するプロセスはロックを持ったまま、駆動側の合図まで終了しない。残りの各プロセスは、barrier の後にまず待ち時間 0 の別接続で `BEGIN IMMEDIATE` を一度だけ試し（probe）、SQLite が返した `SQLITE_BUSY`（`sqlite_errorcode` で判定し、ほかの `OperationalError` はその名前で記録）を共有の計数器に数えてから本来の書込みに進む。駆動側は全員の probe が終わってから合図するので、`busy` は「その時点で他者がロックを持っていた」ことを SQLite 自身が答えたものになる。本来の書込みの最初の `BEGIN IMMEDIATE` は、合図の後に返ったか（`after-release`）、待ち時間切れか（`SQLITE_BUSY`）、ほかの SQLite エラーかを記録し、合図の前に返った場合は違反とする。本来の `BEGIN IMMEDIATE` がロック保持中に発行されたこと自体は主張しない。

終了するプロセスは合図を受けたときだけ終了コード 7 で終わる。合図が来ないまま待ち時間が切れたら終了コード 8 で終わり、駆動側はそれを正しい注入と区別して違反とする（`KillInjectionTests` が両方の終了コードと、どちらでも精算行が残らないことを確かめる）。

これらの観測は査読（PR #587）を受けて加えたもので、シナリオと判定の条件は Issue #586 のまま変えていない。

## 子プロセスの後始末

1回の試行で起動したプロセス・barrier・停止イベントは `Group` がまとめて持つ。試行の途中で例外が出ても、結果が期限までに揃わなくても、停止イベントを立て、barrier を abort し、一つの期限で join し、残ったものを terminate、それでも残れば kill して再び join する。結果の欠落は例外ではなく、その回の違反（`missing N results`）として数える。`GroupTeardownTests` は、barrier で止まったままの子、結果を返さずに終了する子、停止イベントまで回り続ける子、SIGTERM を無視する子（POSIX のみ）、駆動側の例外を負例として、すべての子が終了し、期限内に試行が終わることを確かめる。

## 結果（修正後、Linux x86_64・CPython 3.13.18・SQLite 3.45.1、4 コア）

2回目の査読対応後の駆動で、固定条件のまま実行した。

```
S1a trials=20 violations=0
S1b trials=20 violations=0 stale-tip-retries=121 lock-retries=0
S1c trials=20 violations=0 stale-tip-retries=94 lock-retries=0 held-lock-busy-probes=100 after-release=100
S2 trials=20 violations=0 reads=20412 unknown=0
S3 trials=20 violations=0
S3k trials=20 violations=0 held-lock-busy-probes=140
```

- 120 回すべてで違反 0。S1b の tip 不一致による拒否は 121 回で、被覆の条件を満たした。`SQLITE_BUSY` によるロック待ちの超過（既定 5 秒）は 0 回。
- S1c では毎回 5 プロセス、S3k では毎回 7 プロセスの probe が、終了するプロセスがロックを持っている間に `SQLITE_BUSY` を受け取った。本来の書込みのロック取得はすべて合図の後に返った。
- S2 の読者は合計 20,412 回読み、すべて旧版か新版の一方だけを見た。`UNKNOWN` の回答は 0 回だった。
- 所要時間は約 32 秒。それ以前の駆動での実行（同じ条件、いずれも違反 0）は PR #587 の各版に記録してある。

```sh
python -m reproduction.concurrent_writers_dev
python -m unittest tests.test_concurrent_writers_dev
```

## 示せたことと示せないこと

示せたのは、上の固定条件・この環境・この回数で、原記録の欠落・重複・バッチの混在、公開ポインタの二重切替や読者の混在観測、精算の二重計上が起きなかったこと。どれも SQLite の書込みロックと、各部品がその中で行う CAS や主キーの確認に頼っている。

示せないこと:

- OS のスケジューリングは seed で固定できないため、同じ割込み順は再現できない（確定順序は `SameBodyStageTests` の同期点で固定した1通りだけ）。ロックが保持されていたことは probe の `SQLITE_BUSY` で示したが、本来の書込みが保持中に待っていた時間や順番は示していない。有限回の0件は一般の線形化可能性の証明ではない。
- 電源断の実機試験。`os._exit` はプロセスの終了で、OS やディスクの停止ではない。
- POSIX 以外と別の構成。Windows・macOS は CI の対象外で、ネットワークファイルシステムも試していない。SQLite のファイルロックが働かない環境ではこの結果は当てはまらない。
- 複数ストアにまたがる原子性（原記録・公開・精算は別々の DB で、まとめて確定する仕組みはない）。
- rollback・方針変更・rebuild を同時に走らせる場合。rebuild の本体書込みは stage と同じロックに移したが、並行の試験はしていない。
- ロック時間・スループット・待ち時間の上限などの性能。本体書込みをロックの内側へ移したことによる待ち時間の増加も測っていない。
- 検査側（audit_checkpoint など）の並行書込と、#358 全体の受入。
