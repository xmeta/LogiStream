# LogiStream の研究受入記録（2026年12月13日）

## 判定範囲

プロジェクトの方針決定を委任された開発側が選定した対象は、有限の正 Horn 論理、固定文法、ローカル CPU 小規模学習、合成グラフでの比較である。[#37](https://github.com/xmeta/LogiStream/issues/37) の範囲決定として、以下の採否と未検証項目を明示する。独立担当を開発と別のサブエージェントとし、metasquare-jp のレビュー、対象 HEAD の両 CI、マージ後の main の両 CI を要求する。この記録の最終判定は当該 PR とマージ後の記録を合わせて読む。失敗・未完了の間は受入保留。

**中心仮説は UNRESOLVED**。各機構の追加により同一品質で総費用を改善できるという主張を支持する証拠は不足した。有限実験では検査付き直接探索、原記録からの再計算を既定とする。想起には厳密辞書を残す。比較対象が異なる数値を横断して最速方式を選定しない。

## 主張と証拠

| 対象 | 結論と採否 | 追跡可能な証拠 |
|---|---|---|
| Phase 0–1 | 既存受入を維持。完全な有限基礎化、正の証明、指定作業領域の契約に限定 | [受入契約](../rust/semantic-kernel/ACCEPTANCE.md)、514f9d4、初版 results と再現 CI |
| Phase 2、#13 #30 #31 | SUPPORTED 固定文法への適合。未知入力の自動登録なし。一般的な意味理解は UNRESOLVED | [評価仕様](../rust/semantic-kernel/EVALUATION.md)、[ストリーム](../rust/semantic-kernel/STREAM.md)、38d6cc1、129ed85、tests/compiler.rs |
| Phase 3、#14 #32 | SUPPORTED 5シードの想起差。状態量とキー表現の交絡あり。追加適応とスロットは不採用 | [事前計画と結果](pilot-v1.md)、efcbdc4、cbf4852、[生ログ](../results/pilot-v1)、8a8f6e8 |
| Phase 3–4、#33 #20 | REFUTED 単件演算の再生が常に 1e-6 以内という仮説。形状を合わせた有限再試験のみ SUPPORTED | [初回](../results/pilot-v1/integration-first.json)、[再試験](../results/pilot-v1/integration.json)、e41a66a、a9cbedf |
| Phase 4、#15 #34 #35 | SUPPORTED 検査と履歴の有限試験。探索順の学習による実用速度改善はこの試験で不採用。永続化は履歴が必要な場合のみ | [統合条件](integration.md)、[査読修正後](../results/pilot-v1/integration-reviewed.json)、ea90aae、tests/test_ledger.py |
| Phase 4、#36 | UNRESOLVED 大規模 LM。自作英文の循環窓 32/128 バイトで共有方式の平均 bits/byte が低い。規模拡大は保留 | [学習コード](../logistream/experiments/learning.py)、5系列のログ、GPU・外部モデル・有料計算なし |
| Phase 5、#23 #37 | 初回失敗も含めて別担当が再実行。再現範囲は同一機の別チェックアウト | [独立実行報告](https://github.com/xmeta/LogiStream/pull/41#pullrequestreview-6314061333)、[修正査読](https://github.com/xmeta/LogiStream/pull/41#pullrequestreview-6314061022) |

## 独立評価と差異

- LS2-38-A は事前固定の 50 群 73 件。IR 32/32、棄権 41/73、全入力正答 73/73（記述的 Wilson 95% 95.00–100%）、誤受理 0/73（同 0–5.00%）、UNKNOWN なし。肯定証明 2 件は公開例と文脈・意味が共通。LF 64 フレーム（33,448 バイト、保留最大 256 バイト、外部退避なし）は完全入力のコンパイラと一致。これは境界処理の比較であり、意味ラベルの独立性は別に評価した。
- 50 学習の重み識別子と 3,250 損失値が一致。損失許容差の記載は初回実行後であり、実際の比較は完全一致。役割別と共有方式の時間順序は反転。LS40-F では既存 19,200 入力と完全一致しない 3,200 入力で再評価し、IID 636/640 対 529/640。差 16.72 ポイント、対応付き記述区間 15.16–18.59。共通の生成構造と学習シードを持つ探索的追試。
- 初回 45/60 の再生誤差超過を再現。修正後 60/60 一致。#41 査読で照会照合漏れと誤集計を修正し、再実行は 160/160 一致。直接探索の中央値は 5.55 ms、役割別案内は 9.44 ms。LS41-F は 20 グラフ、4 更新段階、2 照会、8 経路で 1,280/1,280 一致（検査済み 944、非導出 336）。履歴と照会の組は 160 件中 156 種。再生 240 件一致。照会取り違えは拒否。最終監査で非整数の探索予算も拒否するよう補強した。
- 同一 OS アカウントを使用。独立性は役割と作業ディレクトリの分離に限る。別ハードウェア、人間の外部査読、秘密情報の強制分離、母集団への一般化を主張しない。非公開の入力・生ログ・重みは配布しない。

## 技術判断と除外範囲

- #16–18、#22 は追加最適化を不採用とする。命題10の逆依存の保存は完全な依存列挙が前提。576 規則の試験では遅延基礎化や増分保守の必要性を確認していない。既存の鎖状ワークロードから一般の更新頻度へ外挿しない。ローカルの履歴照合用ダイジェストを可搬証明に転用せず、完全な v1 を維持。速度 10% 改善とメモリ非増加を複数条件で裏付ける証拠なし。
- #19 は[論理上限](integration.md)を採用。信頼する呼出側が正しい版とスナップショットを対で指定する。プロセス RSS や時間のハード上限、外部ピンの認証、DB と外部ピンの一括更新は対象外。#20 は実数上の命題16・18・19に必要な共通のキー・ゲートや直交性を有限精度認証として扱わない。#21 は論文 §10 の条件付き変化時の誤り率 98.94% を踏まえ、未検査経路の自動受理を採用しない。
- #32–36 の非採用・保留範囲は、本格的なオンライン再学習、学習型意味圧縮、学習による反復的な証明フィードバック、永続証明キャッシュ、大規模自然言語学習。今回の実装は順序付け後に検査済みノードのみを再使用する。Rust と Python は別の限定参照実装。論文 §11 の全規模研究、全機構の直列化、実運用は今後の研究課題とする。
- 先行研究の[高速重み](https://proceedings.mlr.press/v139/schlag21a.html)、[DeltaNet](https://arxiv.org/abs/2406.06484)、[Gated Delta Networks](https://arxiv.org/abs/2412.06464) と本稿の CPU 逐次対照を区別した。原著の並列学習性能や公表済みモデルを再現したものではない。全引用の投稿用監査、著者・所属・投稿先は未確定。[権利方針](../LICENSE)を維持し、投稿・別配布は行わない。

## 再現手順

リポジトリ直下、Python 3.13、NumPy 2.3.5。初版の再現は Bash を使う。CI は Ubuntu 24.04、Python 3.13.5。壁時計も測る場合は環境変数指定を外す。Rust の全工程は [workflow](../.github/workflows/rust-kernel-ci.yml) に固定。

```bash
python -m pip install -r requirements.txt
LOGISTREAM_SKIP_TIMING=1 bash reproduction/run_all.sh
cargo +1.85.1 test --manifest-path rust/semantic-kernel/Cargo.toml --offline --locked
python -m reproduction.compiler_eval
python -m reproduction.audit_package
```

追加学習は Windows、Python 3.13.12、torch 2.11.0+cu128 の CPU、psutil 7.2.2。これらは通常 CI では導入せず、学習依存の試験は別途実行した。クリーンなチェックアウトで未使用の出力先を指定する。

```bash
python -m unittest discover -s tests -t .
python -m reproduction.learning_pilot reproduced/new-learning
python -m reproduction.integration_pilot reproduced/new-integration
```

## マージと回帰記録

各 PR の承認は該当 HEAD に限る。以下は main の push で走った Rust と Reference の run ID。最終記録は [#37](https://github.com/xmeta/LogiStream/issues/37) に紐付ける。

|PR|main|Rust|Reference|
|---|---|---|---|
|[#38](https://github.com/xmeta/LogiStream/pull/38)|38d6cc1|48996303724|48996303717|
|[#39](https://github.com/xmeta/LogiStream/pull/39)|129ed85|48996718235|48996718285|
|[#40](https://github.com/xmeta/LogiStream/pull/40)|8a8f6e8|48997301324|48997301288|
|[#41](https://github.com/xmeta/LogiStream/pull/41)|0e36073|48997925960|48997925963|
