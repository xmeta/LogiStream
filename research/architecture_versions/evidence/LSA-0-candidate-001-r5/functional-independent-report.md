# selector private独立受入検証（2026-12-27 JST）
判定: 有限dev実験の私的機能受入 **PASS**、P1/P2 指摘なし。正式 PR 査読／承認、物理3arm再測定、版昇格は未実施・承認しない。私は先行2arm物理独立再測定の担当者だが、今回のselector設計・実装・試験・先行検証には非関与。先行知見、作者の数値、提出差分は知っており盲検ではない。

## 版と非競合の確認
- 完全差分: [functional-author.md](functional-author.md)。Unified diff の2新規ファイルをLFの原バイトへ復元。source 5,636 B SHA-256 `963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165`、Git blob `3cf4aec557ccef44792a4fce63c4dfe983bcc872`。test 20,623 B SHA-256 `81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847`、blob `fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e`。実行前に両digestを独立計算一致。
- 歴史的 `f06caa62b418f3c6d280a46b4362709b1b485c9c`、設計固定 `c2e66e2c528a73f243c54d7cd88c32712cffe788`、提示現在 main `0c9cd285219b9018a819854363c31a5c626fd6e4` の6モジュール×3をGitHub接続の読取りでバイト・blob照合、18/18一致。読んだ6ソースの AST/import と禁止直接操作を確認。現mainにはselector/testの2 pathとも404。確認時の open PR #525（5 paths）・#523（36 paths）と候補2 path・原6 pathに重複なし。固定時点の競合確認であり以後のPR等は再確認が必要。#535への書込・承認等はなし。
- r3 事前計画の公開原本 `research/architecture_versions/evidence/LSA-0-candidate-001-r3/plan.json` at c2e66e2c、SHA-256 `ea2451f9a929395e7f5b761d465f4eaa5dc10a88d8e0270c3a89a62a22e8a7e6` と Git blob `2ab8b93c39d3be4e40e6ca119ae7c510cf0cef9f`。先行物理の共有原本から受領した6 source payloadも独立ハッシュ照合。

## コード査読
- `_exact_key` はexact FieldInput・exact tupleの7個の型をチェックする。schema/tissue=exact str、organism/value=exact strまたはNone、Presence/Availability=指定enumのexact type、completeness=exact bool。`_same_key` は双方のshape確認後だけ4つの組み込み値比較とenum/boolのidentityを行う。外部オブジェクトの比較、hash、文字列化は呼ばない。キーは入力の7値のsnapshotで frozen入力本体の参照ではない。
- stream/principal/modeラベルの照合はtrusted/serialな単一インスタンスのscope guardに過ぎず、本人確認・ACL・authorization・外部receipt custodyではない。明示的receipt ingress APIなし。インスタンス間状態共有なし。ラベル不一致や不正 capは先に私的stateクリア、UNKNOWNは戻してもstate不保持。一致でもnative recheck必須、固有binding/証拠の再検査あり。不同・型不明は実際のnative evaluate、recheck失敗時は残capのevaluate。結果はnative Decisionをそのまま保持し、費用をSelectionに分離。先行recheckの消費は無料に見せない。
- 独立call traceはselectorの報告dispatchではなく実際のnative関数呼出しを観測し、回数・引数・合計費用を照合。汚損自前receiptのproof、cut、異なるbinding、objectを注入し、実際のrecheck→残予算fallbackと最終証拠・reasonを照合。私的メモリやクラスの任意改変、並行呼出、偽造認証、実製品のtrust境界は範囲外。nativeが拒否した正当なUNKNOWNを成功と数えない。

## 再実行
同定済み専用Dot Cloud、read-only、Linux 6.18.64、CPython 3.12.16、`-I -S -B`。固定ソース・差分はすべてメモリでexec/compileし、6追加unittest 6/6成功、失敗/エラー/skip 0。作者testのループとは別に、公開r3 planから独立loopを構成。全72要求×3経路(216最終出力)について、手ラベルに対応する事実集合、独立9 Horn ruleの発火判定、positive proof元規則、negative complete cut、完全binding bytes、UNKNOWN時証拠なし・reason、各段のcap/合算、実際のdispatchと3経路の品質同値を確認。

| 経路 | 決定/UNKNOWN | 総logical ticks | recheck dispatch | evaluate dispatch |
|---|---|---|---|---|
| 直接 | 66/6 | 22,371 | 0 | 72 |
| 常時再検査 | 66/6 | 15,806 | 57 | 48 |
| selector | 66/6 | 15,806 | 24 | 48 |

各経路 54 ALLOW / 12 DENY / 6 UNKNOWN。回避した33 dispatchは全て従来の0tick binding拒否（A 各7→7、B 各7→0、C 各5→1）。独立row summary SHA-256 `30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930` 一致、さらに原証拠のシリアル化含む内部全行摘要SHA-256 `647737f19a3f1bad5377be64b78ca14e27cb2f4aad060461ba2bd3d1684f419f`（こちらは生成された詳細列のdigestのみ保存、row summaryの実体はresult.json）。selectorによる追加logical tick減少は0、直接との差6,565は先行の再検査手法の性質。物理速度、費用、RSSの改善推論なし。

追加独立テスト（同じfixtureの拡張であり独立データセットを意味しない）:
- foreign_field: 51
- foreign_outer: 6
- different_field: 21
- outscope: 15
- invalid_cap: 12
- fresh_and_ingress: 3
- initial_boundary: 9
- recheck_boundary: 9
- corrupt_fallback_boundary: 48
- unknown_reset: 3
- invalid_retained_key: 9
- key_snapshot: 3
- broader_profile_repeated_pairs: 216
破損fallbackはproof・cut・binding・objectの4種類×3mode×0/必要合算−1/合算境界/4096。初回/再検査それぞれ3mode×0/必要−1/必要。型偽装は全欄の異物・str subclass・enum異型等の実呼出し、異なった7欄、scope guard、未知結果後状態消去、foreign内部比較キー、frozen元の意図的変更も確認。追加216型付き反復対は2 schema×3 organism×6 presence/value/availability×2 completeness×3 modes、各対2回、ネイティブとの品質一致、non-decided後state破棄。すべて合格。フォールバック合算不足で誤受理0。

## 原本（公開追補注記）
[独立検証コード](functional-independent-verify.py)、[実行結果](functional-independent-result.json)、[入力照合](functional-input-validation.json)を保持。元スクリプトは固定6 source JSON（Gitオブジェクトから公開r3 planの列挙順で取得しr4に記録されたpayload SHAへ照合）、公開r3 plan生原文、r4初回physical-plan.json、今回2 path→sourceのJSONを引数とする。GitHubのファイル変更、PR投稿、ユーザーPC/Work/Codex、ファイル書込・pycache・依存導入・外部ネット実行・CIは行わない。物理3arm測定NOT_RUN（別カード）、製品一般化なし、版昇格なし。

元報告 SHA-256 `246cc6baf9dd4a9836ab1e7eee0b68ee0890fe2f592418a4bffb039c75e718db`。本公開派生は共有パスを公開相対リンクと復元手順に置換したもので、観測・数値・判定は変更していない。
